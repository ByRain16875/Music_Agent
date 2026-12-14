"""Read the MusicBrainz catalog and standalone NetEase results on demand."""
import os
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values
from fastapi import HTTPException
import psycopg
from psycopg.rows import dict_row

ENV = Path(__file__).resolve().parents[2] / ".env"

# A confirmed match uses the recording's identity. A standalone source never
# lends its audio to an unconfirmed recording, even when their names coincide.
CARDS = """
WITH sources AS (
    SELECT s.*, m.recording_id,
           (visible IS TRUE AND original_id ~ '^[0-9]+$'
            AND coalesce(encrypted_id ~ '^[a-fA-F0-9]{32}$', false)) AS playable
    FROM catalog.source_tracks s
    LEFT JOIN catalog.source_matches m ON m.source_id=s.id AND m.status='confirmed'
    WHERE provider='netease'
), availability AS (
    SELECT m.recording_id,
        CASE WHEN bool_or(m.status='confirmed' AND s.playable) THEN 'playable'
             WHEN bool_or(m.status='candidate' AND s.playable AND s.recording_id IS NULL) THEN 'pending'
             WHEN bool_or(m.status='confirmed') THEN 'unavailable'
             ELSE 'candidate' END AS state
    FROM catalog.source_matches m JOIN sources s ON s.id=m.source_id
    WHERE m.status <> 'rejected'
    GROUP BY m.recording_id
), cards AS (
    SELECT c.id, c.title, c.artist, c.album, c.duration_ms, 'musicbrainz' AS provider,
           coalesce(a.state='playable', false) AS playable,
           coalesce(a.state, 'unmatched') AS availability,
           coalesce(c.cover_url, 'https://coverartarchive.org/release/' || e.mbid || '/front-250') AS cover_url,
           'https://coverartarchive.org/release-group/' || e_group.mbid || '/front-250' AS cover_fallback
    FROM catalog.track_cards c
    LEFT JOIN availability a ON a.recording_id=c.id
    LEFT JOIN catalog.releases e ON e.id=c.release_id
    LEFT JOIN catalog.release_groups e_group ON e_group.id=e.group_id
    UNION ALL
    SELECT id, title, (SELECT string_agg(a->>'name', ' / ')
                       FROM jsonb_array_elements(artist_credits) a),
           album->>'name', duration_ms, 'netease', playable,
           CASE WHEN playable THEN 'playable' ELSE 'unavailable' END, album->>'cover_url', NULL
    FROM sources WHERE recording_id IS NULL
)
"""


def connect():
    url = os.getenv("DATABASE_URL") or dotenv_values(ENV).get("DATABASE_URL")
    if not url:
        raise HTTPException(503, "未配置 DATABASE_URL")
    return psycopg.connect(url, connect_timeout=4, row_factory=dict_row, autocommit=True)


def query(statement, params):
    try:
        with connect() as db:
            return db.execute(CARDS + statement, params).fetchall()
    except psycopg.Error:
        raise HTTPException(503, "音乐库连接失败，请检查 PostgreSQL 和 catalog 迁移") from None


def cards(*, ids=None, q="", artist="", album="", playable_only=False, limit=50, offset=0):
    if ids is not None:
        if not ids:
            return []
        try:
            keys = [UUID(key) for key in ids]
        except ValueError:
            raise HTTPException(404, "歌曲不存在") from None
        return query("SELECT c.* FROM unnest(%s::uuid[]) WITH ORDINALITY k(id,n) "
                     "JOIN cards c ON c.id=k.id ORDER BY k.n", (keys,))
    return query("""
        SELECT c.* FROM cards c
        WHERE provider='musicbrainz' AND (NOT %(playable_only)s OR playable)
          AND (strpos(lower(concat_ws(' ',title,artist,album)), lower(%(q)s)) > 0
               OR EXISTS (SELECT FROM catalog.recording_artists ra
                  JOIN catalog.artist_aliases aa ON aa.artist_id=ra.artist_id
                  WHERE ra.recording_id=c.id AND strpos(lower(aa.name),lower(%(q)s))>0))
          AND strpos(lower(coalesce(artist,'')),lower(%(artist)s))>0
          AND strpos(lower(coalesce(album,'')),lower(%(album)s))>0
        ORDER BY playable DESC, id DESC LIMIT %(limit)s OFFSET %(offset)s
    """, dict(playable_only=playable_only, q=q.strip(), artist=artist, album=album, limit=limit, offset=offset))


def audio(track_id):
    try:
        key = UUID(track_id)
    except ValueError:
        raise HTTPException(404, "歌曲不存在") from None
    rows = query("""
        SELECT id AS source_id, original_id, encrypted_id FROM sources
        WHERE coalesce(recording_id,id)=%s AND playable
        ORDER BY fetched_at DESC, id LIMIT 1
    """, (key,))
    if not rows:
        raise HTTPException(409, "暂无可用音源，请检查匹配状态和网易云可见性")
    return rows[0]
