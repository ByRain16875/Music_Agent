"""Preview or fetch NetEase lyrics for sources already imported from exports."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time

import psycopg
from fastapi import HTTPException

API = Path(__file__).resolve().parents[1]
if __package__ and __package__.startswith("api."):
    from ..app import catalog, lyric_cache
    from . import probe_netease as ncm
    from .import_catalog import snapshot
else:
    sys.path.insert(0, str(API))
    from app import catalog, lyric_cache
    from scripts import probe_netease as ncm
    from scripts.import_catalog import snapshot


def exported_ids(path):
    """Deduplicate across batches. Keep all historical IDs for comparison with the live DB."""
    files = sorted(path.rglob("*.json")) if path.is_dir() else [path]
    ids = {}
    for file in files:
        try:
            data = json.loads(file.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                continue
            if data.get("provider") == "netease":
                _, _, songs = snapshot(file)
            elif isinstance(data.get("data"), dict) and isinstance(data["data"].get("records"), list):
                songs = data["data"]["records"]
            else:
                continue
            for song in songs:
                if not isinstance(song, dict):
                    continue
                original = str(song.get("originalId", ""))
                encrypted = song.get("encryptedId") or song.get("id")
                if (re.fullmatch(r"[0-9]+", original) and isinstance(encrypted, str)
                        and re.fullmatch(r"[0-9a-fA-F]{32}", encrypted)):
                    ids.setdefault(original, set()).add(encrypted)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ValueError(f"导出文件不可读或格式错误：{file}") from exc
    return ids


def plan(db, ids, visible_only=False, force=False):
    sources = db.execute(f"""
        SELECT s.id AS source_id, s.original_id, s.encrypted_id, s.title, s.visible,
               {lyric_cache.FRESH} AS fresh
        FROM catalog.source_tracks s LEFT JOIN catalog.source_lyrics l ON l.source_id=s.id
        WHERE s.provider='netease' AND s.original_id=ANY(%s::text[])
        ORDER BY s.visible DESC NULLS LAST, s.original_id
    """, (list(ids),)).fetchall()
    counts = Counter(missing=len(ids) - len(sources))
    pending = []
    for source in sources:
        if source["encrypted_id"] not in ids[source["original_id"]]:
            counts["mismatch"] += 1
        elif visible_only and not source["visible"]:
            counts["hidden"] += 1
        elif source["fresh"] and not force:
            counts["cached"] += 1
        else:
            pending.append(source)
    return pending, counts


def backfill(db, sources, run, interval):
    failed = 0
    for i, source in enumerate(sources, 1):
        if i > 1:
            time.sleep(interval)
        prefix = f"[{i}/{len(sources)}] {source['original_id']} {source['title']}"
        try:
            row = lyric_cache.fetch_and_store(db, source, run)
        except (ncm.LoginRequired, ncm.CommandUnavailable):
            raise
        except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
            if isinstance(exc, RuntimeError) and "受限" in str(exc):
                raise
            failed += 1
            reason = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__
            print(f"{prefix} 失败，{reason}", flush=True)
            continue
        detail = "、".join(name for key, name in (
            ("lyric", "原文"), ("trans_lyric", "翻译"), ("txt_lyric", "纯文本"),
            ("roma_lyric", "音译")) if row[key])
        print(f"{prefix} 已缓存 {detail or '无歌词/纯音乐'}", flush=True)
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exports", type=Path, default=API / "exports", help="导出目录或单个 JSON")
    parser.add_argument("--apply", action="store_true", help="调用 CLI 并逐首提交，默认只预览")
    parser.add_argument("--limit", type=int, help="本次最多请求的歌曲数")
    parser.add_argument("--original-id", help="只处理指定的网易云数字 ID")
    parser.add_argument("--visible-only", action="store_true", help="仅处理 visible=true 的音源")
    parser.add_argument("--force", action="store_true", help="刷新仍有效的缓存")
    parser.add_argument("--interval", type=float, default=1.0, help="请求间隔秒数，默认 1")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit 必须大于 0")
    if not math.isfinite(args.interval) or args.interval < 0:
        parser.error("--interval 必须是非负有限数")
    try:
        ids = exported_ids(args.exports)
        if args.original_id:
            ids = {k: v for k, v in ids.items() if k == args.original_id}
        if not ids:
            raise ValueError("没有找到符合条件的网易云歌曲，请检查导出路径和 originalId")
        with catalog.connect() as db:
            pending, counts = plan(db, ids, args.visible_only, args.force)
            batch = pending[:args.limit]
            print(f"导出去重 {len(ids)}，未入库 {counts['missing']}，ID 不一致 {counts['mismatch']}，"
                  f"可见性过滤 {counts['hidden']}，缓存命中 {counts['cached']}，"
                  f"待抓取 {len(pending)}，本次 {len(batch)}")
            if not args.apply:
                for source in batch[:10]:
                    print(source["original_id"], source["title"])
                print("仅预览。添加 --apply 后才会请求歌词并入库。")
                return 0
            if not batch:
                return 0
            failed = backfill(db, batch, ncm.client(), args.interval)
            print(f"已缓存 {len(batch) - failed}，失败 {failed}")
            return int(bool(failed))
    except psycopg.Error as exc:
        print(f"数据库操作失败 ({exc.sqlstate or type(exc).__name__})，请检查连接及 003 迁移", file=sys.stderr)
    except HTTPException as exc:
        print(exc.detail, file=sys.stderr)
    except PermissionError:
        print("无法访问网易云授权目录，请使用原扫码用户运行", file=sys.stderr)
    except (RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"无法运行网易云 CLI ({type(exc).__name__})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
