"""Import batches of probe JSON into catalog. Roll back unless --apply."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys

from dotenv import dotenv_values
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

if __package__:
    from .album_selection import STRATEGY, prefix
    from .music_names import local_names, match_key, simplified
    from .probe_export import album_cover, public_entity
else:
    from album_selection import STRATEGY, prefix
    from music_names import local_names, match_key, simplified
    from probe_export import album_cover, public_entity

ROOT = Path(__file__).resolve().parents[2]
EXPORTS = ROOT / "api" / "exports"
PACKAGE_DIRS = {"catalog", "extra", "generated", "lyrics", "pics"}


def snapshot_paths(root):
    """Find original batches and portable base snapshots, never parsing lyrics or paid results."""
    if not root.is_dir():
        return [root]
    paths = []
    for directory, subdirs, files in os.walk(root):
        if Path(directory) == root:
            subdirs[:] = [d for d in subdirs if d not in PACKAGE_DIRS]
        paths.extend(Path(directory) / name for name in files if name.endswith(".json"))
    paths.extend((root / "catalog").glob("*.json"))
    return sorted(paths)


def row_stamp(row, stamp):
    if "_catalog_fetched_at" not in row:
        return stamp
    original = datetime.fromisoformat(row["_catalog_fetched_at"])
    if original.tzinfo is None:
        raise ValueError("录音和音源的采集时间必须包含时区")
    return original


def description(item):
    return item.get("description") or item.get("annotation") or item.get("disambiguation") or None


def fill_directory(db, recordings):
    """Fill missing fields in existing catalogs without replaying matches or timestamps."""
    artists, groups = {}, {}
    for item in recordings:
        for obj in (item, *(item.get("releases") or [])):
            for credit in obj.get("artist-credit") or []:
                a = credit["artist"]
                artists.setdefault(a["id"], (a.get("type"), a.get("country"), description(a), a["id"]))
            g = obj.get("release-group")
            if g:
                groups.setdefault(g["id"], (g.get("first-release-date") or None, description(g), g["id"]))
    with db.cursor() as cur:
        cur.executemany("""UPDATE catalog.artists SET artist_type=coalesce(artist_type,%s),
            country=coalesce(country,%s), description=coalesce(description,%s)
            WHERE mbid=%s AND (artist_type IS NULL OR country IS NULL OR description IS NULL)""",
                        artists.values())
        cur.executemany("""UPDATE catalog.release_groups SET first_release_date=coalesce(first_release_date,%s),
            description=coalesce(description,%s) WHERE mbid=%s AND (first_release_date IS NULL OR description IS NULL)""",
                        groups.values())


def snapshot(path):
    return read_batch(path, None)[:3]


def read_batch(path, limit):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    stamp = datetime.fromisoformat(data["fetched_at"])
    if stamp.tzinfo is None:
        raise ValueError("fetched_at 必须包含时区")
    provider = data["provider"]
    if provider == "musicbrainz":
        rows = data["raw_response"]["recordings"]
    elif provider == "netease":
        rows = data["tracks"]
    else:
        raise ValueError("仅支持 musicbrainz 和 netease")
    if not isinstance(rows, list) or len(rows) != data["count"]:
        raise ValueError("count 与实际记录数不符")
    album = provider == "musicbrainz" and data.get("query", {}).get("strategy") == STRATEGY
    selected = prefix(rows, limit) if album else rows[:limit]
    return stamp, provider, selected, len(rows), album


def isrc(value):
    if not value:
        return None
    code = value.replace("-", "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", code):
        raise ValueError("ISRC 格式错误")
    return code


class Importer:
    def __init__(self, conn):
        self.db = conn
        self.recordings = set()
        self.sources = set()
        self.skipped = 0
        self.artists = {}

    def put(self, table, keys, **values):
        """Merge non-null fields. Only timestamped roots can reject stale snapshots."""
        fields = {**keys, **{k: v for k, v in values.items() if v is not None}}
        columns = sql.SQL(", ").join(map(sql.Identifier, fields))
        conflicts = sql.SQL(", ").join(map(sql.Identifier, keys))
        query = sql.SQL("INSERT INTO catalog.{} AS dest ({}) VALUES ({}) ON CONFLICT ({}) ").format(
            sql.Identifier(table), columns,
            sql.SQL(", ").join(sql.Placeholder() for _ in fields), conflicts)
        updates = []
        for key in fields:
            if key in keys:
                continue
            if key == "album":
                updates.append(sql.SQL("album = coalesce(dest.album, '{}'::jsonb) || EXCLUDED.album"))
            elif key == "artist_credits":
                updates.append(sql.SQL("artist_credits = CASE WHEN EXCLUDED.artist_credits = '[]'::jsonb "
                                       "THEN dest.artist_credits ELSE EXCLUDED.artist_credits END"))
            else:
                updates.append(sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(key)))
        if updates:
            query += sql.SQL("DO UPDATE SET ") + sql.SQL(", ").join(updates)
        else:
            query += sql.SQL("DO NOTHING")
        if "fetched_at" in fields:
            query += sql.SQL(" WHERE dest.fetched_at < EXCLUDED.fetched_at")
        if table in {"artists", "recordings", "release_groups", "releases", "media", "source_tracks"}:
            query += sql.SQL(" RETURNING id")
        cur = self.db.execute(query, list(fields.values()))
        if cur.description and cur.rowcount:
            return cur.fetchone()[0]

    def credits(self, kind, parent_id, item):
        for pos, credit in enumerate(item.get("artist-credit") or [], 1):
            artist = credit["artist"]
            names = local_names(credit)
            names.add(simplified(artist["name"]))
            names.discard(artist["name"])
            if names:
                aliases = artist.get("aliases") or []
                names.difference_update(a["name"] for a in aliases)
                artist = dict(artist, aliases=aliases + [{"name": name} for name in sorted(names)])
            # Search pages often repeat the same artist and dozens of aliases per release.
            cached = self.artists.get(artist["id"])
            if cached and cached[0] == artist:
                aid = cached[1]
            else:
                aid = self.put("artists", {"mbid": artist["id"]}, name=artist["name"],
                               artist_type=artist.get("type"), country=artist.get("country"),
                               description=description(artist),
                               sort_name=artist.get("sort-name"))
                for alias in artist.get("aliases") or []:
                    self.put("artist_aliases", {"artist_id": aid, "name": alias["name"],
                             "locale": alias.get("locale") or ""}, sort_name=alias.get("sort-name"),
                             alias_type=alias.get("type"), is_primary=alias.get("primary"))
                self.artists[artist["id"]] = (artist, aid)
            self.put(kind + "_artists", {kind + "_id": parent_id, "position": pos},
                     artist_id=aid, credited_name=credit.get("name") or artist["name"],
                     join_phrase=credit.get("joinphrase") or "")

    def release(self, rid, item):
        group = item.get("release-group")
        gid = None
        if group:
            gid = self.put("release_groups", {"mbid": group["id"]}, title=group["title"],
                           first_release_date=group.get("first-release-date") or None, description=description(group),
                           primary_type=group.get("primary-type"),
                           secondary_types=group.get("secondary-types") or None)
        eid = self.put("releases", {"mbid": item["id"]}, title=item["title"], group_id=gid,
                       status=item.get("status"), country=item.get("country"),
                       release_date=item.get("date") or None, track_count=item.get("track-count"),
                       release_events=Jsonb(item["release-events"]) if item.get("release-events") else None)
        self.credits("release", eid, item)
        for disc in item.get("media") or []:
            mid = self.put("media", {"release_id": eid, "position": disc["position"]},
                           mbid=disc.get("id"), format=disc.get("format"),
                           track_count=disc.get("track-count"))
            offset = disc.get("track-offset")
            for index, track in enumerate(disc.get("track") or [], 1):
                pos = track.get("position")
                if pos is None and offset is not None:
                    pos = offset + index
                self.put("release_tracks", {"mbid": track["id"]}, medium_id=mid,
                         recording_id=rid, position=pos, number=track.get("number"),
                         title=track["title"], duration_ms=track.get("length"))

    def musicbrainz(self, item, stamp, album=False):
        rid = self.put("recordings", {"mbid": item["id"]}, title=item["title"],
                       duration_ms=item.get("length"), first_release_date=item.get("first-release-date") or None,
                       disambiguation=item.get("disambiguation"), is_video=item.get("video"),
                       fetched_at=stamp)
        if rid is None:
            # A shared recording may already be newer, yet this track is missing.
            if album:
                release = item["releases"][0]
                track = release["media"][0]["track"][0]
                missing = self.db.execute(
                    "SELECT id FROM catalog.recordings WHERE mbid=%s AND NOT EXISTS "
                    "(SELECT FROM catalog.release_tracks WHERE mbid=%s)",
                    (item["id"], track["id"])).fetchone()
                if missing:
                    self.release(missing[0], release)
            self.skipped += 1
            return
        self.recordings.add(rid)
        self.credits("recording", rid, item)
        for code in item.get("isrcs") or []:
            self.put("recording_isrcs", {"recording_id": rid, "isrc": isrc(code)})
        for tag in item.get("tags") or []:
            self.put("recording_tags", {"recording_id": rid, "name": tag["name"]},
                     votes=tag.get("count"))
        for release in item.get("releases") or []:
            self.release(rid, release)

    def netease(self, item, stamp):
        original = str(item["originalId"])
        if not re.fullmatch("[0-9]+", original) or not item["title"].strip():
            raise ValueError("网易云歌曲 ID 或标题无效")
        credits = [public_entity(a) for a in item.get("artist_credits") or []]
        if not credits:
            credits = [{"name": name} for name in item.get("artists") or [] if isinstance(name, str)]
        album = public_entity(item["album"]) if item.get("album") else None
        if item.get("album") and (cover := album_cover(item["album"])):
            album["cover_url"] = cover
        sid = self.put("source_tracks", {"provider": "netease", "original_id": original},
                       encrypted_id=item.get("encryptedId") or None, title=item["title"],
                       artist_credits=Jsonb(credits), album=Jsonb(album) if album else None,
                       duration_ms=item.get("duration_ms"), isrc=isrc(item.get("isrc")),
                       visible=item.get("visible"), fetched_at=stamp)
        if sid is None:
            self.skipped += 1
        else:
            self.sources.add(sid)

    def candidates(self, auto_confirm=False):
        if not self.recordings and not self.sources:
            return 0
        params = dict(r=list(self.recordings), s=list(self.sources), auto=auto_confirm)
        # Both sides can arrive in separate imports. Convert distinct CJK labels once,
        # including existing rows, without changing display titles or artist credits.
        labels = self.db.execute("""
            SELECT DISTINCT label FROM (
                SELECT title FROM catalog.recordings
                UNION ALL SELECT title FROM catalog.source_tracks
                UNION ALL SELECT name FROM catalog.artists
                UNION ALL SELECT name FROM catalog.artist_aliases
                UNION ALL SELECT credited_name FROM catalog.recording_artists
                UNION ALL SELECT c->>'name' FROM catalog.source_tracks,
                    LATERAL jsonb_array_elements(artist_credits) c
            ) AS names(label) WHERE label ~ '[㐀-鿿]'
        """)
        params["labels"] = Jsonb({label: match_key(label) for (label,) in labels})

        def normalized(expression):
            return sql.SQL("coalesce(%(labels)s::jsonb ->> ({0}), "
                           "replace(lower(trim(regexp_replace(translate(normalize({0}, NFKC), "
                           "'’', chr(39)), '[[:space:]]+', ' ', 'g'))), ' (', '('))").format(sql.SQL(expression))

        statement = sql.SQL("""
            WITH affected AS (
                SELECT * FROM catalog.source_tracks
                WHERE provider='netease' AND (
                    id=ANY(%(s)s::uuid[])
                    OR isrc IN (SELECT isrc FROM catalog.recording_isrcs WHERE recording_id=ANY(%(r)s::uuid[]))
                    OR {title} IN (
                        SELECT {title} FROM catalog.recordings WHERE id=ANY(%(r)s::uuid[])))
            ), possible AS (
                SELECT i.recording_id, s.id AS source_id, 'isrc' AS method
                FROM catalog.recording_isrcs i
                JOIN affected s ON s.isrc=i.isrc
                UNION ALL
                SELECT r.id, s.id, 'metadata'
                FROM catalog.recordings r
                JOIN affected s ON {recording}={source}
                WHERE (s.isrc IS NULL OR (
                    NOT EXISTS (SELECT FROM catalog.recording_isrcs WHERE recording_id = r.id)
                    AND NOT EXISTS (SELECT FROM catalog.recording_isrcs WHERE isrc = s.isrc)))
                  AND EXISTS (
                      SELECT FROM catalog.recording_artists ra
                      JOIN catalog.artists a ON a.id = ra.artist_id
                      LEFT JOIN catalog.artist_aliases aa ON aa.artist_id = a.id
                      CROSS JOIN jsonb_array_elements(s.artist_credits) c
                      WHERE ra.recording_id = r.id
                        AND {credit} IN
                            ({artist}, {alias}, {credited})
                  )
            ), checked AS (
                SELECT p.*, (p.method='isrc' OR (
                    (r.duration_ms IS NULL OR s.duration_ms IS NULL OR abs(r.duration_ms-s.duration_ms)<=3000)
                    AND coalesce(r.disambiguation,'') !~* '(^|[^a-z])(live|remix|acoustic|demo|instrumental)([^a-z]|$)|现场|混音'
                    AND NOT coalesce((
                        SELECT bool_and(coalesce(g.secondary_types && ARRAY['Live','Remix'], false))
                        FROM catalog.release_tracks t
                        JOIN catalog.media d ON d.id=t.medium_id
                        JOIN catalog.releases e ON e.id=d.release_id
                        LEFT JOIN catalog.release_groups g ON g.id=e.group_id
                        WHERE t.recording_id=r.id
                    ), false)
                )) AS compatible
                FROM possible p
                JOIN catalog.source_tracks s ON s.id=p.source_id
                JOIN catalog.recordings r ON r.id=p.recording_id
            ), ranked AS (
                SELECT *, count(*) FILTER (WHERE compatible) OVER (PARTITION BY source_id) AS versions
                FROM checked
            ), choices AS (
                SELECT p.*, (%(auto)s AND compatible AND versions=1
                    AND NOT EXISTS (SELECT FROM catalog.source_matches m
                        WHERE m.source_id=p.source_id AND m.status='confirmed')) AS promote
                FROM ranked p
                WHERE p.recording_id=ANY(%(r)s::uuid[]) OR p.source_id=ANY(%(s)s::uuid[])
            )
            INSERT INTO catalog.source_matches AS dest
                (recording_id,source_id,method,status,reviewed_at,reason)
            SELECT recording_id,source_id,method,
                   CASE WHEN promote THEN 'confirmed' ELSE 'candidate' END,
                   CASE WHEN promote THEN now() END,
                   CASE WHEN promote THEN '自动匹配唯一录音' END
            FROM choices
            ON CONFLICT (recording_id,source_id) DO UPDATE
              SET status=excluded.status, reviewed_at=excluded.reviewed_at,
                  reason=excluded.reason, method=excluded.method
              WHERE dest.status='candidate' AND excluded.status='confirmed'
            RETURNING status
        """).format(title=normalized("title"), recording=normalized("r.title"),
                     source=normalized("s.title"), credit=normalized("c->>'name'"),
                     artist=normalized("a.name"), alias=normalized("aa.name"),
                     credited=normalized("ra.credited_name"))
        result = self.db.execute(statement, params).fetchall()
        confirmed = sum(row[0] == "confirmed" for row in result)
        if auto_confirm:
            print(f"自动确认 {confirmed} 条音源关联")
        return len(result) - confirmed


def run(db, paths, limit=None, auto_confirm=False, *, match=True):
    importer = Importer(db)
    batch = []
    for path in paths:
        try:
            batch.append((read_batch(path, limit), path))
        except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
            raise ValueError(f"{path.name} 文件读取或结构错误 ({type(exc).__name__})") from exc
    for (stamp, provider, selected, total, album), path in sorted(batch, key=lambda pair: pair[0][0], reverse=True):
        print(f"{path.name}  {provider}  {len(selected)}/{total}")
        if provider == "musicbrainz":
            try:
                fill_directory(db, selected)
            except (KeyError, TypeError, AttributeError, psycopg.Error) as exc:
                raise ValueError(f"{path.name} 艺人或专辑信息无效 ({type(exc).__name__})") from exc
        for index, row in enumerate(selected, 1):
            try:
                if provider == "musicbrainz":
                    importer.musicbrainz(row, row_stamp(row, stamp), album)
                else:
                    importer.netease(row, row_stamp(row, stamp))
            except (ValueError, KeyError, TypeError, AttributeError, psycopg.Error) as exc:
                detail = exc.sqlstate if isinstance(exc, psycopg.Error) else type(exc).__name__
                raise ValueError(f"{path.name} 第 {index} 条导入失败 ({detail})") from exc
    counts = len(importer.recordings), len(importer.sources), importer.skipped
    if auto_confirm:
        # Re-evaluate even previously imported snapshots using the latest database values.
        mbids = [r["id"] for (_, p, rows, _, _), _ in batch if p == "musicbrainz" for r in rows]
        originals = [str(r["originalId"]) for (_, p, rows, _, _), _ in batch if p == "netease" for r in rows]
        importer.recordings.update(row[0] for row in db.execute(
            "SELECT id FROM catalog.recordings WHERE mbid=ANY(%s::uuid[])", (mbids,)))
        importer.sources.update(row[0] for row in db.execute(
            "SELECT id FROM catalog.source_tracks WHERE provider='netease' AND original_id=ANY(%s::text[])",
            (originals,)))
    return *counts, importer.candidates(auto_confirm) if match else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="JSON 文件或目录（不递归）")
    parser.add_argument("--limit", type=int, help="每个文件导入前 N 条，专辑快照补齐末张专辑")
    parser.add_argument("--auto-confirm", action="store_true", help="自动确认本批可见且唯一的可靠音源")
    parser.add_argument("--apply", action="store_true", help="提交到数据库，默认预演后回滚")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit 必须为正数")
    url = os.getenv("DATABASE_URL") or dotenv_values(ROOT / ".env").get("DATABASE_URL")
    if not url:
        parser.error("请配置 DATABASE_URL")
    paths = sorted({p.resolve() for arg in args.inputs
                    for p in (arg.glob("*.json") if arg.is_dir() else [arg])})
    if not paths:
        parser.error("未找到 JSON 文件")
    try:
        with psycopg.connect(url, connect_timeout=5, autocommit=True) as db:
            print(f"目标库 {db.info.host}:{db.info.port}/{db.info.dbname}")
            with db.transaction(force_rollback=not args.apply):
                db.execute("SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'))")
                counts = run(db, paths, args.limit, args.auto_confirm)
    except ValueError as exc:
        print(f"未提交本批数据。{exc}", file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print(f"数据库操作失败 ({exc.sqlstate or type(exc).__name__})，请检查 DATABASE_URL、服务和迁移。",
              file=sys.stderr)
        return 1
    print("已提交" if args.apply else "预演已回滚，未写入")
    print("新增或更新录音 {}，音源 {}，跳过相同或旧快照 {}，新增候选 {}".format(*counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
