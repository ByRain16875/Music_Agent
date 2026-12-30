BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
CREATE TABLE IF NOT EXISTS accounts.workspaces (
    key_hash bytea PRIMARY KEY,
    local_user uuid NOT NULL REFERENCES accounts.users ON DELETE CASCADE,
    legacy_user uuid REFERENCES accounts.users ON DELETE SET NULL
);
INSERT INTO accounts.schema_migrations(version) VALUES (11) ON CONFLICT DO NOTHING;
COMMIT;
