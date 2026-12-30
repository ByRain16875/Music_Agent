BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
ALTER TABLE accounts.netease_lists
    ADD COLUMN IF NOT EXISTS snapshot_version text,
    ADD COLUMN IF NOT EXISTS track_count integer,
    ADD COLUMN IF NOT EXISTS ordinal integer;
-- Every row created before 010 held a complete snapshot, including empty lists.
UPDATE accounts.netease_lists SET snapshot_version=version, track_count=cardinality(track_ids)
WHERE NOT EXISTS (SELECT 1 FROM accounts.schema_migrations WHERE version=10);
INSERT INTO accounts.schema_migrations(version) VALUES (10) ON CONFLICT DO NOTHING;
COMMIT;
