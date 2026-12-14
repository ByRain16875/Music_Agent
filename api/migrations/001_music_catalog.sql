\set ON_ERROR_STOP on
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'));
CREATE SCHEMA IF NOT EXISTS catalog;
SET LOCAL search_path = catalog, pg_catalog;
CREATE TABLE IF NOT EXISTS schema_migrations (
    version integer PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
SELECT NOT EXISTS (SELECT FROM schema_migrations WHERE version = 1) AS pending \gset
\if :pending

-- Preserve MusicBrainz date precision without inventing a month or day.
CREATE DOMAIN partial_date AS text CHECK (
    VALUE ~ '^[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?$'
    AND pg_input_is_valid(VALUE || CASE length(VALUE)
        WHEN 4 THEN '-01-01' WHEN 7 THEN '-01' ELSE '' END, 'date')
);

CREATE TABLE artists (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    mbid uuid NOT NULL UNIQUE,
    name text NOT NULL CHECK (btrim(name) <> ''),
    sort_name text
);
CREATE INDEX artists_name_idx ON artists (lower(name));

CREATE TABLE artist_aliases (
    artist_id uuid NOT NULL REFERENCES artists ON DELETE CASCADE,
    name text NOT NULL,
    locale text NOT NULL DEFAULT '',
    sort_name text,
    alias_type text,
    is_primary boolean,
    PRIMARY KEY (artist_id, name, locale)
);
CREATE INDEX aliases_name_idx ON artist_aliases (lower(name));

CREATE TABLE recordings (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    mbid uuid NOT NULL UNIQUE,
    title text NOT NULL CHECK (btrim(title) <> ''),
    disambiguation text,
    duration_ms integer CHECK (duration_ms >= 0),
    first_release_date partial_date,
    is_video boolean,
    fetched_at timestamptz NOT NULL
);
CREATE INDEX recordings_title_idx ON recordings (lower(title), id);

CREATE TABLE recording_artists (
    recording_id uuid NOT NULL REFERENCES recordings ON DELETE CASCADE,
    position integer NOT NULL CHECK (position > 0),
    artist_id uuid NOT NULL REFERENCES artists,
    credited_name text NOT NULL,
    join_phrase text NOT NULL DEFAULT '',
    PRIMARY KEY (recording_id, position)
);
CREATE INDEX recording_artists_lookup ON recording_artists (artist_id, recording_id);

CREATE TABLE recording_isrcs (
    recording_id uuid NOT NULL REFERENCES recordings ON DELETE CASCADE,
    isrc text NOT NULL CHECK (isrc ~ '^[A-Z]{2}[A-Z0-9]{3}[0-9]{7}$'),
    PRIMARY KEY (recording_id, isrc)
);
CREATE INDEX isrc_lookup ON recording_isrcs (isrc);

CREATE TABLE recording_tags (
    recording_id uuid NOT NULL REFERENCES recordings ON DELETE CASCADE,
    name text NOT NULL,
    votes integer,
    PRIMARY KEY (recording_id, name)
);
CREATE INDEX tag_lookup ON recording_tags (name, recording_id);

CREATE TABLE release_groups (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    mbid uuid NOT NULL UNIQUE,
    title text NOT NULL,
    primary_type text,
    secondary_types text[] NOT NULL DEFAULT '{}'
);
CREATE INDEX groups_title_idx ON release_groups (lower(title));

CREATE TABLE releases (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    mbid uuid NOT NULL UNIQUE,
    group_id uuid REFERENCES release_groups,
    title text NOT NULL,
    status text,
    country text,
    release_date partial_date,
    release_events jsonb CHECK (jsonb_typeof(release_events) = 'array'),
    track_count integer CHECK (track_count >= 0),
    cover_url text
);
CREATE INDEX releases_group_idx ON releases (group_id, release_date);
CREATE INDEX releases_title_idx ON releases (lower(title));

CREATE TABLE release_artists (
    release_id uuid NOT NULL REFERENCES releases ON DELETE CASCADE,
    position integer NOT NULL CHECK (position > 0),
    artist_id uuid NOT NULL REFERENCES artists,
    credited_name text NOT NULL,
    join_phrase text NOT NULL DEFAULT '',
    PRIMARY KEY (release_id, position)
);
CREATE INDEX release_artists_lookup ON release_artists (artist_id, release_id);

CREATE TABLE media (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    mbid uuid UNIQUE,
    release_id uuid NOT NULL REFERENCES releases ON DELETE CASCADE,
    position integer NOT NULL CHECK (position > 0),
    format text,
    track_count integer CHECK (track_count >= 0),
    UNIQUE (release_id, position)
);

CREATE TABLE release_tracks (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    mbid uuid NOT NULL UNIQUE,
    medium_id uuid NOT NULL REFERENCES media ON DELETE CASCADE,
    recording_id uuid NOT NULL REFERENCES recordings,
    position integer CHECK (position >= 0),
    number text,
    title text NOT NULL,
    duration_ms integer CHECK (duration_ms >= 0),
    UNIQUE (medium_id, position)
);
CREATE INDEX track_recording_idx ON release_tracks (recording_id);
CREATE INDEX track_title_idx ON release_tracks (lower(title));

-- Only public song metadata. Session credentials stay with the CLI.
CREATE TABLE source_tracks (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    provider text NOT NULL CHECK (provider ~ '^[a-z][a-z0-9_]*$'),
    original_id text NOT NULL CHECK (btrim(original_id) <> ''),
    encrypted_id text,
    title text NOT NULL,
    artist_credits jsonb NOT NULL CHECK (jsonb_typeof(artist_credits) = 'array'),
    album jsonb CHECK (jsonb_typeof(album) = 'object'),
    duration_ms integer CHECK (duration_ms >= 0),
    isrc text,
    visible boolean,
    fetched_at timestamptz NOT NULL,
    UNIQUE (provider, original_id)
);
CREATE INDEX source_match_title ON source_tracks (lower(title), duration_ms);
CREATE INDEX source_match_isrc ON source_tracks (isrc) WHERE isrc IS NOT NULL;

CREATE TABLE source_matches (
    recording_id uuid NOT NULL REFERENCES recordings,
    source_id uuid NOT NULL REFERENCES source_tracks,
    status text NOT NULL DEFAULT 'candidate'
        CHECK (status IN ('candidate', 'confirmed', 'rejected')),
    method text NOT NULL CHECK (method IN ('isrc', 'metadata', 'manual')),
    reason text,
    reviewed_at timestamptz,
    CHECK ((status = 'candidate') = (reviewed_at IS NULL)),
    PRIMARY KEY (recording_id, source_id)
);
CREATE INDEX matches_source_idx ON source_matches (source_id);
CREATE UNIQUE INDEX one_confirmed_recording ON source_matches (source_id)
    WHERE status = 'confirmed';

CREATE VIEW track_cards AS
SELECT r.id, r.title, r.duration_ms, r.first_release_date, a.artist,
       album.release_id, album.title AS album, album.cover_url,
       EXISTS (SELECT FROM source_matches s WHERE s.recording_id = r.id
               AND s.status = 'confirmed') AS has_matched_source
FROM recordings r
LEFT JOIN LATERAL (
    SELECT string_agg(credited_name || join_phrase, '' ORDER BY position) AS artist
    FROM recording_artists WHERE recording_id = r.id
) a ON true
LEFT JOIN LATERAL (
    SELECT e.id AS release_id, coalesce(g.title, e.title) AS title, e.cover_url
    FROM release_tracks t
    JOIN media m ON m.id = t.medium_id
    JOIN releases e ON e.id = m.release_id
    LEFT JOIN release_groups g ON g.id = e.group_id
    WHERE t.recording_id = r.id
    ORDER BY (e.status = 'Official') DESC NULLS LAST,
             (g.primary_type = 'Album') DESC NULLS LAST, e.release_date, e.mbid
    LIMIT 1
) album ON true;

INSERT INTO schema_migrations (version) VALUES (1);
\endif
COMMIT;
