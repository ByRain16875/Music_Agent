"""Collect resumable probe snapshots by artist or CSV, without modifying PostgreSQL."""
import argparse
import csv
from datetime import datetime
import re
from collections import Counter
from dataclasses import dataclass, field
from contextlib import closing
import sqlite3
import zlib
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

import httpx

if __package__:
    from . import album_selection, probe_musicbrainz as mb, probe_netease as ncm, recording_selection as ranking
    from .music_names import local_names, match_key, simplified
    from .probe_export import export_json
else:
    import album_selection
    import probe_musicbrainz as mb
    import probe_netease as ncm
    import recording_selection as ranking
    from music_names import local_names, match_key, simplified
    from probe_export import export_json


def jobs(args):
    rows = [(artist.strip(), "") for artist in args.artist]
    if args.csv:
        with args.csv.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                rows.append(((row.get("artist") or "").strip(), (row.get("title") or "").strip()))
    if (not rows and not args.from_mb) or any(not a for a, _ in rows):
        raise ValueError("请指定 --artist 或提供带 artist 列的 CSV")
    return list(dict.fromkeys(rows))


def output_path(folder, provider, query):
    key = sha256(json.dumps(query, sort_keys=True).encode()).hexdigest()[:24]
    return folder / f"{provider}_{key}.json"


def collect_artist(args, artist, title):
    query = dict(artist=artist, title=title, pages=args.pages, limit=args.limit,
                 originals=args.originals, variants=args.variants, per_artist=args.per_artist)
    if not title:
        query["strategy"] = album_selection.STRATEGY
        query["target"] = args.album_target
        # Keep existing newest-first snapshots and partial downloads reusable.
        if getattr(args, "sort", "newest") != "newest":
            query["sort"] = args.sort
    elif getattr(args, "visible_index", None):
        query["visible_priority"] = sha256(json.dumps(sorted(
            (k, sorted(v)) for k, v in args.visible_index.items()
        )).encode()).hexdigest()
    target = output_path(args.out, "musicbrainz", query)
    if target.exists():
        print(f"MusicBrainz {artist} 已完成，复用 {target.name}", file=sys.stderr)
        return json.loads(target.read_text(encoding="utf-8"))["raw_response"]["recordings"]

    checkpoint = target.with_suffix(".partial")
    with closing(sqlite3.connect(checkpoint)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS pages (key TEXT PRIMARY KEY, payload BLOB NOT NULL)")

        def fetch(resource, params, validate=None):
            key = json.dumps([resource, params], sort_keys=True)
            label = f"MusicBrainz {artist} {resource} offset={params.get('offset', 0)}"
            cached = db.execute("SELECT payload FROM pages WHERE key=?", (key,)).fetchone()
            if cached:
                print(f"{label}，复用已完成页", file=sys.stderr)
                data = json.loads(zlib.decompress(cached[0]))
                return validate(data) if validate else data
            print(label, file=sys.stderr)
            try:
                response = mb.request(dict(params, fmt="json"), args.interval,
                                      getattr(args, "retries", 5), mb.BASE + resource)
                response.raise_for_status()
                data = response.json()
            except httpx.HTTPStatusError as exc:
                raise RuntimeError(f"{label} HTTP {exc.response.status_code}") from None
            except httpx.RequestError as exc:
                raise RuntimeError(f"{label} {type(exc).__name__}") from None
            if not isinstance(data, dict):
                raise RuntimeError(f"{label} 返回格式异常")
            result = validate(data) if validate else data
            if resource in ("release-group", "release"):
                total = data.get(resource + "-count")
                if not isinstance(total, int) or (total > params["offset"] and not data.get(resource + "s")):
                    raise RuntimeError(f"{label} 分页不完整")
            if not validate and not isinstance(data.get(resource + "s"), list):
                raise RuntimeError(f"{label} 响应不完整")
            payload = zlib.compress(json.dumps(data, ensure_ascii=False).encode())
            with db:
                db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?)", (key, payload))
            return result

        def album_stats(mbid):
            key = f"listenbrainz:release-groups:{mbid}"
            cached = db.execute("SELECT payload FROM pages WHERE key=?", (key,)).fetchone()
            if cached:
                return json.loads(zlib.decompress(cached[0]))
            stats = ranking.popularity(mbid, ncm.ENV_FILE, albums=True)
            with db:
                db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?)",
                           (key, zlib.compress(json.dumps(stats).encode())))
            return stats

        if title:
            size = min(args.pages * args.limit, args.per_artist)
            picked = fetch_title(args, artist, title, fetch)[:size]
        else:
            picked = album_selection.collect(fetch, artist, args.album_target, args.originals, args.variants,
                                             query.get("sort", "newest"), album_stats)
        summaries = [mb.summary(row) for row in picked]
        if not title:
            for summary, row in zip(summaries, picked):
                release = row["releases"][0]
                disc = release["media"][0]
                track = disc["track"][0]
                summary.update(release_group_mbid=release["release-group"]["id"],
                               disc=disc["position"], position=track["position"], track_mbid=track["id"])
        export_json("musicbrainz", query, summaries, target,
                    raw_response={"recordings": picked, "count": len(picked)})
    checkpoint.unlink(missing_ok=True)
    return picked


