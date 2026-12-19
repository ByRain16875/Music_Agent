"""Read one AcousticBrainz highlevel JSON or compare an extracted dump with the catalog."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import sys
from uuid import UUID

import psycopg
from fastapi import HTTPException

if __package__ and __package__.startswith("api."):
    from ..app import catalog
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app import catalog

FILENAME = re.compile(r"([0-9a-fA-F-]{36})-\d+\.json")
MOODS = ("happy", "sad", "relaxed", "aggressive", "party")


def extract(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    tags = data["metadata"]["tags"]
    ids = tags["musicbrainz_recordingid"]
    if not isinstance(ids, list) or len(ids) != 1:
        raise ValueError("缺少唯一录音 MBID")
    key = UUID(ids[0])
    name = FILENAME.fullmatch(path.name)
    if name and UUID(name[1]) != key:
        raise ValueError("文件名与录音 MBID 不一致")
    scores, versions = {}, {}
    for mood in MOODS:
        model = data["highlevel"].get("mood_" + mood)
        if model is None:
            continue
        # probability is the winning class's score, which may be not_<mood>.
        score = model["all"][mood]
        if type(score) not in (float, int) or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("无效分类分数 " + mood)
        scores[mood] = score
        versions[mood] = model.get("version", {}).get("models_essentia_git_sha")
    if not scores:
        raise ValueError("没有支持的情绪分类")
    return dict(recording_mbid=str(key), title=tags.get("title"), artist=tags.get("artist"),
                scores=scores, model_versions=versions)


def coverage(root, catalog_ids):
    files = Counter()
    verified = set()
    invalid = 0
    for path in root.rglob("*.json"):
        match = FILENAME.fullmatch(path.name)
        if not match:
            invalid += 1
            continue
        try:
            key = UUID(match[1])
            files[key] += 1
            if key in catalog_ids:
                extract(path)
                verified.add(key)
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            invalid += 1
    return dict(named_files=files.total(), unique_mbids=len(files), catalog=len(catalog_ids),
                filename_matches=len(files.keys() & catalog_ids), verified_matches=len(verified),
                invalid_or_unrecognized=invalid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="highlevel 单个 JSON 或解压后的目录")
    args = parser.parse_args()
    try:
        if args.path.is_dir():
            with catalog.connect() as db:
                ids = {r["mbid"] for r in db.execute("SELECT mbid FROM catalog.recordings")}
            result = coverage(args.path, ids)
        else:
            result = extract(args.path)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError, AttributeError, KeyError, psycopg.Error, HTTPException) as exc:
        print(f"检查失败 {type(exc).__name__}，请核对路径、highlevel 格式或数据库连接", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
