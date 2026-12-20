"""Shared NetEase lyric ingestion for API reads and offline backfill."""

# Keep the public playback ID separate from the source ID. A recording can have
# several providers/editions and the same source may be confirmed after import.
FRESH = """l.fetched_at > now() - CASE
    WHEN l.no_lyric OR l.pure_music IS TRUE THEN interval '1 day'
    ELSE interval '30 days' END"""


def normalize(payload):
    if not isinstance(payload, dict) or payload.get("success") is False or str(payload.get("code", 200)) not in {"0", "200"}:
        raise ValueError("歌词响应失败")
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise ValueError("歌词响应缺少 data")

    def text(*keys):
        for key in keys:
            value = data.get(key)
            if isinstance(value, dict):
                value = value.get("lyric")
            if isinstance(value, str) and value.strip():
                if "\x00" in value:
                    raise ValueError("歌词包含非法字符")
                return value
        return None

    return {
        "lyric": text("lyric", "lrc"),
        "trans_lyric": text("transLyric", "tlyric", "translatedLyric"),
        "txt_lyric": text("txtLyric", "nonScrollingLyric"),
        "roma_lyric": text("romalrc", "romaLyric", "romaLrc"),
        "no_lyric": data.get("noLyric") is True,
        "pure_music": data.get("pureMusic") if isinstance(data.get("pureMusic"), bool) else None,
    }


def read(db, source_id):
    return db.execute(f"SELECT l.*, {FRESH} AS fresh FROM catalog.source_lyrics l "
                      "WHERE l.source_id=%s", (source_id,)).fetchone()


def fetch_and_store(db, source, run):
    payload = run("获取歌词", "song", "lyric", "--songId", source["encrypted_id"], "--output", "json")
    values = normalize(payload)
    data = payload.get("data", payload)
    original, encrypted = data.get("originalId"), data.get("songId")
    if not original and not encrypted:
        raise ValueError("响应缺少歌曲标识")
    if original and str(original) != source["original_id"]:
        raise ValueError("响应 originalId 不匹配")
    if encrypted and encrypted != source["encrypted_id"]:
        raise ValueError("响应 songId 不匹配")
    if not any(values[k] for k in ("lyric", "txt_lyric", "no_lyric", "pure_music")):
        raise ValueError("没有有效歌词或明确的无歌词标记")

    store(db, source["source_id"], values)
    return values


def store(db, source_id, values, fetched_at=None):
    """Share the same column allowlist between live fetches and offline restores."""
    db.execute("""
        INSERT INTO catalog.source_lyrics
            (source_id, lyric, trans_lyric, txt_lyric, roma_lyric, no_lyric, pure_music, fetched_at)
        VALUES (%(source_id)s, %(lyric)s, %(trans_lyric)s, %(txt_lyric)s,
                %(roma_lyric)s, %(no_lyric)s, %(pure_music)s, coalesce(%(stamp)s::timestamptz, now()))
        ON CONFLICT (source_id) DO UPDATE SET
            lyric=excluded.lyric, trans_lyric=excluded.trans_lyric,
            txt_lyric=excluded.txt_lyric, roma_lyric=excluded.roma_lyric,
            no_lyric=excluded.no_lyric, pure_music=excluded.pure_music,
            fetched_at=excluded.fetched_at
        WHERE %(stamp)s::timestamptz IS NULL OR catalog.source_lyrics.fetched_at < excluded.fetched_at
    """, {**values, "source_id": source_id, "stamp": fetched_at})
