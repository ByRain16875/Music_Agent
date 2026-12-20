"""Read lyrics from the same visible NetEase source as playback."""
import re
import subprocess
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Response

from . import catalog, lyric_cache
from .accounts import desktop
from .player import ncm

router = APIRouter()
STAMP = re.compile(r"\[(\d{1,3}):([0-5]?\d)(?:[.:](\d{1,3}))?\]")
OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\]", re.I)
META = re.compile(r"^\[(?:ar|ti|al|by|offset|length|re|ve|au):.*\]$", re.I)


def parse_lrc(text):
    offset = OFFSET.search(text)
    shift = int(offset[1]) if offset else 0
    timed, plain = {}, []
    for raw in text.splitlines():
        raw = raw.strip().lstrip("\ufeff")
        if not raw or META.match(raw) or raw.startswith('{"t":'):
            continue
        stamps = STAMP.findall(raw)
        words = STAMP.sub("", raw).strip()
        if not stamps:
            plain.append(words)
        elif words:
            for minutes, seconds, fraction in stamps:
                ms = (int(minutes) * 60 + int(seconds)) * 1000 + int(fraction.ljust(3, "0"))
                timed[max(0, ms + shift)] = words
    return timed, plain


def lines_from(row):
    timed, plain = parse_lrc(row["lyric"] or "")
    if not timed:
        if row["txt_lyric"]:
            _, plain = parse_lrc(row["txt_lyric"])
        return [{"ms": None, "text": text, "translation": None} for text in plain]
    translations, _ = parse_lrc(row["trans_lyric"] or "")
    romanized, _ = parse_lrc(row["roma_lyric"] or "")
    lines = []
    for ms, text in sorted(timed.items()):
        line = {"ms": ms, "text": text, "translation": translations.get(ms)}
        if ms in romanized:
            line["romanization"] = romanized[ms]
        lines.append(line)
    return lines


def extract(payload):
    return lines_from(lyric_cache.normalize(payload))


def cached_lyrics(source):
    with catalog.connect() as db:
        cached = lyric_cache.read(db, source["source_id"])
        if cached and cached["fresh"]:
            return cached
        try:
            return lyric_cache.fetch_and_store(db, source, ncm.client())
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            if cached:
                return cached
            raise


@router.get("/api/tracks/{track_id}/lyrics", dependencies=[Depends(desktop)])
def lyrics(track_id: UUID, response: Response):
    response.headers["Cache-Control"] = "no-store"
    source = catalog.audio(str(track_id))
    try:
        row = cached_lyrics(source)
    except psycopg.Error:
        raise HTTPException(503, "歌词缓存不可用，请检查 PostgreSQL 和 003 迁移") from None
    except ncm.CommandUnavailable:
        raise HTTPException(501, "当前网易云 CLI 未开放歌词命令，请检查应用权限与 CLI 版本") from None
    except ncm.LoginRequired:
        raise HTTPException(403, "网易云歌词需要有效授权") from None
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
        raise HTTPException(502, "歌词暂不可用，请检查网易云授权、接口权限和网络") from None
    return {"lines": lines_from(row)}
