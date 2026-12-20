"""Collect complete official releases, in disc and track order."""
from collections import Counter
from itertools import groupby
import re
import sys

if __package__:
    from .probe_musicbrainz import phrase
    from .recording_selection import normalized
else:
    from probe_musicbrainz import phrase
    from recording_selection import normalized


STRATEGY = "albums-v1"


def browse(fetch, resource, **filters):
    offset = 0
    while True:
        page = fetch(resource, dict(**filters, limit=100, offset=offset))
        rows = page[resource + "s"]
        yield from rows
        offset += len(rows)
        if offset >= page[resource + "-count"]:
            return
        if not rows:
            raise RuntimeError(f"{resource} 分页提前结束")


def resolve(fetch, name):
    hits = fetch("artist", {"query": f"artist:{phrase(name)}", "limit": 25})["artists"]

    def exact(hit):
        return any(normalized(n) == normalized(name) for n in
                   [hit["name"], *(a["name"] for a in hit.get("aliases") or [])])

    if not hits:
        raise RuntimeError(f"找不到艺人 {name}")
    artist = max(hits, key=lambda h: (exact(h), int(h.get("score", 0))))
    print(f'{name} → {artist["name"]} {artist.get("disambiguation", "")} ({artist["id"]})', file=sys.stderr)
    return artist


def edition_key(release):
    label = release["title"] + " " + (release.get("disambiguation") or "")
    extra = re.search(r"deluxe|bonus|remaster|anniversary|expanded|limited|豪华|限定", label, re.I)
    return (bool(extra), release.get("date") or "9999", len(release.get("media") or []), release["id"])


def tracks(detail, group):
    """Adapt release lookup to the existing recording importer, one track per row."""
    discs = sorted(detail["media"], key=lambda d: d["position"])
    total = sum(d["track-count"] for d in discs)
    release = {k: detail[k] for k in ("id", "title", "country", "date", "status",
               "release-events", "artist-credit") if k in detail}
    release.update({"release-group": group, "track-count": total})
    seen = set()
    for number, disc in enumerate(discs, 1):
        items = sorted(disc.get("tracks") or [], key=lambda t: t["position"])
        if number != disc["position"] or len(items) != disc["track-count"]:
            raise RuntimeError(f'{detail["title"]} 第 {number} 盘曲目不完整')
        medium = {k: disc[k] for k in ("id", "format", "position", "track-count") if k in disc}
        for pos, item in enumerate(items, 1):
            rec = item.get("recording") or {}
            if (not rec.get("id") or not rec.get("title") or not item.get("id")
                    or item["id"] in seen or item["position"] != pos):
                raise RuntimeError(f'{detail["title"]} 第 {number} 盘第 {pos} 首曲目异常')
            seen.add(item["id"])
            track = {k: item[k] for k in ("id", "title", "number", "length", "position") if k in item}
            credit = rec.get("artist-credit") or item.get("artist-credit") or detail["artist-credit"]
            yield {**rec, "artist-credit": credit, "length": rec.get("length") or item.get("length"),
                   "releases": [{**release, "media": [{**medium, "track": [track]}]}]}
    if not total:
        raise RuntimeError(f'{detail["title"]} 没有曲目')


def alternate(group):
    return bool({"Live", "Remix", "Compilation", "DJ-mix"}.intersection(group.get("secondary-types") or []))


def ordered(groups, mode, stats):
    dates = sorted({g["first-release-date"] for g in groups if g.get("first-release-date")})
    recency = {date: i / max(1, len(dates) - 1) for i, date in enumerate(dates)}
    peak = max((stats.get(g["id"], (0, 0))[0] for g in groups), default=0)
    if mode != "newest" and not peak:
        print("符合条件的专辑没有听众统计，按最新发行优先采集", file=sys.stderr)
        mode = "newest"

    def priority(group):
        date = group.get("first-release-date") or ""
        if mode == "newest":
            return date, group["id"]
        users, listens = stats.get(group["id"], (0, 0))
        score = users if mode == "popular" else 0.7 * users / peak + 0.3 * recency.get(date, 0)
        return score, users, listens, date, group["id"]

    return sorted(groups, key=priority, reverse=True)


def collect(fetch, name, target, originals, variants, mode="newest", load_stats=None):
    artist = resolve(fetch, name)
    groups = browse(fetch, "release-group", artist=artist["id"], type="album")
    albums = {g["id"]: g for g in groups if g.get("primary-type") == "Album" and (variants or not alternate(g))}
    stats = load_stats(artist["id"]) if mode != "newest" and albums else {}
    counts = Counter()
    rows = []
    for group in ordered(albums.values(), mode, stats):
        key = normalized(group["title"]), alternate(group)
        if counts[key] >= (variants if key[1] else originals):
            continue
        releases = browse(fetch, "release", **{"release-group": group["id"]}, status="official", inc="media")
        editions = [r for r in releases if r.get("status") == "Official"]
        if not editions:
            continue
        edition = min(editions, key=edition_key)

        def validate(detail):
            if detail["id"] != edition["id"]:
                raise RuntimeError("发行版 ID 不匹配")
            if edition.get("media") and len(detail["media"]) != len(edition["media"]):
                raise RuntimeError(f'{edition["title"]} 盘数不完整')
            items = list(tracks(detail, group))
            # Release lookups may omit aliases even with inc=aliases.
            for row in items:
                for credit in row["artist-credit"]:
                    entity = credit["artist"]
                    if entity["id"] == artist["id"] and artist.get("aliases") and not entity.get("aliases"):
                        entity["aliases"] = artist["aliases"]
            return items

        rows.extend(fetch("release/" + edition["id"], {"inc": "recordings artist-credits isrcs aliases tags"}, validate))
        counts[key] += 1
        info = f'，听众 {stats[group["id"]][0]}' if group["id"] in stats else ""
        print(f'{name} · {edition["title"]}{info}，累计 {len(rows)}/{target} 首', file=sys.stderr)
        if len(rows) >= target:
            break
    if not rows:
        raise RuntimeError(f"{name} 没有符合条件的正式专辑")
    return rows


def prefix(rows, limit):
    """Album snapshots store contiguous track rows for each release."""
    selected = []
    for _, album in groupby(rows, key=lambda r: r["releases"][0]["id"]):
        if limit is not None and len(selected) >= limit:
            break
        items = list(album)
        if len(items) != items[0]["releases"][0]["track-count"]:
            raise ValueError("专辑快照曲目不完整")
        selected.extend(items)
    return selected
