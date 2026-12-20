"""Plan, probe or write catalog enrichment. Requires migration 005."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import time
from uuid import UUID

import httpx
import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

API = Path(__file__).resolve().parents[1]
if __package__ and __package__.startswith("api."):
    from ..app import catalog
    from . import music_metadata as providers
    from .import_catalog import snapshot, snapshot_paths, row_stamp
else:
    sys.path.insert(0, str(API))
    from app import catalog
    from scripts import music_metadata as providers
    from scripts.import_catalog import snapshot, snapshot_paths, row_stamp

TABLES = {"artist": "artists", "release_group": "release_groups",
          "recording": "recordings", "release": "releases"}
KINDS = {"musicbrainz": tuple(TABLES), "wikidata": tuple(TABLES),
         "listenbrainz": ("recording", "release_group"),
         "popularity": ("recording", "artist", "release_group"),
         "mb_snapshot": ("recording",), "netease": ("album",)}


def saved_aliases(root):
    latest = {}
    for path in snapshot_paths(root):
        if not path.name.startswith("musicbrainz_"):
            continue
        stamp, source, rows = snapshot(path)
        if source != "musicbrainz":
            continue
        for row in rows:
            key = str(UUID(row["id"]))
            names = [a for a in providers.aliases(row) if a["name"] != row.get("title")]
            observed = row_stamp(row, stamp)
            if names and (key not in latest or observed > latest[key][0]):
                latest[key] = (observed, {"aliases": names})
    return latest


def plan(db, source, kind, args):
    if source == "netease":
        rows = db.execute("""
            WITH albums AS (
              SELECT DISTINCT s.album->>'originalId' AS key,
                upper(coalesce(s.album->>'encryptedId',s.album->>'id')) AS encrypted
              FROM catalog.source_tracks s JOIN catalog.source_matches m ON m.source_id=s.id
              WHERE s.provider='netease' AND m.status='confirmed'
            )
            SELECT key, encrypted, a.fetched_at FROM albums
            LEFT JOIN catalog.netease_albums a ON a.original_id=key AND a.encrypted_id=encrypted
            WHERE key ~ '^[0-9]+$' AND encrypted ~ '^[A-F0-9]{32}$' ORDER BY key
        """).fetchall()
        pairs = {}
        for row in rows:
            key = row["key"]
            if args.album_id and key != args.album_id:
                continue
            if key in pairs:
                raise ValueError("同一网易云专辑有多个加密 ID，请先核对")
            pairs[key] = row
        return {k: r["encrypted"] for k, r in pairs.items() if args.force or not r["fetched_at"]}

    rows = db.execute(f"""
        SELECT e.mbid::text AS key, m.data->>'id' AS qid,m.data->'source_qids' AS source_qids,
               m.fetched_at, b.data AS mb,
          EXISTS(SELECT FROM catalog.listenbrainz_popularity p
            WHERE p.kind=%(kind)s AND p.mbid=e.mbid AND p.day=(now() AT TIME ZONE 'UTC')::date) AS today
        FROM catalog.{TABLES[kind]} e
        LEFT JOIN catalog.entity_metadata m
            ON m.kind=%(kind)s AND m.mbid=e.mbid AND m.provider=%(source)s
        LEFT JOIN catalog.entity_metadata b
            ON %(source)s='wikidata' AND b.kind=%(kind)s AND b.mbid=e.mbid AND b.provider='musicbrainz'
        WHERE (%(mbid)s::uuid IS NULL OR e.mbid=%(mbid)s::uuid) ORDER BY e.mbid
    """, dict(kind=kind, source=source, mbid=args.mbid)).fetchall()
    saved = saved_aliases(args.exports) if source == "mb_snapshot" else {}
    pending = {}
    for row in rows:
        key = row["key"]
        aux = None
        done = row["fetched_at"] is not None
        if source == "wikidata":
            aux = providers.wikidata_ids(row["mb"] or {})
            if not aux:
                continue
            done = (row["source_qids"] or [row["qid"]]) == aux
        if source == "mb_snapshot":
            if key not in saved:
                continue
            aux = saved[key]
            done = done and row["fetched_at"] >= aux[0]
        if source == "popularity":
            done = row["today"]
        if not done or args.force:
            pending[key] = aux
    return pending


def save(db, source, kind, key, data, stamp):
    if source == "netease":
        db.execute("""
            INSERT INTO catalog.netease_albums AS a
                (original_id, encrypted_id, name, language, company, genre, translated_name, alias,
                 brief_description, description, cover_url, publish_time_ms, artists, fetched_at)
            VALUES (%(original_id)s,%(encrypted_id)s,%(name)s,%(language)s,%(company)s,%(genre)s,
                    %(translated_name)s,%(alias)s,%(brief_description)s,%(description)s,%(cover_url)s,
                    %(publish_time_ms)s,%(artists)s,%(stamp)s)
            ON CONFLICT (original_id) DO UPDATE SET
              encrypted_id=excluded.encrypted_id,name=excluded.name,language=excluded.language,
              company=excluded.company,genre=excluded.genre,translated_name=excluded.translated_name,
              alias=excluded.alias,brief_description=excluded.brief_description,
              description=excluded.description,cover_url=excluded.cover_url,
              publish_time_ms=excluded.publish_time_ms,artists=excluded.artists,fetched_at=excluded.fetched_at
            WHERE a.fetched_at <= excluded.fetched_at
        """, dict(data, artists=Jsonb(data["artists"]), stamp=stamp))
    elif source == "popularity":
        db.execute("""
            INSERT INTO catalog.listenbrainz_popularity AS p (kind,mbid,listeners,listens,fetched_at)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (kind,mbid,day) DO UPDATE
            SET listeners=excluded.listeners,listens=excluded.listens,fetched_at=excluded.fetched_at
            WHERE p.fetched_at <= excluded.fetched_at AND
              (excluded.listeners IS NOT NULL OR p.listeners IS NULL) AND
              (excluded.listens IS NOT NULL OR p.listens IS NULL)
        """, (kind, key, data["listeners"], data["listens"], stamp))
    else:
        db.execute("""
            INSERT INTO catalog.entity_metadata AS m (kind,mbid,provider,data,fetched_at)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (kind,mbid,provider) DO UPDATE
            SET data=excluded.data,fetched_at=excluded.fetched_at WHERE m.fetched_at <= excluded.fetched_at
        """, (kind, key, source, Jsonb(data), stamp))


def fetch(client, run, source, kind, pending, keys):
    if source == "mb_snapshot":
        return {k: pending[k][1] for k in keys}
    if source == "musicbrainz":
        return {k: providers.musicbrainz(kind, k) for k in keys}
    if source == "netease":
        return {k: providers.netease(run, k, pending[k]) for k in keys}
    if source == "wikidata":
        ids = sorted({qid for k in keys for qid in pending[k]})
        docs = {}
        for start in range(0, len(ids), 50):
            if start:
                time.sleep(1)
            docs.update(providers.wikidata(client, ids[start:start + 50]))
        result = {}
        for key in keys:
            doc = providers.resolve_wikidata(kind, key, pending[key], docs)
            if doc is None:
                print(f"{kind} {key} 候选 {','.join(pending[key])} 缺失或反向 MBID 无法唯一匹配，"
                      "已跳过，请复核", file=sys.stderr)
                continue
            result[key] = doc
        return result
    if source == "listenbrainz":
        return providers.listenbrainz(client, kind, keys)
    return providers.popularity(client, kind, keys)


def execute(db, client, args, kind):
    source = args.source
    pending = plan(db, source, kind, args)
    keys = list(pending)[:args.limit]
    print(f"{source}/{kind} 待处理 {len(pending)}，本次 {len(keys)}", flush=True)
    if not keys or not (args.apply or args.probe):
        return 0
    run = None
    if source == "netease":
        run = providers.default_cli if args.default_cli else providers.ncm.client()
    size = {"musicbrainz": 1, "netease": 1, "wikidata": 10, "mb_snapshot": 100}.get(source, 25)
    counts = Counter()
    failed = 0
    for index in range(0, len(keys), size):
        batch = keys[index:index + size]
        if index and source not in ("mb_snapshot", "musicbrainz"):
            time.sleep(1)
        stamp = datetime.now(timezone.utc)
        try:
            results = fetch(client, run, source, kind, pending, batch)
            if args.apply:
                with db.transaction():
                    for key, data in results.items():
                        when = pending[key][0] if source == "mb_snapshot" else stamp
                        save(db, source, kind, key, data, when)
            failed += len(batch) - len(results)
            for data in results.values():
                counts.update(k for k, v in data.items() if v is not None and v not in ([], {}, ""))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, psycopg.Error) as exc:
            failed += len(batch)
            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            print(f"{kind} 批次 {batch[0]} 等 {len(batch)} 条失败：{type(exc).__name__} "
                  f"{status or getattr(exc, 'sqlstate', '')}", file=sys.stderr)
            if status in (401, 403, 429, 503) or isinstance(exc, psycopg.Error):
                raise
    print(f"有效响应 {len(keys)-failed}，失败 {failed}，非空字段数 {dict(counts)}")
    return failed


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, choices=KINDS)
    parser.add_argument("--kind", choices=[*TABLES, "album"], help="默认处理所选来源的全部适用层级")
    parser.add_argument("--mbid", type=UUID)
    parser.add_argument("--album-id", help="网易云数字专辑 ID")
    parser.add_argument("--exports", type=Path, default=API / "exports")
    parser.add_argument("--default-cli", action="store_true", help="显式使用本机 CLI 默认授权目录")
    parser.add_argument("--limit", type=int, default=5, help="每个层级最多处理多少条，默认 5")
    parser.add_argument("--force", action="store_true", help="重新查询已补齐的记录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--probe", action="store_true", help="请求并统计，不写数据库")
    mode.add_argument("--apply", action="store_true", help="请求并写入数据库")
    args = parser.parse_args()
    if args.kind and args.kind not in KINDS[args.source]:
        parser.error("该来源不支持此实体类型")
    if args.limit < 1 or (args.source == "netease" and args.limit > 5000):
        parser.error("--limit 必须为正数，网易云单次最多 5000 张")
    if args.source == "netease" and args.mbid:
        parser.error("网易云请使用 --album-id")
    if (args.album_id or args.default_cli) and args.source != "netease":
        parser.error("--album-id 与 --default-cli 只适用于网易云")
    if args.source == "mb_snapshot" and not args.exports.is_dir():
        parser.error("快照目录不存在")
    return args


def main():
    args = arguments()
    try:
        with catalog.connect() as db, httpx.Client(timeout=20, headers={"User-Agent": providers.mb.USER_AGENT}) as client:
            failures = sum(execute(db, client, args, kind)
                           for kind in ([args.kind] if args.kind else KINDS[args.source]))
        if not (args.apply or args.probe):
            print("预览模式。--probe 请求但不入库，--apply 请求并写入。")
        return int(bool(failures))
    except PermissionError:
        print("无法访问本机授权目录。若已配置默认 CLI，可显式指定 --default-cli。", file=sys.stderr)
    except RuntimeError as exc:
        # Errors from probe_netease and the MusicBrainz rate limiter are sanitized.
        print(f"补全中止：{exc}", file=sys.stderr)
    except (HTTPException, psycopg.Error, OSError, subprocess.TimeoutExpired, httpx.HTTPError,
            ValueError, KeyError, TypeError, AttributeError) as exc:
        # Avoid exposing raw service responses, local credentials or database URLs.
        print(f"补全中止 {type(exc).__name__} {getattr(exc, 'sqlstate', '')}，"
              "请检查迁移 005、接口权限、输入和网络。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
