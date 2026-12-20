-- Optional. Model estimates stay independent of catalog facts and audio measurements.
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'));
CREATE TABLE IF NOT EXISTS catalog.recording_profiles (
    mbid uuid NOT NULL REFERENCES catalog.recordings(mbid) ON DELETE CASCADE,
    model text NOT NULL CHECK (btrim(model) <> ''),
    version text NOT NULL CHECK (btrim(version) <> ''),
    input_hash text NOT NULL CHECK (input_hash ~ '^[0-9a-f]{64}$'),
    generated_at timestamptz NOT NULL,
    profile jsonb NOT NULL,
    PRIMARY KEY (mbid, model, version),
    CHECK (jsonb_typeof(profile)='object'
        AND profile ?& ARRAY['valence','energy','tempo_band','groove','vocal_presence','moods','scenes','basis']
        AND profile - ARRAY['valence','energy','tempo_band','groove','vocal_presence','moods','scenes','basis'] = '{}'
        AND profile->'basis' IN ('"unknown"', '"metadata_only"', '"track_knowledge"')
        AND profile->'valence' IN ('null','1','2','3','4','5')
        AND profile->'energy' IN ('null','1','2','3','4','5')
        AND profile->'tempo_band' IN ('null','"slow"','"medium"','"fast"')
        AND profile->'groove' IN ('null','"weak"','"moderate"','"strong"')
        AND profile->'vocal_presence' IN ('null','"instrumental"','"light"','"prominent"')
        AND jsonb_array_length(profile->'moods') <= 3
        AND jsonb_array_length(profile->'scenes') <= 3)
);
CREATE INDEX IF NOT EXISTS recording_profiles_tags ON catalog.recording_profiles USING gin(profile jsonb_path_ops);
COMMENT ON TABLE catalog.recording_profiles IS 'TokenHub text estimates only. Exclude unknown profiles from ranking.';
INSERT INTO catalog.schema_migrations(version) VALUES (6) ON CONFLICT DO NOTHING;
COMMIT;
