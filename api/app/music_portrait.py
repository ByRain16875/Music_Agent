"""Listening preferences derived only from this account's analyzed playlists."""
from collections import Counter

from fastapi import HTTPException

from .accounts import database, rows
from .playlist_agent import distribution
from .playlist_model import missing
from .playlist_tags import FIELDS


def record(user, account, list_id, version, snapshot_time, ids):
    # The directory or the underlying tracks may have changed during analysis.
    updated = rows("""UPDATE accounts.netease_lists SET analysis_ids=%s
        WHERE user_id=%s AND account=%s AND remote_id=%s AND active AND version=%s
        AND version=snapshot_version AND updated_at=%s AND cardinality(track_ids)=%s
        AND (track_count IS NULL OR track_count=cardinality(track_ids)) RETURNING remote_id""",
                   ids, user, account, list_id, version, snapshot_time, len(ids))
    if not updated:
        raise HTTPException(409, "分析期间歌单已更新，请刷新曲目后重试")


def read(user, account):
    with database() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        lists = db.execute("""SELECT remote_id AS id,name,liked_list,track_count,
                snapshot_version=version AS current,cardinality(track_ids) AS size,analysis_ids
            FROM accounts.netease_lists WHERE user_id=%s AND account=%s AND active
            ORDER BY ordinal,remote_id""", (user, account)).fetchall()
        ids = {key for item in lists for key in item["analysis_ids"] or []}
        profiles = db.execute("""SELECT p.external_id,p.identity_data->>'artist' AS artist,
                t.metadata->'artist_ids' AS artist_ids,p.local_tags,p.model_tags
            FROM accounts.song_profiles p LEFT JOIN accounts.platform_tracks t
                USING(user_id,provider,external_id)
            WHERE p.user_id=%s AND p.provider='netease' AND p.external_id=ANY(%s::text[])""",
                              (user, list(ids))).fetchall() if ids else []
    return aggregate(lists, {p["external_id"]: song(p) for p in profiles})


def song(profile):
    tags = dict(profile["local_tags"])
    for field in missing(tags):
        if tag := profile["model_tags"].get(field):
            tags[field] = tag
    name = profile["artist"]
    credit = (name, tuple(profile["artist_ids"] or ())) if name and name != "未知歌手" else None
    return {"credit": credit, **{k: tags.get(k, {}).get("values", []) for k in FIELDS}}


def describe(stats, artists, unique, lists):
    count = len(unique)
    lines = []
    # Compare the most frequent combination in the deduplicated library with
    # each playlist. A single large playlist may otherwise dominate the portrait.
    pairs = Counter((genre, mood) for track in unique.values()
                    for genre in track["genre"] for mood in track["mood"])
    if pairs:
        (genre, mood), n = pairs.most_common(1)[0]
        if n >= max(3, count * .1):
            span = sum(any(genre in unique[key]["genre"] and mood in unique[key]["mood"]
                           for key in keys) for keys in lists)
            if span > 1:
                lines.append(f"从 {span} 张歌单里能看出共同的选择，你收录了 {n} 首带有「{mood}」标签的{genre}作品。")
            elif len(lists) > 1:
                lines.append(f"「{genre}」和「{mood}」常一起出现，相关的 {n} 首作品集中在同一张歌单。")
            else:
                lines.append(f"这张歌单里有 {n} 首{genre}作品带有「{mood}」标签。")
    for field in ("genre", "mood", "language"):
        info = stats[field]
        if not info["top"] or info["known"] < max(3, count * .3) or info["top"][0]["count"] < 2:
            continue
        first = info["top"][0]
        label = first["label"]
        tied = [v["label"] for v in info["top"] if v["count"] == first["count"]]
        if len(tied) > 1:
            lines.append(f"在有{FIELDS[field]}标签的歌曲里，{'、'.join(tied[:2])}并列最多。")
        else:
            span = f"，分布在 {first['lists']} 张歌单里" if first["lists"] > 1 else ""
            lines.append(f"有{FIELDS[field]}标签的 {info['known']} 首歌中，{first['count']} 首带有「{label}」标签{span}。")
        if len(lines) == 2:
            break
    if artists and artists[0]["count"] > 1:
        leader = artists[0]
        lines.append(f"你收录了 {leader['label']} 的 {leader['count']} 首作品。")
    if not lines and count:
        lines.append("目前可供比较的标签较少，暂时还看不出明显的偏好。")
    return "".join(lines)


def aggregate(lists, profiles):
    complete, pending, unique = [], [], {}
    memberships = []
    breadth = {field: Counter() for field in FIELDS}
    credits = Counter()
    empty = 0
    for item in lists:
        size = item["size"]
        total = item["track_count"]
        if total is None and item["current"]:
            total = size
        if total == 0:
            empty += 1
            continue
        card = {"id": item["id"], "name": "我喜欢的音乐" if item["liked_list"] else item["name"], "count": total}
        ids = item["analysis_ids"] or []
        if (not item["current"] or not ids or len(ids) != size or total != size
                or not all(key in profiles for key in ids)):
            pending.append(card)
            continue
        members = {key: profiles[key] for key in ids}
        memberships.append(tuple(members))
        unique.update(members)
        leaders = {}
        for field in FIELDS:
            counts = distribution(members.values(), field)["counts"]
            breadth[field].update(counts.keys())
            if counts:
                leaders[field] = next(iter(counts))
        highlights = [leaders[k] for k in ("genre", "mood", "language", "instrumental") if k in leaders]
        by_artist = Counter(s["credit"] for s in members.values() if s["credit"])
        credits.update(by_artist.keys())
        complete.append({**card, "highlights": highlights,
                         "artist": by_artist.most_common(1)[0][0][0] if by_artist else None})

    stats = {}
    for field in FIELDS:
        dist = distribution(unique.values(), field)
        stats[field] = {"known": dist["known"], "top": [
            {"label": label, "count": n, "lists": breadth[field][label]}
            for label, n in list(dist["counts"].items())[:5]]}
    groups = Counter(s["credit"] for s in unique.values() if s["credit"])
    names = Counter(key[0] for key in groups)
    seen = Counter()
    artists = []
    for key, n in groups.most_common(5):
        name = key[0]
        seen[name] += 1
        label = f"{name}（署名 {seen[name]}）" if names[name] > 1 else name
        artists.append({"label": label, "count": n, "lists": credits[key]})
    return {"analyzed": complete, "pending": pending, "empty": empty, "unique": len(unique),
            "artist_count": len(groups), "artists": artists, "stats": stats,
            "summary": describe(stats, artists, unique, memberships)}
