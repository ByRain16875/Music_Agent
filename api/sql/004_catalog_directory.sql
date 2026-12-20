BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'));
ALTER TABLE catalog.artists
    ADD COLUMN IF NOT EXISTS artist_type text,
    ADD COLUMN IF NOT EXISTS country text,
    ADD COLUMN IF NOT EXISTS description text;
ALTER TABLE catalog.release_groups
    ADD COLUMN IF NOT EXISTS first_release_date catalog.partial_date,
    ADD COLUMN IF NOT EXISTS description text;

-- Accent-insensitive lookup without requiring a PostgreSQL extension.
CREATE OR REPLACE FUNCTION catalog.search_key(value text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT lower(regexp_replace(normalize(replace(value, '’', chr(39)), NFKD), U&'[\0300-\036F]', '', 'g'))
$$;

-- Include solo tracks on a group's album as well as guest recording credits.
CREATE OR REPLACE VIEW catalog.artist_tracks AS
SELECT artist_id, recording_id FROM catalog.recording_artists
UNION
SELECT a.artist_id, t.recording_id FROM catalog.release_artists a
JOIN catalog.media m ON m.release_id=a.release_id
JOIN catalog.release_tracks t ON t.medium_id=m.id;

CREATE OR REPLACE VIEW catalog.directory AS
SELECT 'artist'::text AS kind, a.id, a.name, a.description, a.artist_type AS category,
       a.country, NULL::text AS date, NULL::text AS cover_url, NULL::text AS cover_fallback,
       NULL::text AS artist, count(*) AS total
FROM catalog.artists a JOIN catalog.artist_tracks t ON t.artist_id=a.id
GROUP BY a.id
UNION ALL
SELECT 'album', e.id, coalesce(g.title,e.title), g.description,
       concat_ws(' + ',g.primary_type, nullif(array_to_string(g.secondary_types,' + '),'')),
       e.country, coalesce(g.first_release_date,e.release_date)::text,
       coalesce(e.cover_url,'https://coverartarchive.org/release/' || e.mbid || '/front-250'),
       'https://coverartarchive.org/release-group/' || g.mbid || '/front-250',
       (SELECT string_agg(a.credited_name || a.join_phrase,'' ORDER BY a.position)
        FROM catalog.release_artists a WHERE a.release_id=e.id), count(*)
FROM catalog.releases e LEFT JOIN catalog.release_groups g ON g.id=e.group_id
JOIN catalog.media m ON m.release_id=e.id
JOIN catalog.release_tracks t ON t.medium_id=m.id
GROUP BY e.id,g.id;
INSERT INTO catalog.schema_migrations(version) VALUES (4) ON CONFLICT DO NOTHING;
COMMIT;
