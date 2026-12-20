"""Reset the local catalog, personal music references and exported snapshots."""
import argparse
import os
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
EXPORTS = ROOT / "api" / "exports"
TABLES = (
    "artist_aliases", "artists", "media", "recording_artists", "recording_isrcs",
    "recording_tags", "recordings", "release_artists", "release_groups", "release_tracks",
    "releases", "source_lyrics", "source_matches", "source_tracks",
)
ENRICHMENT_TABLES = ("entity_metadata", "listenbrainz_popularity", "netease_albums")


def exports():
    if not EXPORTS.exists():
        return []
    if EXPORTS.resolve() != EXPORTS or not EXPORTS.is_dir():
        raise SystemExit("导出目录指向其他位置，已取消")
    files = []
    for entry in EXPORTS.rglob("*"):
        if entry.is_symlink() or entry.is_junction() or not entry.resolve().is_relative_to(EXPORTS):
            raise SystemExit("导出目录内存在链接或目录联接，已取消")
        # Portable hand-off packages and paid annotations are independent backups.
        if entry.relative_to(EXPORTS).parts[0] in {"catalog", "extra", "lyrics", "pics", "generated"}:
            continue
        if entry.is_file() and entry.suffix.lower() == ".json":
            files.append(entry)
    return files


def reset_database(db, apply):
    db.execute("SET LOCAL lock_timeout = '5s'")
    db.execute("SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'))")
    db.execute("SELECT pg_advisory_xact_lock(hashtext('music_agent.accounts'))")
    tables = [sql.Identifier("catalog", name) for name in TABLES]
    if db.execute("SELECT FROM catalog.schema_migrations WHERE version=5").fetchone() is not None:
        tables.extend(sql.Identifier("catalog", name) for name in ENRICHMENT_TABLES)
    if db.execute("SELECT FROM catalog.schema_migrations WHERE version=6").fetchone() is not None:
        tables.append(sql.Identifier("catalog", "recording_profiles"))
    tables.extend(sql.Identifier("accounts", name) for name in ("playlists", "likes", "playback_events"))
    for table in tables:
        count = db.execute(sql.SQL("SELECT count(*) FROM {}").format(table)).fetchone()[0]
        print(table.as_string(db), count)
    queues = db.execute("SELECT count(*) FROM accounts.users WHERE cardinality(queue_ids)>0").fetchone()[0]
    print("有保存队列的账号", queues)
    if apply:
        db.execute(sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY RESTRICT").format(sql.SQL(", ").join(tables)))
        db.execute("UPDATE accounts.users SET queue_ids='{}' WHERE cardinality(queue_ids)>0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="清空曲库和个人音乐库并删除采集快照，保留迁移包和生成结果")
    args = parser.parse_args()
    files = exports()
    print(f"{EXPORTS}  共 {len(files)} 个 JSON，{sum(p.stat().st_size for p in files)} 字节")
    url = os.getenv("DATABASE_URL") or dotenv_values(ROOT / ".env").get("DATABASE_URL")
    if not url:
        raise SystemExit("未配置 DATABASE_URL")
    params = psycopg.conninfo.conninfo_to_dict(url)
    if (params.get("host") not in {"localhost", "127.0.0.1", "::1"}
            or params.get("dbname") != "music_agent" or params.get("port", "5432") != "5432"
            or params.get("hostaddr") or params.get("service")):
        raise SystemExit("仅允许本机 5432 端口的 music_agent 数据库")
    with psycopg.connect(url, connect_timeout=5) as db:
        if db.info.hostaddr not in {"127.0.0.1", "::1"} or db.info.port != 5432 or db.info.dbname != "music_agent":
            raise SystemExit("实际连接目标不符，已取消")
        print(f"{db.info.host}:{db.info.port}/{db.info.dbname}")
        reset_database(db, args.apply)
        if not args.apply:
            print("仅预览，未删除数据")
            return
    print("数据库已清空，正在删除导出 JSON")
    for file in files:
        if file.resolve() != file or file.is_symlink():
            raise SystemExit(f"路径已变化，终止文件清理 {file}")
        file.unlink()
    print(f"已删除 {len(files)} 个 JSON，剩余 {len(exports())} 个")


if __name__ == "__main__":
    main()
