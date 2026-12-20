BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
CREATE SCHEMA IF NOT EXISTS accounts;
SET LOCAL search_path = accounts, pg_catalog;
CREATE TABLE IF NOT EXISTS schema_migrations (
    version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    username text UNIQUE NOT NULL,
    password_hash text NOT NULL,
    display_name text NOT NULL,
    bio text NOT NULL DEFAULT '',
    avatar_url text,
    settings jsonb NOT NULL DEFAULT '{}',
    queue_ids uuid[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash bytea PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '7 days'
);
CREATE INDEX IF NOT EXISTS sessions_owner ON user_sessions(user_id);
-- Card IDs can refer to either recordings or standalone sources. Catalog reloads
-- must never cascade into personal data. Validate card IDs at write time.
CREATE TABLE IF NOT EXISTS likes (
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    track_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id, track_id)
);
CREATE TABLE IF NOT EXISTS playback_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    track_id uuid NOT NULL,
    action text NOT NULL CHECK(action IN ('play','pause','resume','complete','seek')),
    position double precision NOT NULL CHECK(position >= 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS events_recent ON playback_events(user_id, action, created_at DESC);
CREATE TABLE IF NOT EXISTS playlists (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    name text NOT NULL CHECK(btrim(name) <> ''),
    description text NOT NULL DEFAULT '',
    is_public boolean NOT NULL DEFAULT false,
    track_ids uuid[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS playlists_owner ON playlists(user_id, created_at);
INSERT INTO schema_migrations(version) VALUES (2) ON CONFLICT DO NOTHING;
COMMIT;