def fetch_title(args, artist, title, fetch):
    rows = []
    for page in range(args.pages):
        offset = page * args.limit
        result = fetch("recording", dict(query=mb.expression(title, artist), limit=args.limit, offset=offset))
        rows.extend(result["recordings"])
        if len(result["recordings"]) < args.limit or offset + args.limit >= result.get("count", 10000):
            break
    eligible = [row for row in rows if (not row.get("artist-credit") or artist_names(row, artist))
                and ranking.normalized(row["title"]) == ranking.normalized(title)]
    return ranking.select(eligible, artist, args.originals, max(args.variants, 1), explicit=True,
                          preferred=preferred_ids(eligible, getattr(args, "visible_index", {})))


def existing_rows(path):
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    for file in files:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
        if data["provider"] == "musicbrainz":
            yield data.get("query", {}), data["raw_response"]["recordings"]


def visible_index(path):
    """Index the newest local observation of each NetEase ID for ranking only."""
    latest = {}
    for file in sorted(path.glob("*.json")) if path.is_dir() else [path]:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
        if data["provider"] != "netease":
            continue
        stamp = datetime.fromisoformat(data["fetched_at"])
        for song in data["tracks"]:
            key = str(song["originalId"])
            if key not in latest or latest[key][0] < stamp:
                latest[key] = (stamp, song)
    index = {}
    for key, (_, song) in latest.items():
        if (song.get("visible") is True and re.fullmatch("[0-9]+", key)
                and re.fullmatch("[a-fA-F0-9]{32}", song.get("encryptedId") or "")):
            for name in song.get("artists") or [a.get("name") for a in song.get("artist_credits", [])]:
                if name:
                    pair = match_key(song["title"]), match_key(name)
                    index.setdefault(pair, set()).add(song.get("duration_ms") or 0)
    return index


def credit_names(credit):
    entity = credit["artist"]
    return {match_key(name) for name in (
        credit.get("name"), entity["name"], *local_names(credit), *(a["name"] for a in entity.get("aliases") or [])
    ) if name}


def preferred_ids(rows, index):
    if not index:
        return set()
    return {row["id"] for row in rows if any(
        not length or not row.get("length") or abs(length - row["length"]) <= 3000
        for credit in row.get("artist-credit") or []
        for name in credit_names(credit)
        for length in index.get((match_key(row["title"]), name), ())
    )}


def artist_names(row, artist):
    for credit in row.get("artist-credit") or []:
        names = credit_names(credit)
        if match_key(artist) in names:
            return names
    return set()


