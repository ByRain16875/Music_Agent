"""Evidence used for playlist analysis. No audio, lyrics or remote lookups."""
import re

from .accounts import database

MOODS = dict(relaxed="放松", joyful="欢快", melancholic="忧伤", tense="紧张",
             aggressive="激烈", dreamy="梦幻", nostalgic="怀旧", uplifting="振奋")
LANGUAGES = "国语 中文 粤语 闽南语 英语 日语 韩语 法语 德语 西班牙语 葡萄牙语 俄语 意大利语 泰语 印地语 多语种 其他语种".split()
GENRES = "流行 摇滚 民谣 嘻哈 电子 古典 爵士 R&B 金属 朋克 乡村 蓝调 拉丁 雷鬼 灵魂乐 国风 戏曲 舞曲 氛围音乐 原声配乐 新世纪 世界音乐".split()
FIELDS = {"language": "语种", "genre": "曲风", "mood": "情绪", "edition": "版本", "instrumental": "器乐"}
GENRE_KEYS = dict(zip(GENRES, (
    r"流行|(?:[jkc]-)?pop", r"摇滚|rock", r"民谣|folk", r"嘻哈|说唱|hip[ -]?hop|rap",
    r"电子|electronic|edm|techno|dubstep", r"古典|classical", r"爵士|jazz", r"节奏布鲁斯|r(?:&| ?n ?)b",
    r"金属乐|metal", r"朋克|punk", r"乡村音乐|country", r"蓝调|blues", r"拉丁音乐|latin",
    r"雷鬼|reggae", r"灵魂乐|soul", r"国风|古风", r"戏曲|京剧|越剧", r"舞曲|dance|disco",
    r"氛围音乐|ambient", r"原声带|原声配乐|电影配乐|soundtrack|ost", r"新世纪音乐|new age", r"世界音乐|world music",
), strict=True))
MOOD_KEYS = {"放松": "放松|舒缓|轻松|治愈|chill|relaxing", "欢快": "欢快|欢乐|快乐|happy|joyful",
             "忧伤": "忧伤|伤感|悲伤|难过|心碎|sad|melancholy", "紧张": "紧张|惊悚|tense",
             "激烈": "激烈|狂暴|aggressive", "梦幻": "梦幻|梦境|dreamy", "怀旧": "怀旧|nostalgic",
             "振奋": "振奋|励志|热血|燃向|uplifting"}
EDITIONS = {"原曲": "原曲|原版", "现场": "现场版?|live", "伴奏": "伴奏|karaoke|off vocal", "翻唱": "翻唱|cover",
            "混音": "混音|remix|rework", "不插电": "不插电|unplugged|acoustic", "演示版": "小样|demo"}
LANG_KEYS = {"国语": "国语|普通话|mandarin", "中文": "中文|chinese", "英语": "英语|英文|english",
             "日语": "日语|日文|japanese", "韩语": "韩语|韩文|korean", "粤语": "粤语|广东话|cantonese",
             "闽南语": "闽南语", "法语": "法语|法文|french", "德语": "德语|德文|german",
             "西班牙语": "西班牙语|spanish", "纯音乐": "纯音乐|伴奏|instrumental|off vocal"}


def matches(text, patterns):
    return [label for label, pattern in patterns.items()
            if re.search(r"(?<![a-z])(?:" + pattern + r")(?![a-z])", text, re.I)][:3]


def evidence(ids, scope=None):
    # Optional catalog imports 003, 005 and 006 may not exist on a desktop.
    with database() as db:
        available = db.execute("""SELECT to_regclass('catalog.source_lyrics') AS lyrics,
            to_regclass('catalog.source_album_details') AS album,
            to_regclass('catalog.entity_metadata') AS metadata,
            to_regclass('catalog.recording_profiles') AS profile""").fetchone()
        columns = ["""ARRAY(SELECT t.name FROM catalog.recording_tags t
            WHERE t.recording_id=r.id AND t.votes>0 ORDER BY t.votes DESC,t.name LIMIT 12) AS tags"""]
        joins = []
        if available["lyrics"]:
            columns.append("l.pure_music")
            joins.append("LEFT JOIN catalog.source_lyrics l ON l.source_id=s.id")
        if available["album"]:
            columns.append("a.language,a.genre")
            joins.append("LEFT JOIN catalog.source_album_details a ON a.source_id=s.id")
        if available["metadata"]:
            columns.append("""ARRAY(SELECT t.name FROM catalog.entity_metadata e
                CROSS JOIN LATERAL jsonb_to_recordset(e.data->'tags') t(name text,votes int,genre_mbid uuid)
                WHERE e.kind='recording' AND e.mbid=r.mbid AND t.genre_mbid IS NOT NULL AND t.votes>0
                ORDER BY t.votes DESC,t.name LIMIT 12) AS genres""")
        if available["profile"]:
            columns.append("""(SELECT profile FROM catalog.recording_profiles p WHERE p.mbid=r.mbid
                AND profile->>'basis' <> 'unknown' ORDER BY (profile->>'basis'='documented') DESC,
                generated_at DESC LIMIT 1) AS profile""")
        result = db.execute(f"""SELECT s.original_id, {','.join(columns)}
            FROM catalog.source_tracks s
            LEFT JOIN catalog.source_matches m ON m.source_id=s.id AND m.status='confirmed'
            LEFT JOIN catalog.recordings r ON r.id=m.recording_id
            {' '.join(joins)}
            WHERE s.provider='netease' AND s.original_id=ANY(%s::text[])""", (ids,))
        facts = {row["original_id"]: row for row in result}
        if scope:
            for row in db.execute("""SELECT external_id,metadata FROM accounts.platform_tracks
                    WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s::text[])""", (scope, ids)):
                facts.setdefault(row["external_id"], {})["metadata"] = row["metadata"] or {}
        return facts


