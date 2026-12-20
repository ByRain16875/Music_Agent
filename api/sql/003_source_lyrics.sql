-- Run after 001_music_catalog.sql. Each provider recording has its own timing.
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'));
CREATE TABLE IF NOT EXISTS catalog.source_lyrics (
    source_id uuid PRIMARY KEY REFERENCES catalog.source_tracks(id) ON DELETE CASCADE,
    lyric text,
    trans_lyric text,
    txt_lyric text,
    roma_lyric text,
    no_lyric boolean NOT NULL DEFAULT false,
    pure_music boolean,
    fetched_at timestamptz NOT NULL DEFAULT now(),
    CHECK (no_lyric OR pure_music IS TRUE OR
           coalesce(lyric, '') <> '' OR coalesce(txt_lyric, '') <> '')
);
INSERT INTO catalog.schema_migrations(version) VALUES (3) ON CONFLICT DO NOTHING;
COMMIT;