@dataclass
class Search:
    title: str
    artist: str
    aliases: set[str] = field(default_factory=set)

    @property
    def keyword(self):
        return f"{simplified(self.title)} {simplified(self.artist)}"

    def matches(self, song):
        return (match_key(song["title"] or "") == match_key(self.title)
                and any(match_key(name) in self.aliases | {match_key(self.artist)}
                        for name in song["artists"] if name))


def collect_sources(args, searches):
    done = set()
    for path in args.out.glob("netease_*.json"):
        query = json.loads(path.read_text(encoding="utf-8-sig"))["query"]
        done.update(query.get("keywords", []))
        if "keyword" in query:
            done.add(query["keyword"])
    done = {ranking.normalized(key) for key in done}
    pending = {}
    for search in searches:
        key = ranking.normalized(search.keyword)
        if key not in done:
            pending.setdefault(key, search).aliases.update(search.aliases)
    if not pending:
        return
    try:
        run = ncm.client()
    except PermissionError:
        raise RuntimeError("无法读取网易云授权目录，请在已授权的 Windows 终端重跑原命令") from None
    if not ncm.logged_in(run):
        raise RuntimeError("请先通过 probe_netease.py --login 完成授权")
    batch = {}
    songs = {}
    failed = 0

    def flush():
        if batch:
            query = dict(keywords=list(batch), matched_ids=dict(batch), limit=5)
            export_json("netease", query, list(songs.values()), output_path(args.out, "netease", query))
            batch.clear()
            songs.clear()

    try:
        for number, search in enumerate(list(pending.values())[:args.netease]):
            keyword = search.keyword
            if number:
                time.sleep(args.interval)
            try:
                result = run("搜索", "search", "song", "--keyword", keyword,
                             "--userInput", f"搜索歌曲 {keyword}")
                candidates = ncm.songs_from(result)
            except ncm.SongResponseError as exc:
                failed += 1
                print(f"搜索「{keyword}」失败，{exc}。保留待重试。", file=sys.stderr)
                continue
            except RuntimeError as exc:
                raise RuntimeError(f"搜索「{keyword}」失败，{exc}") from exc
            same_title = [song for song in candidates if match_key(song["title"] or "") == match_key(search.title)]
            hits = [song for song in same_title if search.matches(song)]
            hits.sort(key=lambda song: song["visible"] is not True)
            unique = {}
            for song in hits:
                unique.setdefault(song["originalId"], song)
            kept = list(unique.values())[:5]
            batch[keyword] = [song["originalId"] for song in kept]
            for song in kept:
                songs[song["originalId"]] = song
            print(f"{keyword} 搜索返回 {len(candidates)} 条，同名 {len(same_title)} 条，同名同艺人 {len(hits)} 条，"
                  f"CLI 可见 {sum(s['visible'] is True for s in kept)} 条")
            if len(batch) >= args.netease_batch:
                flush()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired, KeyboardInterrupt):
        flush()
        raise
    flush()
    if len(pending) > args.netease:
        print("已达到本次网易云搜索上限，重复命令可继续")
    if failed:
        raise RuntimeError(f"网易云有 {failed} 个搜索词响应异常，其他结果已保存，重跑原命令可重试")


