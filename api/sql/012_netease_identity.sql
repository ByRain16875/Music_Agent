BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
-- A public NetEase UID alone must never grant access to another installation's cache.
CREATE TABLE IF NOT EXISTS accounts.netease_bindings (
    key_hash bytea PRIMARY KEY,
    user_id uuid UNIQUE NOT NULL REFERENCES accounts.users ON DELETE CASCADE,
    netease_id text NOT NULL CHECK (netease_id ~ '^[1-9][0-9]{0,19}$')
);
ALTER TABLE accounts.netease_lists ADD COLUMN IF NOT EXISTS liked_list boolean NOT NULL DEFAULT false;
INSERT INTO accounts.schema_migrations(version) VALUES (12) ON CONFLICT DO NOTHING;
COMMIT;
