"""Read-only comparison over the same active NetEase snapshots. No remote calls."""
import argparse
from collections import Counter
import hashlib
import json
from uuid import UUID

from app.accounts import owner, rows
from app.main import fetch_tracks
from app.playlist_model import missing
from app.playlist_tags import classify, evidence


def coverage(songs):
    counts = Counter()
    for song in songs:
        for field in ("language", "instrumental", "genre", "mood", "edition"):
            counts[field] += bool(song[field])
        counts["legacy_language"] += bool(song["language"] or song["instrumental"])
        counts["empty"] += not any(song[k] for k in ("language", "instrumental", "genre", "mood", "edition"))
    return {k: {"count": v, "percent": round(v * 100 / len(songs), 2)} for k, v in counts.items()}


def measure(user, sample=0):
    lists = rows("""SELECT track_ids FROM accounts.netease_lists
        WHERE active AND snapshot_version IS NOT NULL AND user_id=%s ORDER BY remote_id""", user)
    ids = [str(key) for item in lists for key in item["track_ids"]]
    reset = owner.set(user)
    try:
        tracks = fetch_tracks(ids=ids)
    finally:
        owner.reset(reset)
    if not tracks or len(tracks) != len(ids) or any(not t.netease_id for t in tracks):
        raise ValueError("没有可用的完整快照，或部分曲目无法解析")
    unique = {t.netease_id: t for t in tracks}
    keys = sorted(unique)
    data = evidence(keys, user)
    cached = {p["external_id"]: p for p in rows("""SELECT external_id,identity_data,model_tags
        FROM accounts.song_profiles WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s)""", user, keys)}
    base, platform, merged = [], [], []
    samples = {}
    for key in keys:
        track, facts = unique[key], data.get(key, {})
        base.append(classify(track, {k: v for k, v in facts.items() if k != "metadata"}))
        song = classify(track, facts)
        platform.append(song)
        result = song.copy()
        tags = dict(song["details"])
        saved = cached.get(key)
        if saved and all(song[k] == v for k, v in saved["identity_data"].items()):
            for k in missing(tags):
                if tag := saved["model_tags"].get(k):
                    tags[k] = tag
                    result[k] = tag["values"]
        if sample:
            for field, tag in tags.items():
                group = samples.setdefault(tag["source"], [])
                if len(group) < sample:
                    group.append({"song_id": key, "field": field, **tag})
        merged.append(result)
    usage = rows("""SELECT coalesce(sum(calls),0) AS calls,coalesce(sum(elapsed_ms),0) AS elapsed_ms,
        coalesce(sum(tokens),0) AS tokens,coalesce(sum(usage_reports),0) AS usage_reports
        FROM accounts.tag_jobs j JOIN accounts.netease_lists l USING(user_id,account,remote_id)
        WHERE user_id=%s AND l.active AND j.snapshot_time=l.updated_at""", user)[0]
    return {"playlists": len(lists), "positions": len(ids), "unique": len(keys),
            "sample_sha256": hashlib.sha256(",".join(keys).encode()).hexdigest(),
            "local": coverage(base), "platform": coverage(platform), "with_saved_model": coverage(merged),
            "model_per_100": {k: round(float(v) * 100 / len(keys), 2) for k, v in usage.items()},
            "samples": samples}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", type=UUID, required=True, help="本机账号 UUID")
    parser.add_argument("--sample", type=int, default=0, help="每个来源输出的抽查条数，会包含私有歌曲资料")
    args = parser.parse_args()
    print(json.dumps(measure(args.user, args.sample), ensure_ascii=False, indent=2))
