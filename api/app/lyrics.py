"""Parse timed lyrics supplied by the desktop or offline importer."""
import re

from . import lyric_cache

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
