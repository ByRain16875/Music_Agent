"""Rank and cap MusicBrainz recordings without changing titles or joining MBIDs."""
from collections import Counter
import os
import re
import sys
import unicodedata
from uuid import UUID

from dotenv import dotenv_values
import httpx

VERSION = re.compile(
    r"\b(?:re-?mix(?:ed)?|mix|rmx|live|acoustic|unplugged|demo|instrumental|karaoke|"
    r"edit|remaster(?:ed)?|version|cover|alternate|session|dub|extended|radio|reprise|"
    r"orchestral|slowed|sped up|bonus track|mono|stereo)\b|现场|現場|翻唱|混音|伴奏|不插电|不插電|重制|重製|版",
    re.I,
)
SUFFIX = re.compile(r"\s*(?:\(([^()]*)\)|\[([^\[\]]*)\]|\s+[-–—:]\s+(.+))\s*$")


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split())


def family(row):
    title = normalized(row["title"])
    alternate = bool(VERSION.search(row.get("disambiguation") or ""))
    releases = row.get("releases") or []
    if releases and all(
        {"Live", "Remix"}.intersection((release.get("release-group") or {}).get("secondary-types") or [])
        for release in releases
    ):
        alternate = True
    while match := SUFFIX.search(title):
        if not VERSION.search(next(part for part in match.groups() if part is not None)):
            break
        title = title[:match.start()].strip()
        alternate = True
    plain = re.search(r"\s+(remix|acoustic|unplugged|instrumental|live version|现场版|伴奏版)$", title)
    if plain:
        title = title[:plain.start()]
        alternate = True
    return title, alternate


def artist_id(rows, name):
    ids = Counter()
    for row in rows:
        for credit in row.get("artist-credit", []):
            a = credit["artist"]
            names = [a["name"], credit.get("name", ""), *(alias["name"] for alias in a.get("aliases", []))]
            if any(normalized(n) == normalized(name) for n in names):
                ids[a["id"]] += 1
    return ids.most_common(1)[0][0] if ids else None


def popularity(mbid, env_file, *, albums=False):
    token = os.getenv("LISTENBRAINZ_TOKEN") or dotenv_values(env_file).get("LISTENBRAINZ_TOKEN")
    if not token or not mbid:
        if albums:
            raise RuntimeError("专辑热度排序需要在 .env 设置 LISTENBRAINZ_TOKEN，或使用 --sort newest")
        return {}
    resource = "release-groups" if albums else "recordings"
    field = "release_group_mbid" if albums else "recording_mbid"
    try:
        response = httpx.get(
            f"https://api.listenbrainz.org/1/popularity/top-{resource}-for-artist/{UUID(mbid)}",
            headers={"Authorization": f"Token {token}", "User-Agent": "MusicAgent/0.1.0"}, timeout=10)
        response.raise_for_status()
        return {str(UUID(r[field])): (int(r["total_user_count"]), int(r["total_listen_count"]))
                for r in response.json()}
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        reason = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
        if albums:
            raise RuntimeError(f"ListenBrainz 专辑热度请求失败 ({reason})，请检查令牌或稍后重试") from None
        print(f"ListenBrainz 不可用 ({reason})，保留原有曲目顺序", file=sys.stderr)
        return {}


def popular(mbid, env_file):
    return popularity(mbid, env_file)


def select(rows, artist, originals, variants, popularity=None, explicit=False, preferred=None):
    preferred = preferred or set()
    popularity = popularity or {}

    def priority(row):
        releases = row.get("releases") or []
        official = sum(r.get("status") == "Official" for r in releases)
        votes = sum(int(t.get("count", 0)) for t in row.get("tags") or [])
        return (row["id"] in preferred, popularity.get(row["id"], (0, 0)), bool(row.get("isrcs")), official, votes,
                len(releases), row.get("score", 0))

    seen = set()
    counts = Counter()
    ranked = []
    for row in sorted(rows, key=priority, reverse=True):
        if row["id"] in seen or row.get("video") is True:
            continue
        seen.add(row["id"])
        title, alternate = family(row)
        credits = row.get("artist-credit") or []
        owner = credits[0]["artist"]["id"] if credits else normalized(artist)
        key = (owner, title, alternate)
        if counts[key] >= (variants if alternate else originals):
            continue
        ranked.append(((alternate and not explicit, counts[key]), row))
        counts[key] += 1
    # Stable sort: different originals first, then second takes, then variants.
    return [row for _, row in sorted(ranked, key=lambda pair: pair[0])]