def collect(args):
    tasks = jobs(args)
    args.visible_index = visible_index(args.prefer_visible) if getattr(args, "prefer_visible", None) else {}
    args.out.mkdir(parents=True, exist_ok=True)
    searches = []
    counts = Counter()
    failures = 0

    def enqueue(rows, album_artist=""):
        if album_artist:
            preferred = preferred_ids(rows, args.visible_index)
            popularity = ranking.popular(ranking.artist_id(rows, album_artist), ncm.ENV_FILE)
            rows = sorted(rows, key=lambda r: (r["id"] in preferred, popularity.get(r["id"], (0, 0))), reverse=True)
        for row in rows:
            credits = row.get("artist-credit") or []
            artist = credits[0]["artist"]["name"] if credits else album_artist
            if credits and match_key(album_artist) in credit_names(credits[0]):
                artist = album_artist
            key = ranking.normalized(artist)
            if artist and (album_artist or counts[key] < args.per_artist):
                searches.append(Search(row["title"], artist, artist_names(row, artist)))
                counts[key] += 1

    if args.from_mb:
        rows = []
        for query, batch in existing_rows(args.from_mb):
            if query.get("strategy") == album_selection.STRATEGY:
                enqueue(album_selection.prefix(batch, args.backfill_target), query["artist"])
            else:
                rows.extend(batch)
        enqueue(ranking.select(rows, "", args.originals, args.variants,
                               preferred=preferred_ids(rows, args.visible_index)))
        if not searches:
            raise ValueError("没有可查询的 MusicBrainz 录音")
    for artist, title in tasks:
        if title:
            searches.append(Search(title, artist))
        try:
            rows = collect_artist(args, artist, title)
            if title:
                for row in rows:
                    searches[-1].aliases.update(artist_names(row, artist))
            elif args.netease:
                enqueue(rows, artist)
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            failures += 1
            detail = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            print(f"MusicBrainz {artist} 失败：{detail}。保留已完成页，重跑原命令可续抓。", file=sys.stderr)
    if args.netease:
        collect_sources(args, searches)
    print(f"采集目录 {args.out}，MusicBrainz 失败任务 {failures}，已有文件会跳过")
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artist", action="append", default=[])
    parser.add_argument("--sort", choices=("newest", "popular", "balanced"), default="newest",
                        help="按艺人选专辑：最新发行（默认）、热门优先、综合热度与发行时间")
    parser.add_argument("--from-mb", type=Path, help="使用已有 MusicBrainz 导出补搜网易云")
    parser.add_argument("--prefer-visible", type=Path, help="参考旧网易云导出，优先选取曾有可见音源的录音")
    parser.add_argument("--csv", type=Path, help="UTF-8，artist 必填，title 可空")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="按艺人采集的曲目目标，指定歌名时为每页条数，最多 100")
    parser.add_argument("--pages", type=int, default=1, help="按艺人采集时乘以 limit，指定歌名时为最大页数")
    parser.add_argument("--interval", type=float, default=5, help="请求间隔秒数，默认 5")
    parser.add_argument("--retries", type=int, default=5, choices=range(0, 9), help="MusicBrainz 每页最大重试次数")
    parser.add_argument("--netease", type=int, default=0, help="本次最多新增多少次网易云搜索")
    parser.add_argument("--netease-batch", type=int, default=20, help="每份网易云 JSON 的搜索次数")
    parser.add_argument("--per-artist", type=int, help="每位艺人的曲目目标，整张专辑收尾")
    parser.add_argument("--originals", type=int, choices=(1, 2, 3), default=1, help="同名普通专辑组或指定歌名原版上限")
    parser.add_argument("--variants", type=int, choices=(0, 1, 2), default=0, help="同名现场、混音、精选等专辑组或单曲变体上限")
    args = parser.parse_args()
    # Preserve recording search defaults without silently capping --limit 50 at ten.
    targets = []
    if args.limit is not None:
        targets.append(args.limit * args.pages)
    if args.per_artist is not None:
        targets.append(args.per_artist)
    args.backfill_target = min(targets, default=None)
    args.album_target = min(targets, default=10)
    if args.limit is None:
        args.limit = 25
    if args.per_artist is None:
        args.per_artist = 10
    if args.netease_batch < 1:
        parser.error("--netease-batch 必须是正整数")
    if args.from_mb and args.netease <= 0:
        parser.error("--from-mb 必须指定 --netease 搜索次数")
    if not (1 <= args.per_artist <= 10000 and 1 <= args.limit <= 100 and 1 <= args.pages and args.pages * args.limit <= 10000
            and 1 <= args.interval <= 60 and args.netease >= 0):
        parser.error("请检查每位艺人上限 (1–10000)、页数、每页条数、请求间隔 (1–60 秒) 和网易云次数")
    try:
        return collect(args)
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"采集失败 ({type(exc).__name__})，请检查输入、授权目录和网络，已有进度保留")


if __name__ == "__main__":
    sys.exit(main())
