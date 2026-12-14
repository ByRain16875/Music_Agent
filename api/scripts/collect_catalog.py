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
    from . import probe_musicbrainz as mb, probe_netease as ncm, recording_selection as ranking
    from .probe_export import export_json
else:
    import probe_musicbrainz as mb
    import probe_netease as ncm
    import recording_selection as ranking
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
    if getattr(args, "visible_index", None):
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

        def page_request(stage, expr, limit, offset):
            key = json.dumps([expr, limit, offset])
            label = f"MusicBrainz {artist} {stage} offset={offset} limit={limit}"
            cached = db.execute("SELECT payload FROM pages WHERE key=?", (key,)).fetchone()
            if cached:
                print(f"{label}，复用已完成页", file=sys.stderr)
                return json.loads(zlib.decompress(cached[0]))
            print(label, file=sys.stderr)
            try:
                data = mb.search_query(expr, limit, offset, args.interval, getattr(args, "retries", 5))
            except httpx.HTTPStatusError as exc:
                raise RuntimeError(f"{label} HTTP {exc.response.status_code}") from None
            except httpx.RequestError as exc:
                raise RuntimeError(f"{label} {type(exc).__name__}") from None
            payload = zlib.compress(json.dumps(data, ensure_ascii=False).encode())
            with db:
                db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?)", (key, payload))
            return data

        picked, ordering = fetch_recordings(args, artist, title, page_request)
        query["ranking"] = ordering
        export_json("musicbrainz", query, [mb.summary(row) for row in picked], target,
                    raw_response={"recordings": picked, "count": len(picked)})
    checkpoint.unlink(missing_ok=True)
    return picked


def fetch_recordings(args, artist, title, page_request):
    size = min(args.pages * args.limit, args.per_artist)
    rows = []
    # Prefer released album tracks with identifiers. Broaden if the artist has few.
    if not title:
        expr = f"artist:{mb.phrase(artist)} AND status:official AND primarytype:album AND isrc:*"
        for page in range(args.pages):
            result = page_request(f"正式专辑 {page+1}/{args.pages}", expr, args.limit, page * args.limit)
            rows.extend(result["recordings"])
            if len(result["recordings"]) < args.limit or len(rows) >= result.get("count", 10000):
                break

    def selected(popularity=None):
        eligible = [row for row in rows if
                    (not row.get("artist-credit") or artist_names(row, artist))
                    and (not title or ranking.normalized(row["title"]) == ranking.normalized(title))]
        variants = max(args.variants, 1) if title else args.variants
        return ranking.select(eligible, artist, args.originals, variants, popularity, bool(title),
                              preferred=preferred_ids(eligible, getattr(args, "visible_index", {})))[:size]

    if sum(not ranking.family(row)[1] for row in selected()) < size:
        for page in range(args.pages):
            offset = page * args.limit
            result = page_request(f"普通搜索 {page+1}/{args.pages}", mb.expression(title, artist), args.limit, offset)
            rows.extend(result["recordings"])
            if len(result["recordings"]) < args.limit or offset + args.limit >= result.get("count", 10000):
                break

    popularity = {}
    if not title and rows:
        popularity = ranking.popular(ranking.artist_id(rows, artist), ncm.ENV_FILE)
        print(f"{artist} 排序依据", "ListenBrainz 听众数" if popularity else "发行与标签信息")
        # Fetch chart leaders even if they are outside the first search pages.
        existing = {row["id"] for row in rows}
        leaders = sorted(popularity, key=popularity.get, reverse=True)[:size]
        missing = [key for key in leaders if key not in existing]
        for start in range(0, len(missing), 20):
            expr = " OR ".join("rid:" + key for key in missing[start:start+20])
            result = page_request(f"热门录音补查 {start//20+1}/{(len(missing)+19)//20}", expr, 20, 0)
            rows.extend(result["recordings"])

    return selected(popularity), "listenbrainz" if popularity else "metadata"


def existing_rows(path):
    files = sorted(path.glob("*.json")) if path.is_dir() else [path]
    for file in files:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
        if data["provider"] == "musicbrainz":
            yield from data["raw_response"]["recordings"]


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
                    pair = ranking.normalized(song["title"]), ranking.normalized(name)
                    index.setdefault(pair, set()).add(song.get("duration_ms") or 0)
    return index


