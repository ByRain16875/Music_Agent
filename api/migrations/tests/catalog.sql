\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = catalog, pg_catalog;
DO $$
DECLARE
    a uuid;
    b uuid;
    src uuid;
    disc uuid;
    edition uuid;
BEGIN
    INSERT INTO recordings (mbid, title, fetched_at, first_release_date)
        VALUES (uuidv7(), 'test', now(), '2008') RETURNING id INTO a;
    INSERT INTO recordings (mbid, title, fetched_at)
        VALUES (uuidv7(), 'test', now()) RETURNING id INTO b;
    BEGIN
        UPDATE recordings SET first_release_date = '2025-02-29' WHERE id = a;
        RAISE EXCEPTION 'Invalid date accepted';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    FOR i IN 1..2 LOOP
        INSERT INTO releases (mbid, title, status)
            VALUES (uuidv7(), 'edition', 'Official') RETURNING id INTO edition;
        INSERT INTO media (release_id, position) VALUES (edition, 1) RETURNING id INTO disc;
        INSERT INTO release_tracks (mbid, medium_id, recording_id, position, number, title)
            VALUES (uuidv7(), disc, a, 3, 'A3', 'alternate');
    END LOOP;
    IF (SELECT count(*) FROM track_cards WHERE id IN (a,b)) <> 2 THEN
        RAISE EXCEPTION 'Card count mismatch';
    END IF;
    INSERT INTO source_tracks (provider, original_id, title, artist_credits, fetched_at)
        VALUES ('test', uuidv7()::text, 'test', '[]', now()) RETURNING id INTO src;
    INSERT INTO source_matches (recording_id, source_id, method)
        VALUES (a, src, 'metadata'), (b, src, 'metadata');
    IF (SELECT has_matched_source FROM track_cards WHERE id = a) THEN
        RAISE EXCEPTION 'Candidate treated as confirmed';
    END IF;
    UPDATE source_matches SET status = 'confirmed', reviewed_at = now()
        WHERE recording_id = a AND source_id = src;
    IF NOT (SELECT has_matched_source FROM track_cards WHERE id = a) THEN
        RAISE EXCEPTION 'Confirmed match missing';
    END IF;
    BEGIN
        UPDATE source_matches SET status = 'confirmed', reviewed_at = now()
            WHERE recording_id = b AND source_id = src;
        RAISE EXCEPTION 'Duplicate confirmation accepted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
END $$;
ROLLBACK;
