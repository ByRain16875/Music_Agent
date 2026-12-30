BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
-- A remote snapshot can be replaced without touching user-edited local playlists.
CREATE TABLE IF NOT EXISTS accounts.netease_lists (
    user_id uuid NOT NULL REFERENCES accounts.users ON DELETE CASCADE,
    account text NOT NULL,
    remote_id text NOT NULL,
    name text NOT NULL,
    version text NOT NULL,
    owned boolean NOT NULL,
    editable boolean NOT NULL,
    track_ids uuid[] NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, account, remote_id)
);
ALTER TABLE accounts.netease_lists ADD COLUMN IF NOT EXISTS cover text;
ALTER TABLE accounts.netease_lists ADD COLUMN IF NOT EXISTS active boolean NOT NULL DEFAULT true;
INSERT INTO accounts.schema_migrations(version) VALUES (9) ON CONFLICT DO NOTHING;
COMMIT;
