BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'));
ALTER TABLE accounts.platform_tracks ADD COLUMN IF NOT EXISTS metadata jsonb;
-- NULL marks an old snapshot. An empty array means the platform supplied no tags.
ALTER TABLE accounts.netease_lists ADD COLUMN IF NOT EXISTS tags text[];

CREATE TABLE IF NOT EXISTS accounts.song_profiles (
    user_id uuid NOT NULL REFERENCES accounts.users ON DELETE CASCADE,
    provider text NOT NULL,
    external_id text NOT NULL,
    revision uuid NOT NULL DEFAULT gen_random_uuid(),
    identity_data jsonb NOT NULL,
    local_tags jsonb NOT NULL,
    local_updated_at timestamptz NOT NULL DEFAULT now(),
    model_tags jsonb NOT NULL DEFAULT '{}',
    state text NOT NULL CHECK (state IN ('pending','processing','completed','unknown','failed')),
    claim uuid,
    lease_until timestamptz,
    attempts smallint NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id,provider,external_id)
);

CREATE TABLE IF NOT EXISTS accounts.tag_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL,
    account text NOT NULL,
    remote_id text NOT NULL,
    version text NOT NULL,
    snapshot_time timestamptz NOT NULL,
    destination text NOT NULL,
    targets jsonb NOT NULL,
    state text NOT NULL CHECK (state IN ('running','paused','budget','finished','error')),
    budget integer NOT NULL CHECK (budget BETWEEN 1 AND 5000),
    calls integer NOT NULL DEFAULT 0 CHECK (calls BETWEEN 0 AND budget),
    elapsed_ms bigint NOT NULL DEFAULT 0,
    tokens bigint NOT NULL DEFAULT 0,
    usage_reports integer NOT NULL DEFAULT 0,
    notice text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (user_id,account,remote_id)
        REFERENCES accounts.netease_lists ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS tag_jobs_list ON accounts.tag_jobs(user_id,account,remote_id,created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS tag_jobs_running ON accounts.tag_jobs(user_id,account,remote_id)
    WHERE state='running';
INSERT INTO accounts.schema_migrations(version) VALUES (13) ON CONFLICT DO NOTHING;
COMMIT;
