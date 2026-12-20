"""Generate validated per-recording profiles from MusicBrainz exports using Tencent TokenHub."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from uuid import UUID

import httpx
from dotenv import dotenv_values

if __package__:
    from . import tokenhub_profiles as hub
    from .import_catalog import EXPORTS, snapshot, snapshot_paths, row_stamp
else:
    import tokenhub_profiles as hub
    from import_catalog import EXPORTS, snapshot, snapshot_paths, row_stamp

API = Path(__file__).resolve().parents[1]
ENV = API.parent / ".env"


def clean(value):
    return " ".join(value.split())[:160] if isinstance(value, str) else ""


def song_input(row):
    """Extract public identifiers. Text enrichment is handled separately for confirmed sources."""
    artists = [clean(c.get("name") or c["artist"]["name"]) for c in row["artist-credit"]]
    if not clean(row["title"]) or not artists or not all(artists):
        raise ValueError("缺少歌名或署名")
    tags = sorted({clean(t["name"]) for t in row.get("tags") or []
                   if (t.get("count") or 0) > 0 and clean(t.get("name"))})
    albums = sorted({clean(r["title"]) for r in row.get("releases") or [] if clean(r.get("title"))})
    length = row.get("length")
    song = dict(title=clean(row["title"]), artists=artists[:12], albums=albums[:3],
                version=clean(row.get("disambiguation")), recording_tags=tags[:12],
                first_release=clean(row.get("first-release-date"))[:10],
                duration_ms=length if type(length) is int and length > 0 else None)
    return {k: v for k, v in song.items() if v}


def read_exports(root):
    latest = {}
    stats = Counter()
    paths = snapshot_paths(root)
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            continue
        try:
            # NetEase snapshots can have many candidates per recording. Do not
            # turn source IDs into recordings or send their raw platform fields.
            if path.name.startswith("netease_"):
                stats["ignored"] += 1
                continue
            if not path.name.startswith("musicbrainz_"):
                doc = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(doc, dict) or doc.get("provider") != "musicbrainz":
                    stats["ignored"] += 1
                    continue
            stamp, provider, rows = snapshot(path)
            if provider != "musicbrainz":
                stats["ignored"] += 1
                continue
            stats["files"] += 1
            for row in rows:
                key = str(UUID(row["id"]))
                song = song_input(row)
                stats["rows"] += 1
                observed = row_stamp(row, stamp)
                if key not in latest or observed > latest[key][0]:
                    latest[key] = (observed, song)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError(f"导出快照格式错误 {path.name} ({type(exc).__name__})") from None
    if not latest:
        raise ValueError("未找到 MusicBrainz 录音快照")
    return {k: latest[k][1] for k in sorted(latest)}, stats


def lyric_text(raw):
    lines = []
    for line in (raw or "").splitlines():
        line = re.sub(r"^(?:\s*\[[^\]\n]{1,80}\])+", "", line).strip()
        if not line or re.match(r"^(?:作词|作曲|编曲|制作人|词|曲|演唱|lyricist|composer)\s*[:：]", line, re.I):
            continue
        if line not in lines:
            lines.append(line)
        if len(lines) == 100:
            break
    return "\n".join(lines)[:2400]


def add_text(db, songs):
    # Keep lyrics and album on the same confirmed edition. Prefer manual matches
    # and a usable lyric over an alternate edition with no supporting material.
    rows = db.execute("""
        SELECT r.mbid::text,s.title,s.artist_credits,a.name,l.pure_music,l.no_lyric,
               l.txt_lyric,l.lyric,a.description,a.brief_description
        FROM catalog.recordings r
        JOIN catalog.source_matches m ON m.recording_id=r.id AND m.status='confirmed'
        JOIN catalog.source_tracks s ON s.id=m.source_id AND s.provider='netease'
        LEFT JOIN catalog.source_lyrics l ON l.source_id=s.id
        LEFT JOIN catalog.source_album_details a ON a.source_id=s.id
        WHERE r.mbid=ANY(%s::uuid[])
        ORDER BY r.mbid,(m.method='manual') DESC,(m.method='isrc') DESC,
                 abs(s.duration_ms-r.duration_ms),s.original_id
    """, (list(songs),))
    best = {}
    for key, title, artists, album, pure, missing, plain, timed, desc, brief in rows:
        song = songs[key]
        text = {}
        if pure and not song.get("vocal_credit"):
            text["pure_music"] = True
        elif not pure and not missing:
            lyrics = lyric_text(plain) or lyric_text(timed)
            if lyrics:
                text["lyrics"] = lyrics
        description = (desc or "").strip() or (brief or "").strip()
        if description:
            # Keep a mention of this track even near the end of a long booklet.
            pos = description.casefold().find(title.casefold())
            start = max(0, pos - 750) if pos >= 0 else 0
            text["album_description"] = description[start:start+2000]
        score = (bool(text.get("lyrics") or pure), bool(description))
        if key in best and score <= best[key][0]:
            continue
        names = [clean(a.get("name")) for a in artists if isinstance(a, dict) and clean(a.get("name"))]
        edition = {"title": clean(title), "artists": names[:8], "album": clean(album)}
        best[key] = (score, {**text, "source_edition": edition})
    for key, (_, text) in best.items():
        songs[key].update(text)


def add_context(db, songs):
    """Only non-personal catalog evidence. Keep album and artist tags separate."""
    with db.transaction():
        for key, kind, tag, genre in db.execute("""
            SELECT r.mbid::text,t.kind,t.name,t.genre_mbid FROM catalog.recording_tag_evidence t
            JOIN catalog.recordings r ON r.id=t.recording_id
            WHERE r.mbid=ANY(%s::uuid[]) AND (t.genre_mbid IS NOT NULL OR t.kind='recording')
            ORDER BY r.mbid,t.kind,t.votes DESC,t.name
        """, (list(songs),)):
            tags = songs[key].setdefault(kind + "_genres" if genre else "recording_tags", [])
            if clean(tag) not in tags and len(tags) < 6:
                tags.append(clean(tag))
        for key, links in db.execute("""
            SELECT mbid::text,data->'relations' FROM catalog.entity_metadata
            WHERE kind='recording' AND provider='musicbrainz' AND mbid=ANY(%s::uuid[])
        """, (list(songs),)):
            credits = [r for r in links or [] if r.get("target") == "artist"]
            instruments = sorted({clean(a) for r in credits if r.get("type") == "instrument"
                                  for a in r.get("attributes", []) if clean(a)})
            if instruments:
                songs[key]["instruments"] = instruments[:10]
            if any(r.get("type") == "vocal" for r in credits):
                songs[key]["vocal_credit"] = True
                roles = sorted({clean(a) for r in credits if r.get("type") == "vocal"
                                for a in r.get("attributes", []) if clean(a)})
                if roles:
                    songs[key]["vocal_roles"] = roles[:8]
        add_text(db, songs)


def summary(song):
    return {k: ({"characters": len(v)} if k in ("lyrics", "album_description") else v)
            for k, v in song.items()}


def web_fields(evidence, references):
    return sorted(k for k, refs in evidence.items() if set(refs) & references.keys())


def fingerprint(song, model, search=None):
    data = json.dumps([hub.payload(model, song), search], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


def write_file(path, record):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as f:
            temp = Path(f.name)
            json.dump(record, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        temp.replace(path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def cached(path, key, song, model, search=None, *, previous_hash=None):
    if not path.exists():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if (record["recording_mbid"] != key or record["provider"] != "tokenhub"
                or record["model"] != model or record["version"] != hub.VERSION
                or record["input_hash"] != (previous_hash or fingerprint(song, model, search))
                or not datetime.fromisoformat(record["generated_at"]).tzinfo):
            return None
        fields = dict(record["profile"])
        basis = fields.pop("basis")
        references = record["search"]["references"]
        if not isinstance(references, dict) or (references and not search):
            return None
        profile = hub.Profile.model_validate(fields).verify(song, references)
        if basis != profile.basis:
            return None
        return record
    except (KeyError, TypeError, ValueError):
        return None


def previous_result(folder, prior, key, song, model, search_model, mode):
    # Local upgrade index covers old cache entries validated before changing prompts.
    data = json.dumps([key, song, model, search_model, mode], ensure_ascii=False, sort_keys=True)
    old = prior.get(hashlib.sha256(data.encode()).hexdigest())
    if not isinstance(old, str) or not re.fullmatch("[a-f0-9]{64}", old):
        return None
    record = cached(folder / key / (old + ".json"), key, song, model, mode, previous_hash=old)
    if record and record["search"].get("mode") == mode and record["search"].get("model") == search_model:
        return record
    return None


def import_records(db, records):
    from psycopg.types.json import Jsonb

    changed = 0
    missing = 0
    with db.transaction():
        for record in records:
            key = record["recording_mbid"]
            if not db.execute("SELECT 1 FROM catalog.recordings WHERE mbid=%s", (key,)).fetchone():
                print(f"跳过未入库录音 {key}", file=sys.stderr)
                missing += 1
                continue
            changed += db.execute("""
                INSERT INTO catalog.recording_profiles AS p
                    (mbid,model,version,input_hash,generated_at,profile,search_info)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (mbid,model,version) DO UPDATE SET
                    input_hash=excluded.input_hash,generated_at=excluded.generated_at,
                    profile=excluded.profile,search_info=excluded.search_info
                WHERE p.generated_at < excluded.generated_at
            """, (key, record["model"], record["version"], record["input_hash"],
                  record["generated_at"], Jsonb(record["profile"]), Jsonb(record["search"]))).rowcount
    print(f"本地导入 {changed} 条，未更新 {len(records)-changed-missing} 条，未入库 {missing} 条")
    return int(missing > 0)


def database():
    import psycopg
    url = os.getenv("DATABASE_URL") or dotenv_values(ENV).get("DATABASE_URL")
    if not url:
        raise ValueError("请先配置 DATABASE_URL")
    return psycopg.connect(url, autocommit=True, connect_timeout=5)


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--exports", type=Path, default=EXPORTS)
    p.add_argument("--out", type=Path, help="默认写入所选 exports 下的 generated/song_profiles")
    p.add_argument("--mbid", type=UUID, help="只选择一个录音 MBID")
    p.add_argument("--db-context", action="store_true", help="使用已确认音源的歌词、专辑介绍及曲库资料")
    sources = p.add_mutually_exclusive_group()
    sources.add_argument("--web-search", choices=("lite", "standard"), help="先用腾讯云检索公开资料，每首额外一次模型请求")
    sources.add_argument("--web-results", type=Path, help="使用已核对的单曲网页资料 JSON，仅处理文件指定的录音")
    p.add_argument("--require-web", action="store_true", help="检索无摘要时停止，未引用网页时返回非零状态")
    p.add_argument("--force", action="store_true", help="重新生成缓存结果，可能重复计费")
    p.add_argument("--retries", type=int, choices=range(4), default=0)
    p.add_argument("--search-budget", type=int, help="累计搜索次数达到阈值时不再开始下一首，按服务报告统计")
    p.add_argument("--token-budget", type=int, help="已报告的总 token 达到阈值后不再开始下一首")
    size = p.add_mutually_exclusive_group()
    size.add_argument("--limit", type=int, help="限定前 N 首，默认生成 3 首，离线导入全部匹配缓存")
    size.add_argument("--all", action="store_true", help="处理所有待补歌曲")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="实际调用腾讯云并写入本地 JSON")
    mode.add_argument("--import-db", action="store_true", help="仅导入当前匹配的本地结果，需迁移 007")
    args = p.parse_args()
    if args.out is None:
        args.out = (args.exports if args.exports.is_dir() else EXPORTS) / "generated" / "song_profiles"
    if args.search_budget is not None and (args.search_budget < 1 or not args.web_search):
        p.error("--search-budget 需要 --web-search 和正整数阈值")
    if args.token_budget is not None and args.token_budget < 1:
        p.error("--token-budget 需要正整数阈值")
    if args.require_web and not (args.web_search or args.web_results):
        p.error("--require-web 需指定 --web-search 或 --web-results")
    if (args.limit is not None and args.limit < 1) or (args.force and args.import_db):
        p.error("--limit 必须为正数，--import-db 不支持 --force")
    return args


def run(args):
    env = dotenv_values(ENV, encoding="utf-8-sig", interpolate=False)

    def setting(name, default=""):
        return (os.getenv(name) or env.get(name) or default).strip()

    model = setting("TOKENHUB_MODEL", hub.DEFAULT_MODEL)
    region = setting("TOKENHUB_REGION", "guangzhou")
    if region not in hub.ENDPOINTS:
        raise ValueError("TOKENHUB_REGION 仅支持 guangzhou 或 singapore")
    search_model = setting("TOKENHUB_SEARCH_MODEL", model)
    if args.web_search and region != "guangzhou":
        raise ValueError("TokenHub 联网搜索需使用广州地域")
    songs, stats = read_exports(args.exports)
    print(f"MusicBrainz 快照 {stats['files']} 份，跳过其他文件 {stats['ignored']} 份，"
          f"含迁移快照共 {stats['rows']} 行，去重后 {len(songs)} 条录音")
    supplied = None
    if args.web_results:
        try:
            doc = json.loads(args.web_results.read_text(encoding="utf-8-sig"))
            supplied = hub.web_sources(doc["search_results"])
            supplied_key = UUID(doc["recording_mbid"])
        except (KeyError, TypeError, AttributeError, ValueError):
            raise ValueError("网页资料需包含 recording_mbid 和 search_results") from None
        if not supplied or (args.mbid and supplied_key != args.mbid):
            raise ValueError("网页资料中没有有效摘要或录音 MBID 不匹配")
        print(f"使用文件中已提供的 {len(supplied)} 条网页资料，不调用搜索模型")
    if args.mbid or supplied:
        key = str(args.mbid or supplied_key)
        if key not in songs:
            raise ValueError("导出中找不到指定 MBID")
        songs = {key: songs[key]}
    if args.db_context:
        with database() as db:
            db.read_only = True
            add_context(db, songs)
        print("已确认音源的资料覆盖", {k: sum(k in song for song in songs.values())
                                      for k in ("lyrics", "album_description", "pure_music")})
    if args.web_search:
        print("联网检索", search_model, args.web_search, "，以服务返回的实际搜索次数和引用为准")
    folder = args.out / hub.VERSION
    prior_path = args.out / "prior-inputs.json"
    prior = json.loads(prior_path.read_bytes()) if prior_path.is_file() else {}
    if not isinstance(prior, dict):
        raise ValueError("旧缓存索引格式异常，请检查 prior-inputs.json")
    records, pending = [], []
    for key, original in songs.items():
        song = hub.compact_song(original)
        search = hub.search_payload(song, search_model, args.web_search) if args.web_search else supplied
        path = folder / key / (fingerprint(song, model, search) + ".json")
        record = cached(path, key, song, model, search)
        if not record and prior and args.web_search and not args.force:
            record = previous_result(folder, prior, key, original, model, search_model, args.web_search)
        if record and args.require_web and not args.force:
            used = web_fields(record["profile"]["evidence"], record["search"]["references"])
            if not used:
                if len(songs) == 1:
                    raise ValueError(f"{key} 缓存未引用网页，如需重试请指定 --force 与 --mbid")
                print(f"跳过未引用网页的缓存 {key}，如需重试请指定 --force 与 --mbid")
                continue
            if len(songs) == 1:
                print("缓存中引用网页的属性", ", ".join(used))
        if record:
            records.append(record)
        if args.force or not record:
            pending.append((key, song, path, search))
    print(f"模型 {model}，匹配缓存 {len(records)}，待生成 {len(pending)}，目录 {folder}")
    if records:
        profiles = [r["profile"] for r in records]
        counts = {k: sum(bool(p[k]) for p in profiles) for k in hub.Profile.model_fields if k != "evidence"}
        print("缓存判断依据", dict(Counter(p["basis"] for p in profiles)), "各项非空录音数", counts)
    if args.import_db:
        if not records:
            raise ValueError("没有匹配缓存，检查模型、--out、--web-search 和 --db-context 是否与生成时一致")
        with database() as db:
            return import_records(db, records if args.all else records[:args.limit])
    selected = pending if args.all else pending[:args.limit or 3]
    per_song = 2 if args.web_search else 1
    print(f"本次 {len(selected)} 首，每首 {per_song} 个模型请求，含重试至多 {len(selected)*per_song*(args.retries+1)} 次")
    if not args.apply:
        if selected:
            print("首条待发数据（长文本仅显示字数）", json.dumps(summary(selected[0][1]), ensure_ascii=False))
        print("仅预览。--apply 会向腾讯云发送上述歌曲资料并消耗额度。")
        return 0
    if not selected:
        return 0
    api_key = setting("TOKENHUB_API_KEY")
    if not api_key or not api_key.isascii() or any(c.isspace() for c in api_key):
        raise ValueError("请在项目根目录 .env 设置 TOKENHUB_API_KEY")
    failed = unknown = no_web = saved = 0
    budget = getattr(args, "search_budget", None)
    token_budget = getattr(args, "token_budget", None)
    totals = Counter()

    def count(stage, usage):
        totals[stage] += usage.get("total_tokens", 0)
        totals["缺失用量"] += int("total_tokens" not in usage)
        if stage == "搜索":
            totals["次数"] += usage.get("web_search_call", 0)
            totals["未报告"] += int("web_search_call" not in usage)
        print(f"{stage} token {usage.get('total_tokens', '未报告')}，输入 {usage.get('prompt_tokens', '未报告')}，"
              f"输出 {usage.get('completion_tokens', '未报告')}")

    try:
        with httpx.Client(timeout=httpx.Timeout(90, connect=10), follow_redirects=False) as client:
            for i, (key, song, path, search) in enumerate(selected, 1):
                if i == 4:
                    if unknown + failed == 3:
                        raise hub.ServiceError("前三首均无有效标注，停止以避免继续消耗额度")
                    if no_web == 3:
                        raise hub.ServiceError("前三首均未返回网页摘要，请检查联网插件和搜索模型，或去掉 --web-search")
                if token_budget and (totals["搜索"] + totals["标注"] >= token_budget or totals["缺失用量"]):
                    print("token 已达到阈值或服务未报告用量，本次不再开始下一首。")
                    break
                if budget and (totals["次数"] >= budget or totals["未报告"]):
                    print("搜索已达到阈值或服务未报告调用次数，本次不再开始下一首。")
                    break
                if i > 1:
                    time.sleep(1)
                stage = "搜索" if args.web_search else "标注"
                web, search_usage = supplied or {}, {}
                try:
                    if args.web_search:
                        web, search_usage = hub.search(client, hub.ENDPOINTS[region], api_key, search, args.retries)
                        count(stage, search_usage)
                        print(f"[{i}] 搜索调用 {search_usage.get('web_search_call', '未报告')}，可用网页摘要 {len(web)}")
                        if not web:
                            if args.require_web:
                                raise hub.ServiceError(f"未取得网页摘要，停止标注。搜索请求报告 {search_usage.get('total_tokens', '未知')} token")
                            no_web += 1
                            print("没有可引用的搜索摘要，本首仅使用本地资料", file=sys.stderr)
                    stage = "标注"
                    profile, usage = hub.generate(client, hub.ENDPOINTS[region], api_key, model, song, args.retries, web)
                    count(stage, usage)
                except hub.OutputError as exc:
                    count(stage, exc.usage)
                    print(f"[{i}] {key} {stage}失败，{exc}，保留原文件", file=sys.stderr)
                    failed += 1
                    continue
                if profile.excluded:
                    print(f"[{i}] 缺少可靠依据，已留空 {', '.join(profile.excluded)}")
                used = web_fields(profile.evidence, web)
                if search:
                    print("引用网页的属性", ", ".join(used) or "无")
                record = dict(recording_mbid=key, provider="tokenhub", model=model, version=hub.VERSION,
                              excluded=profile.excluded,
                              input_hash=path.stem, generated_at=datetime.now(timezone.utc).isoformat(),
                              song=summary(song), profile=dict(profile.model_dump(), basis=profile.basis), usage=usage,
                              search=dict(mode="provided" if supplied else args.web_search, used_fields=used,
                                          model=search_model if args.web_search else None,
                                          usage=search_usage, references={
                                              k: {"url": v["url"], "name": v["name"]} for k, v in web.items()}))
                write_file(path, record)
                saved += 1
                if len(selected) == 1:
                    print(song["title"], profile.model_dump_json(), path)
                unknown += int(profile.basis == "unknown")
                print(f"[{i}/{len(selected)}] {key} {profile.basis}", flush=True)
                if args.require_web and not used:
                    raise hub.ServiceError("已保存标注，但没有属性引用网页，请复核资料是否对应此录音")
    finally:
        print(f"已保存 {saved}，其中未知 {unknown}，校验失败 {failed}，未完成 {len(selected)-saved-failed}，"
              f"搜索调用 {totals['次数']} 次，搜索 {totals['搜索']}，标注 {totals['标注']}，"
              f"含失败响应已报告 token {totals['搜索']+totals['标注']}")
        if totals["未报告"] or totals["缺失用量"]:
            print("部分响应未报告搜索次数或 token，统计可能不完整。")
    return int(failed > 0)


def main():
    import psycopg
    try:
        return run(arguments())
    except (hub.ServiceError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
    except psycopg.Error as exc:
        print(f"数据库异常 {exc.sqlstate}，检查 DATABASE_URL 与所需迁移", file=sys.stderr)
    except OSError as exc:
        print(f"文件读写失败 {type(exc).__name__}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
