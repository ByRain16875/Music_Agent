BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
-- Metadata from a personal library must not populate the shared catalog.
CREATE TABLE IF NOT EXISTS accounts.platform_tracks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES accounts.users ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider IN ('netease', 'qq', 'kugou')),
    external_id text NOT NULL,
    title text NOT NULL,
    artist text NOT NULL,
    album text NOT NULL,
    duration_ms integer CHECK (duration_ms > 0),
    UNIQUE (user_id, provider, external_id)
);
ALTER TABLE accounts.platform_tracks ADD COLUMN IF NOT EXISTS cover_url text;
INSERT INTO accounts.schema_migrations(version) VALUES (8) ON CONFLICT DO NOTHING;
COMMIT;
