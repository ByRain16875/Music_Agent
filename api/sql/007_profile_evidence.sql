-- Extend 006 while keeping already generated scene-v1 rows readable.
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'));
ALTER TABLE catalog.recording_profiles
    ADD COLUMN IF NOT EXISTS search_info jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE catalog.recording_profiles DROP CONSTRAINT IF EXISTS recording_profiles_profile_check;
ALTER TABLE catalog.recording_profiles ADD CONSTRAINT recording_profiles_profile_check CHECK (
    jsonb_typeof(profile)='object' AND jsonb_typeof(search_info)='object'
    AND profile ?& ARRAY['valence','energy','tempo_band','groove','vocal_presence','moods','scenes','basis']
    AND profile->'valence' IN ('null','1','2','3','4','5')
    AND profile->'energy' IN ('null','1','2','3','4','5')
    AND profile->'tempo_band' IN ('null','"slow"','"medium"','"fast"')
    AND profile->'groove' IN ('null','"weak"','"moderate"','"strong"')
    AND profile->'vocal_presence' IN ('null','"instrumental"','"light"','"prominent"')
    AND jsonb_array_length(profile->'moods') <= 3
    AND jsonb_array_length(profile->'scenes') <= 3
    AND CASE WHEN version='scene-v2' THEN
        profile ?& ARRAY['lyrical_moods','themes','evidence']
        AND profile - ARRAY['valence','energy','tempo_band','groove','vocal_presence','moods',
                             'scenes','basis','lyrical_moods','themes','evidence'] = '{}'
        AND jsonb_array_length(profile->'lyrical_moods') <= 3
        AND jsonb_array_length(profile->'themes') <= 3
        AND jsonb_typeof(profile->'evidence')='object'
        AND profile->'basis' = CASE WHEN profile->'evidence'='{}' THEN '"unknown"'::jsonb
                                   ELSE '"documented"'::jsonb END
    ELSE
        profile - ARRAY['valence','energy','tempo_band','groove','vocal_presence','moods','scenes','basis'] = '{}'
        AND profile->'basis' IN ('"unknown"', '"metadata_only"', '"track_knowledge"')
    END
);
INSERT INTO catalog.schema_migrations(version) VALUES (7) ON CONFLICT DO NOTHING;
COMMIT;
