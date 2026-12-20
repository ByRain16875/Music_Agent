"""Restore an exported catalog or original batches offline, in one database transaction."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID

if __package__:
    from .common import EXPORTS, cli, inside
    from .init_db import initialize
else:
    from common import EXPORTS, cli, inside
    from init_db import initialize

from app import covers, lyric_cache
from scripts import backfill_metadata, import_catalog, enrich_song_profiles as profiles

CORE = ("catalog/musicbrainz_catalog.json", "catalog/netease_catalog.json")
DATA = {"extra/releases.json", "extra/matches.json", "extra/metadata.json", "extra/albums.json",
        "extra/popularity.json", "lyrics/lyrics.json", "generated/recording_profiles.json"}


def read_package(root):
    manifest = inside(root, "extra/manifest.json")
    if not manifest.is_file():
        if any((root / name).exists() for name in (*CORE, *DATA)):
            raise ValueError("迁移包缺少 extra/manifest.json，请重新导出或完整复制")
        return None, []
    index = json.loads(manifest.read_bytes())
    files = index["files"]
    if index["version"] != 1 or not isinstance(files, dict) or not (DATA | set(CORE)) <= files.keys():
        raise ValueError("不支持或不完整的曲库清单")
    docs, pics = {}, []
    for name, digest in files.items():
        pic = re.fullmatch(r"pics/([0-9a-f]{64})", name)
        generated = re.fullmatch(r"generated/song_profiles/scene-v2/[0-9a-f-]{36}/[a-f0-9]{64}\.json", name)
        if name not in CORE and name not in DATA and not pic and not generated:
            raise ValueError(f"清单包含未知路径 {name}")
        path = inside(root, name)
        if pic and path.stat().st_size > covers.LIMIT:
            raise ValueError(f"封面超过大小上限 {name}")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError(f"文件校验失败 {name}")
        if pic:
            if not covers.image_type(raw):
                raise ValueError(f"封面类型错误 {name}")
            pics.append((path, digest))
        elif name in DATA:
            docs[name] = json.loads(raw)
            if not isinstance(docs[name], list):
                raise ValueError(f"清单数据格式无效 {name}")
    return docs, pics


def restore_extra(db, docs):
    ids = {(provider, original): sid for provider, original, sid in db.execute(
        "SELECT provider,original_id,id FROM catalog.source_tracks")}
    recordings = dict(db.execute("SELECT mbid::text,id FROM catalog.recordings"))
    for row in docs["extra/matches.json"]:
        sid = ids[row["provider"], row["original_id"]]
        db.execute("""
            INSERT INTO catalog.source_matches AS m
                (recording_id,source_id,status,method,reason,reviewed_at)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (recording_id,source_id) DO UPDATE SET
                status=excluded.status,method=excluded.method,reason=excluded.reason,reviewed_at=excluded.reviewed_at
            WHERE m.status='candidate' AND excluded.status <> 'candidate'
        """, (recordings[row["mbid"]], sid, row["status"], row["method"], row["reason"], row["reviewed_at"]))
    for row in docs["extra/releases.json"]:
        db.execute("UPDATE catalog.releases SET cover_url=%s WHERE mbid=%s AND cover_url IS NULL",
                   (row["cover_url"], row["mbid"]))
    for row in docs["extra/metadata.json"]:
        if row["provider"] not in {"musicbrainz", "listenbrainz", "mb_snapshot", "wikidata"}:
            raise ValueError("曲库资料来源无效")
        backfill_metadata.save(db, row["provider"], row["kind"], row["mbid"], row["data"], row["fetched_at"])
    for row in docs["extra/popularity.json"]:
        backfill_metadata.save(db, "popularity", row["kind"], row["mbid"], row, row["fetched_at"])
    for row in docs["extra/albums.json"]:
        backfill_metadata.save(db, "netease", "album", row["original_id"], row, row["fetched_at"])
    for row in docs["lyrics/lyrics.json"]:
        lyric_cache.store(db, ids[row["provider"], row["original_id"]], row, row["fetched_at"])


def profile_records(root, stored):
    """Validate portable results independently of this machine's API key or model."""
    folder = inside(root, "generated/song_profiles/scene-v2")
    latest = {}
    stored = list(stored)
    for path in sorted(folder.glob("*/*.json")):
        doc = json.loads(inside(root, path.relative_to(root)).read_bytes())
        if (doc["version"] != "scene-v2" or doc["provider"] != "tokenhub"
                or path.stem != doc["input_hash"] or path.parent.name != doc["recording_mbid"]):
            raise ValueError(f"标注文件与录音标识不一致 {path.name}")
        stored.append(doc)
    for doc in stored:
        key = str(UUID(doc["recording_mbid"])), doc["model"], doc["version"]
        stamp = datetime.fromisoformat(doc["generated_at"])
        if not stamp.tzinfo or doc["provider"] != "tokenhub" or not re.fullmatch("[a-f0-9]{64}", doc["input_hash"]):
            raise ValueError("标注时间、来源或输入摘要无效")
        if doc["version"] == "scene-v2":
            fields = dict(doc["profile"])
            basis = fields.pop("basis")
            parsed = profiles.hub.Profile.model_validate(fields)
            refs = doc["search"].get("references", {})
            if basis != parsed.basis or any(
                ref not in {"track", "lyrics", "album"} and ref not in refs
                for sources in parsed.evidence.values() for ref in sources
            ):
                raise ValueError("标注与证据来源不一致")
        if key not in latest or stamp > latest[key][0]:
            latest[key] = stamp, doc
    return [r for _, r in latest.values()]


def restore_pictures(pictures, cache):
    for path, digest in pictures:
        target = inside(cache, path.name)
        if target.is_file() and covers.image_type(target.read_bytes()):
            continue
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"封面内容已变化 {path.name}")
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
        try:
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)


def restore(db, root, apply, cache=covers.ROOT):
    docs, pics = read_package(root)
    paths = [root / p for p in CORE] if docs else import_catalog.snapshot_paths(root)
    if not paths:
        raise ValueError("未找到迁移包或原始采集快照")
    records = profile_records(root, docs["generated/recording_profiles.json"] if docs else [])
    if apply:
        initialize(db)
    with db.transaction(force_rollback=not apply):
        db.execute("SELECT pg_advisory_xact_lock(hashtext('music_agent.catalog'))")
        import_catalog.run(db, paths, match=not docs)
        if docs:
            restore_extra(db, docs)
        if records and profiles.import_records(db, records):
            raise ValueError("存在未关联录音的标注，已取消本批导入")
        if apply and pics:
            restore_pictures(pics, cache)
    print("已提交" if apply else "预演已回滚", f"标注 {len(records)}，封面 {len(pics)}")


def main(db):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exports", type=Path, default=EXPORTS)
    parser.add_argument("--apply", action="store_true", help="先建表后写入曲库和本机封面缓存")
    args = parser.parse_args()
    restore(db, args.exports.resolve(), args.apply)


if __name__ == "__main__":
    cli(main)
