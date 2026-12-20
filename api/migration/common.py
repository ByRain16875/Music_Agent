"""Paths, database connection and CLI diagnostics shared by the offline tools."""
from pathlib import Path
import sys

import psycopg

API = Path(__file__).resolve().parents[1]
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

from scripts.enrich_song_profiles import database, write_file
from scripts.import_catalog import EXPORTS


def cli(main):
    try:
        with database() as db:
            print(f"目标库 {db.info.host}:{db.info.port}/{db.info.dbname}")
            main(db)
    except psycopg.Error as exc:
        print(f"数据库操作失败 {exc.sqlstate or type(exc).__name__}，请检查连接、表版本和外键", file=sys.stderr)
        sys.exit(1)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"操作失败 {exc}", file=sys.stderr)
        sys.exit(1)


def inside(root, name):
    path = root / name
    if root.resolve() not in path.resolve().parents or path.resolve() != root.resolve() / name:
        raise ValueError(f"不允许跳出数据目录或经过链接 {name}")
    return path
