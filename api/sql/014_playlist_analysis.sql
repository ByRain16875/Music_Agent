BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
-- Platform IDs pin the exact editions used by the playlist analysis, even for
-- snapshots containing catalog UUIDs. Song tags remain live in song_profiles.
ALTER TABLE accounts.netease_lists ADD COLUMN IF NOT EXISTS analysis_ids text[];

-- Before 014 only song-level evidence existed. Recover a current snapshot once,
-- and only if every track can be resolved to a profile of the same owner.
WITH legacy AS (
    SELECT l.user_id,l.account,l.remote_id,array_agg(p.external_id ORDER BY t.pos) AS ids
    FROM accounts.netease_lists l
    CROSS JOIN LATERAL unnest(l.track_ids) WITH ORDINALITY AS t(id,pos)
    LEFT JOIN accounts.platform_tracks a ON a.user_id=l.user_id AND a.provider='netease' AND a.id=t.id
    LEFT JOIN catalog.source_tracks s ON s.provider='netease' AND s.id=t.id
    LEFT JOIN accounts.song_profiles p ON p.user_id=l.user_id AND p.provider='netease'
        AND p.external_id=coalesce(a.external_id,s.original_id,(
            SELECT min(r.original_id) FROM catalog.source_matches m
            JOIN catalog.source_tracks r ON r.id=m.source_id AND r.provider='netease'
            WHERE m.recording_id=t.id AND m.status='confirmed' AND r.original_id ~ '^[0-9]+$'))
    WHERE NOT EXISTS (SELECT FROM accounts.schema_migrations WHERE version=14)
        AND l.active AND l.version=l.snapshot_version AND l.analysis_ids IS NULL
        AND (l.track_count IS NULL OR l.track_count=cardinality(l.track_ids))
    GROUP BY l.user_id,l.account,l.remote_id
    HAVING count(*)=count(p.external_id)
)
UPDATE accounts.netease_lists l SET analysis_ids=b.ids FROM legacy b
WHERE (l.user_id,l.account,l.remote_id)=(b.user_id,b.account,b.remote_id);

CREATE OR REPLACE FUNCTION accounts.invalidate_playlist_analysis() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.version IS DISTINCT FROM OLD.version OR NEW.track_ids IS DISTINCT FROM OLD.track_ids
       OR NEW.snapshot_version IS DISTINCT FROM NEW.version
       OR (NEW.track_count IS NOT NULL AND NEW.track_count <> cardinality(NEW.track_ids)) THEN
        NEW.analysis_ids := NULL;
    END IF;
    RETURN NEW;
END;
$$;
CREATE OR REPLACE TRIGGER invalidate_playlist_analysis
BEFORE UPDATE OF track_ids,version,snapshot_version,track_count ON accounts.netease_lists
FOR EACH ROW EXECUTE FUNCTION accounts.invalidate_playlist_analysis();

INSERT INTO accounts.schema_migrations(version) VALUES (14) ON CONFLICT DO NOTHING;
COMMIT;
