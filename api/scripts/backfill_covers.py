"""Verify public Cover Art Archive thumbnails for the catalog's default editions."""
import argparse
import asyncio
import sys
import os
from pathlib import Path
import time

from dotenv import dotenv_values
import httpx
import psycopg


if __package__ and __package__.startswith("api."):
    from ..app import covers
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app import covers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--warm", action="store_true", help="预热本机封面缓存，不更新数据库")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    env = Path(__file__).resolve().parents[2] / ".env"
    url = os.getenv("DATABASE_URL") or dotenv_values(env)["DATABASE_URL"]
    with psycopg.connect(url, autocommit=True) as db, httpx.Client(
        follow_redirects=True, timeout=8, headers={"User-Agent": "MusicAgent/0.1.0"}
    ) as client:
        if args.warm:
            rows = db.execute("""
                SELECT DISTINCT coalesce(e.cover_url,'https://coverartarchive.org/release/' || e.mbid || '/front-250'),
                       'https://coverartarchive.org/release-group/' || g.mbid || '/front-250'
                FROM catalog.track_cards c JOIN catalog.releases e ON e.id=c.release_id
                LEFT JOIN catalog.release_groups g ON g.id=e.group_id
                UNION SELECT DISTINCT album->>'cover_url', NULL FROM catalog.source_tracks
                WHERE album->>'cover_url' IS NOT NULL
                ORDER BY 1 LIMIT %s
            """, (args.limit,)).fetchall()
            print("本机已缓存", asyncio.run(covers.warm(rows)), "/", len(rows))
            return
        rows = db.execute("""
            SELECT DISTINCT e.id, e.mbid, g.mbid
            FROM catalog.track_cards c JOIN catalog.releases e ON e.id=c.release_id
            LEFT JOIN catalog.release_groups g ON g.id=e.group_id
            WHERE e.cover_url IS NULL ORDER BY e.id LIMIT %s
        """, (args.limit,)).fetchall()
        count = 0
        for key, release, group in rows:
            for kind, mbid in (("release", release), ("release-group", group)):
                if not mbid:
                    continue
                endpoint = f"https://coverartarchive.org/{kind}/{mbid}/front-250"
                time.sleep(1)
                try:
                    result = client.head(endpoint)
                except httpx.HTTPError:
                    continue
                if result.status_code == 429:
                    raise SystemExit("Cover Art Archive 限流，请稍后重试")
                if result.is_success and result.headers.get("content-type", "").startswith("image/"):
                    if args.apply:
                        db.execute("UPDATE catalog.releases SET cover_url=%s WHERE id=%s AND cover_url IS NULL",
                                   (endpoint, key))
                    count += 1
                    print(kind, mbid, flush=True)
                    break
        print("写入" if args.apply else "预演", count, "/", len(rows))


if __name__ == "__main__":
    main()