def credit_names(credit):
    entity = credit["artist"]
    return {ranking.normalized(name) for name in (
        credit.get("name"), entity["name"], *(a["name"] for a in entity.get("aliases") or [])
    ) if name}


def preferred_ids(rows, index):
    if not index:
        return set()
    return {row["id"] for row in rows if any(
        not length or not row.get("length") or abs(length - row["length"]) <= 3000
        for credit in row.get("artist-credit") or []
        for name in credit_names(credit)
        for length in index.get((ranking.normalized(row["title"]), name), ())
    )}


def artist_names(row, artist):
    for credit in row.get("artist-credit") or []:
        names = credit_names(credit)
        if ranking.normalized(artist) in names:
            return names
    return set()


@dataclass
class Search:
    title: str
    artist: str
    aliases: set[str] = field(default_factory=set)

    @property
    def keyword(self):
        return f"{self.title} {self.artist}"

    def matches(self, song):
        return (ranking.normalized(song["title"] or "") == ranking.normalized(self.title)
                and any(ranking.normalized(name) in self.aliases | {ranking.normalized(self.artist)}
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
            result = run("搜索", "search", "song", "--keyword", keyword,
                         "--userInput", f"搜索歌曲 {keyword}")
            hits = [song for song in ncm.songs_from(result) if search.matches(song)]
            hits.sort(key=lambda song: song["visible"] is not True)
            unique = {}
            for song in hits:
                unique.setdefault(song["originalId"], song)
            kept = list(unique.values())[:5]
            batch[keyword] = [song["originalId"] for song in kept]
            for song in kept:
                songs[song["originalId"]] = song
            print(f"{keyword} 同名同艺人 {len(kept)} 条，CLI 可见 {sum(s['visible'] is True for s in kept)} 条")
            if len(batch) >= args.netease_batch:
                flush()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired, KeyboardInterrupt):
        flush()
        raise
    flush()
    if len(pending) > args.netease:
        print("已达到本次网易云搜索上限，重复命令可继续")


def collect(args):
    tasks = jobs(args)
    args.visible_index = visible_index(args.prefer_visible) if getattr(args, "prefer_visible", None) else {}
    args.out.mkdir(parents=True, exist_ok=True)
    searches = []
    counts = Counter()
    failures = 0

    def enqueue(rows, default_artist=""):
        for row in rows:
            credits = row.get("artist-credit") or []
            artist = default_artist or (credits[0]["artist"]["name"] if credits else "")
            key = ranking.normalized(artist)
            if artist and counts[key] < args.per_artist:
                searches.append(Search(row["title"], artist, artist_names(row, artist)))
                counts[key] += 1

    if args.from_mb:
        rows = list(existing_rows(args.from_mb))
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
            else:
                enqueue(rows, artist)
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError, OSError, sqlite3.Error) as exc:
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
    parser.add_argument("--from-mb", type=Path, help="使用已有 MusicBrainz 导出补搜网易云")
    parser.add_argument("--prefer-visible", type=Path, help="参考旧网易云导出，优先选取曾有可见音源的录音")
    parser.add_argument("--csv", type=Path, help="UTF-8，artist 必填，title 可空")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=25, help="每页录音数，最多 100")
    parser.add_argument("--pages", type=int, default=1, help="每个查询的最大页数")
    parser.add_argument("--interval", type=float, default=5, help="请求间隔秒数，默认 5")
    parser.add_argument("--retries", type=int, default=5, choices=range(0, 9), help="MusicBrainz 每页最大重试次数")
    parser.add_argument("--netease", type=int, default=0, help="本次最多新增多少次网易云搜索")
    parser.add_argument("--netease-batch", type=int, default=20, help="每份网易云 JSON 的搜索次数")
    parser.add_argument("--per-artist", type=int, default=10, help="按艺人采集或补搜时每位最多选取的录音数")
    parser.add_argument("--originals", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--variants", type=int, choices=(0, 1, 2), default=0)
    args = parser.parse_args()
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
