"""Read a highlevel or lowlevel AcousticBrainz JSON, or check a dump against the catalog."""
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


def lowlevel(data):
    rhythm, tonal, audio = data["rhythm"], data["tonal"], data["lowlevel"]
    values = {
        "bpm": rhythm["bpm"], "onset_rate": rhythm.get("onset_rate"),
        "danceability_raw": rhythm.get("danceability"), "key_strength": tonal.get("key_strength"),
        "dynamic_complexity": audio.get("dynamic_complexity"),
        "average_loudness": audio.get("average_loudness"),
    }
    for value in values.values():
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError("无效音频分析值")
    if values["bpm"] is None or values["bpm"] <= 0:
        raise ValueError("无效 BPM")
    return dict(values, key=tonal.get("key_key"), scale=tonal.get("key_scale"))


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
    identity = dict(recording_mbid=str(key), title=tags.get("title"), artist=tags.get("artist"))
    if "lowlevel" in data:
        return dict(identity, measurements=lowlevel(data), version=data["metadata"].get("version", {}))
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
    classifiers = {}
    for model, label in (("danceability", "danceable"), ("voice_instrumental", "instrumental"),
                         ("timbre", "bright"), ("mood_acoustic", "acoustic"), ("mood_electronic", "electronic")):
        if model in data["highlevel"]:
            score = data["highlevel"][model]["all"][label]
            if type(score) not in (float, int) or not 0 <= score <= 1:
                raise ValueError("无效分类分数 " + label)
            classifiers[label] = score
    return dict(identity, scores=scores, classifiers=classifiers, model_versions=versions)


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
    parser.add_argument("path", type=Path, help="highlevel 或 lowlevel 单个 JSON 或解压后的目录")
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
        print(f"检查失败 {type(exc).__name__}，请核对路径、归档格式或数据库连接", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
