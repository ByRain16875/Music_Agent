"""Read-only projections of migration 005. Never expose raw responses or account data."""
from datetime import date
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import catalog


class MusicInfo(BaseModel):
    genres: list[str] = Field(default_factory=list)
    genre_source: str | None = None
    aliases: list[str] = Field(default_factory=list)
    credits: dict[str, list[str]] = Field(default_factory=dict)
    description: str | None = None
    description_source: str | None = None
    language: str | None = None
    company: str | None = None
    first_release: str | None = None
    listeners: int | None = None
    listens: int | None = None
    stats_day: date | None = None


# Pick an exact platform URL when available. Otherwise require a unique same-name
# album covering a majority of the edition's recordings via confirmed matches.
ALBUM_INFO = """
    SELECT a.original_id,a.name,a.description,a.brief_description,a.language,a.company,
        EXISTS (SELECT FROM catalog.entity_metadata d
            CROSS JOIN LATERAL jsonb_array_elements(d.data->'relations') link
            WHERE d.kind='release' AND d.mbid=e.mbid AND d.provider='musicbrainz'
            AND link#>>'{entity,resource}'='https://music.163.com/album?id='||a.original_id) AS linked,
        count(DISTINCT t.recording_id) AS hits,
        (SELECT count(DISTINCT rt.recording_id) FROM catalog.media md
            JOIN catalog.release_tracks rt ON rt.medium_id=md.id WHERE md.release_id=e.id) AS total
    FROM catalog.releases e JOIN catalog.media m ON m.release_id=e.id
    JOIN catalog.release_tracks t ON t.medium_id=m.id
    JOIN catalog.source_matches s ON s.recording_id=t.recording_id AND s.status='confirmed'
    JOIN catalog.source_album_details a ON a.source_id=s.source_id
    WHERE e.id=%s GROUP BY e.id,a.original_id,a.name,a.description,a.brief_description,a.language,a.company
    ORDER BY linked DESC,hits DESC
"""


def album_details(key, title):
    candidates = catalog.query(ALBUM_INFO, (key,))
    linked = [a for a in candidates if a["linked"]]
    matches = linked or [a for a in candidates if a["hits"] >= 2 and a["hits"]*2 > a["total"]
                         and a["name"].casefold() == title.casefold()]
    return matches[0] if len(matches) == 1 else {}


def distinct(values):
    names = {}
    for v in values:
        if v and v.strip():
            names.setdefault(v.strip().casefold(), v.strip())
    return list(names.values())


def preferred(labels):
    for lang in ("zh-hans", "zh", "zh-hant", "en", "ja", "ko"):
        value = labels.get(lang)
        if value:
            return value.get("value") if isinstance(value, dict) else value


def credits(links):
    roles = {"composer": "作曲", "lyricist": "作词", "writer": "词曲", "arranger": "编曲",
             "producer": "制作", "vocal": "演唱", "instrument": "演奏", "mix": "混音",
             "remixer": "混音改编", "conductor": "指挥"}
    groups = {}
    for link in links:
        artists = link.get("credits", []) if link.get("target") == "work" else [link]
        for person in artists:
            role = person.get("type")
            name = person.get("entity", {}).get("name")
            if person.get("target") == "artist" and role in roles and name:
                groups.setdefault(role, []).append(name)
    return {title: distinct(groups[role]) for role, title in roles.items() if role in groups}


def lookup(kind: str, key: UUID) -> MusicInfo:
    entity = {
        "artist": "SELECT mbid,name AS title,NULL::text AS first_release FROM catalog.artists WHERE id=%s",
        "album": """SELECT g.mbid,e.title,NULL::text AS first_release FROM catalog.releases e
            LEFT JOIN catalog.release_groups g ON g.id=e.group_id WHERE e.id=%s""",
        "recording": """SELECT mbid,title,first_release_date::text AS first_release
            FROM catalog.recordings WHERE id=%s""",
    }[kind]
    level = "release_group" if kind == "album" else kind
    rows = catalog.query(f""", item AS ({entity})
        SELECT i.title,i.first_release,p.listeners,p.listens,p.day AS stats_day,
            b.data->'relations' AS links,w.data AS wiki,
            ARRAY(SELECT t.name FROM catalog.entity_tags t
                  WHERE t.kind=%s AND t.mbid=i.mbid AND t.genre_mbid IS NOT NULL AND t.votes>0
                  ORDER BY t.votes DESC,t.name LIMIT 6) AS genres
        FROM item i
        LEFT JOIN catalog.entity_metadata b ON b.kind=%s AND b.mbid=i.mbid AND b.provider='musicbrainz'
        LEFT JOIN catalog.entity_metadata w ON w.kind=%s AND w.mbid=i.mbid AND w.provider='wikidata'
        LEFT JOIN LATERAL (SELECT listeners,listens,day FROM catalog.listenbrainz_popularity
            WHERE kind=%s AND mbid=i.mbid AND (listeners IS NOT NULL OR listens IS NOT NULL)
            ORDER BY day DESC LIMIT 1) p ON true""", (key, level, level, level, level))
    if not rows:
        raise HTTPException(404, "未找到音乐资料")
    row = rows[0]
    wiki = row.get("wiki") or {}
    album = album_details(key, row["title"]) if kind == "album" else {}
    info = MusicInfo(**row)
    if album.get("description") or album.get("brief_description"):
        info.description = album["description"] or album["brief_description"]
        info.description_source = "网易云音乐"
    elif wiki.get("descriptions"):
        info.description = preferred(wiki["descriptions"])
        info.description_source = "Wikidata"
    if info.genres:
        info.genre_source = "MusicBrainz"
    else:
        info.genres = distinct(preferred(wiki.get("claim_labels", {}).get(value["id"], {}))
                               for value in wiki.get("claims", {}).get("P136", [])
                               if isinstance(value, dict) and "id" in value)[:6]
        if info.genres:
            info.genre_source = "Wikidata"
    if kind == "album":
        info.language, info.company = album.get("language"), album.get("company")
    if kind == "recording":
        info.credits = credits(row.get("links") or [])
        aliases = catalog.query(
            "SELECT DISTINCT name FROM catalog.recording_aliases WHERE recording_id=%s ORDER BY name", (key,))
        info.aliases = distinct(r["name"] for r in aliases if r["name"].casefold() != row["title"].casefold())
    return info
