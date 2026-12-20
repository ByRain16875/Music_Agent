BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'));

-- A document belongs to exactly one local entity. Equal names never imply equality.
CREATE TABLE IF NOT EXISTS catalog.entity_metadata (
    kind text NOT NULL CHECK (kind IN ('recording','artist','release_group','release')),
    mbid uuid NOT NULL,
    provider text NOT NULL CHECK (provider IN ('musicbrainz','listenbrainz','wikidata','mb_snapshot')),
    data jsonb NOT NULL CHECK (jsonb_typeof(data) = 'object' AND data <> '{}'),
    fetched_at timestamptz NOT NULL,
    PRIMARY KEY (kind, mbid, provider),
    recording uuid GENERATED ALWAYS AS (CASE WHEN kind='recording' THEN mbid END) STORED
        REFERENCES catalog.recordings(mbid) ON DELETE CASCADE,
    artist uuid GENERATED ALWAYS AS (CASE WHEN kind='artist' THEN mbid END) STORED
        REFERENCES catalog.artists(mbid) ON DELETE CASCADE,
    release_group uuid GENERATED ALWAYS AS (CASE WHEN kind='release_group' THEN mbid END) STORED
        REFERENCES catalog.release_groups(mbid) ON DELETE CASCADE,
    release uuid GENERATED ALWAYS AS (CASE WHEN kind='release' THEN mbid END) STORED
        REFERENCES catalog.releases(mbid) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS metadata_refresh ON catalog.entity_metadata(provider,kind,fetched_at);

-- One observation per UTC day. A null count is unknown, not zero.
CREATE TABLE IF NOT EXISTS catalog.listenbrainz_popularity (
    kind text NOT NULL CHECK (kind IN ('recording','artist','release_group')),
    mbid uuid NOT NULL,
    fetched_at timestamptz NOT NULL,
    day date GENERATED ALWAYS AS ((fetched_at AT TIME ZONE 'UTC')::date) STORED,
    listeners bigint CHECK (listeners >= 0),
    listens bigint CHECK (listens >= 0),
    PRIMARY KEY (kind, mbid, day),
    recording uuid GENERATED ALWAYS AS (CASE WHEN kind='recording' THEN mbid END) STORED
        REFERENCES catalog.recordings(mbid) ON DELETE CASCADE,
    artist uuid GENERATED ALWAYS AS (CASE WHEN kind='artist' THEN mbid END) STORED
        REFERENCES catalog.artists(mbid) ON DELETE CASCADE,
    release_group uuid GENERATED ALWAYS AS (CASE WHEN kind='release_group' THEN mbid END) STORED
        REFERENCES catalog.release_groups(mbid) ON DELETE CASCADE
);

-- A NetEase album is a platform entity. It need not be the same edition as a local release.
CREATE TABLE IF NOT EXISTS catalog.netease_albums (
    original_id text PRIMARY KEY CHECK (original_id ~ '^[0-9]+$'),
    encrypted_id text UNIQUE NOT NULL CHECK (encrypted_id ~ '^[0-9a-fA-F]{32}$'),
    name text NOT NULL CHECK (btrim(name) <> ''),
    language text, company text, genre text, translated_name text, alias text,
    brief_description text, description text, cover_url text,
    publish_time_ms bigint,
    artists jsonb NOT NULL CHECK (jsonb_typeof(artists)='array'),
    fetched_at timestamptz NOT NULL
);
CREATE OR REPLACE VIEW catalog.source_album_details AS
SELECT s.id AS source_id, a.* FROM catalog.source_tracks s
JOIN catalog.netease_albums a ON s.album->>'originalId'=a.original_id
 AND upper(coalesce(s.album->>'encryptedId',s.album->>'id'))=upper(a.encrypted_id)
WHERE s.provider='netease';

-- Both services report MusicBrainz tags. Do not sum their votes or inherit
-- an artist's genre as a recording fact.
CREATE OR REPLACE VIEW catalog.entity_tags AS
WITH evidence AS (
    SELECT m.kind,m.mbid,m.provider,m.fetched_at,t.name,t.votes,t.genre_mbid
    FROM catalog.entity_metadata m
    CROSS JOIN LATERAL jsonb_to_recordset(m.data->'tags') t(name text,votes int,genre_mbid uuid)
    WHERE m.provider IN ('musicbrainz','listenbrainz')
    UNION ALL
    SELECT 'artist',t.artist_mbid,m.provider,m.fetched_at,t.name,t.votes,t.genre_mbid
    FROM catalog.entity_metadata m
    CROSS JOIN LATERAL jsonb_to_recordset(m.data->'artist_tags')
        t(artist_mbid uuid,name text,votes int,genre_mbid uuid)
    JOIN catalog.artists a ON a.mbid=t.artist_mbid
    WHERE m.provider='listenbrainz'
)
SELECT DISTINCT ON (kind,mbid,name) * FROM evidence
ORDER BY kind,mbid,name,fetched_at DESC,provider DESC;

-- Use the same representative edition as track_cards, and actual recording credits.
CREATE OR REPLACE VIEW catalog.recording_tag_evidence AS
WITH entities AS (
    SELECT id AS recording_id,'recording' AS kind,mbid FROM catalog.recordings
    UNION ALL
    SELECT c.id,'release_group',g.mbid FROM catalog.track_cards c
    JOIN catalog.releases r ON r.id=c.release_id JOIN catalog.release_groups g ON g.id=r.group_id
    UNION
    SELECT c.recording_id,'artist',a.mbid FROM catalog.recording_artists c
    JOIN catalog.artists a ON a.id=c.artist_id
)
SELECT e.recording_id,t.kind,t.mbid,t.name,t.genre_mbid,t.votes,t.provider,t.fetched_at
FROM entities e JOIN catalog.entity_tags t USING(kind,mbid)
WHERE t.votes>0;

CREATE OR REPLACE VIEW catalog.recording_aliases AS
SELECT DISTINCT r.id AS recording_id,a.name,coalesce(a.locale,'') AS locale,a.type AS alias_type
FROM catalog.entity_metadata m JOIN catalog.recordings r ON r.mbid=m.mbid
CROSS JOIN LATERAL jsonb_to_recordset(m.data->'aliases') a(name text,locale text,type text)
WHERE m.kind='recording' AND m.provider IN ('musicbrainz','mb_snapshot')
    AND btrim(a.name) <> '' AND a.name <> r.title;

INSERT INTO catalog.schema_migrations(version) VALUES (5) ON CONFLICT DO NOTHING;
COMMIT;