def classify(track, facts):
    sources, details = {}, {}
    meta = facts.get("metadata") or {}
    song = {"netease_id": track.netease_id, "title": track.title, "artist": track.artist, "album": track.album,
            "duration_ms": track.duration_ms, "artist_ids": tuple(meta.get("artist_ids") or ()),
            "sources": sources, "details": details, **{field: [] for field in FIELDS}}

    def put(field, labels, source, proof=None, trust="low"):
        if field == "language":
            if "纯音乐" in labels and not song["language"]:
                put("instrumental", ["纯音乐"], source, proof, trust)
            if song["instrumental"]:
                return
        if labels and not song[field]:
            song[field] = list(dict.fromkeys(labels))[:3]
            sources[field] = source
            details[field] = {"values": song[field], "source": source, "confidence": trust,
                              "evidence": proof or labels, "version": "local-v2"}

    profile = facts.get("profile") or {}
    if (meta.get("mark") or 0) & 131072:
        put("instrumental", ["纯音乐"], "网易云纯音乐标记", {"mark": meta["mark"]}, "high")
    wiki = meta.get("wiki") or {}
    language = wiki.get("language") or ""
    put("language", matches(language, LANG_KEYS) or ([language] if language else []),
        "网易云百科", language, "high")
    genres = wiki.get("genres") or []
    put("genre", [v for g in genres for v in (matches(g, GENRE_KEYS) or [g]) if v.strip()],
        "网易云百科", genres, "high")
    moods = wiki.get("mood") or []
    put("mood", [v for m in moods for v in (matches(m, MOOD_KEYS) or [m]) if v.strip()],
        "网易云百科", moods, "high")
    if facts.get("pure_music") and not song["language"]:
        put("instrumental", ["纯音乐"], "曲库纯音乐标记", {"pure_music": True}, "high")
    origin = {1: "原曲", 2: "翻唱"}.get(meta.get("originCoverType"))
    tags = [*facts.get("genres", []), *facts.get("tags", [])]
    put("genre", [v for tag in tags for v in matches(tag, GENRE_KEYS)], "曲库录音标签", tags, "medium")
    put("mood", [MOODS[m] for m in profile.get("moods", []) if m in MOODS], "曲库画像推测", profile.get("moods"))
    # Only explicit version labels count. Script and artist nationality do not identify vocals.
    version = re.findall(r"[（(【\[]([^）)】\]]+)[）)】\]]", track.title)
    if " - " in track.title:
        version.append(track.title.rsplit(" - ", 1)[1])
    if re.search(r"版|\bver(?:sion)?\b|伴奏|纯音乐|\binstrumental\b|\bremix\b", track.title, re.I):
        version.append(track.title)
    aliases = meta.get("alia") or []
    editions = [v for part in version + aliases for v in matches(part, EDITIONS)]
    if origin:
        extra = [v for v in editions if v not in ("原曲", "翻唱")]
        proof = {"originCoverType": meta["originCoverType"]}
        if extra:
            proof["version_text"] = version + aliases
        put("edition", [origin, *extra], "网易云版本标记" + ("及版本推测" if extra else ""),
            proof, "medium" if extra else "high")
    else:
        put("edition", editions, "曲名或别名推测", version + aliases)
    for parts, source in ((version, "曲名推测"), (aliases, "别名推测")):
        put("language", [v for part in parts for v in matches(part, LANG_KEYS)], source, parts)
    if profile.get("vocal_presence") == "instrumental":
        put("language", ["纯音乐"], "曲库画像推测", "instrumental")
    language = facts.get("language") or ""
    put("language", [language] if language in LANGUAGES else matches(language, LANG_KEYS), "专辑资料推测", language)
    genre = facts.get("genre") or ""
    put("genre", [genre] if genre in GENRES else matches(genre, GENRE_KEYS), "专辑资料推测", genre)
    for text, source in ((track.title, "曲名推测"), (track.album, "专辑名推测")):
        put("genre", matches(text, GENRE_KEYS), source, text)
        put("mood", matches(text, MOOD_KEYS), source, text)
    return song
