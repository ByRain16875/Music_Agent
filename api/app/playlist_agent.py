"""An analysis graph for one authenticated NetEase playlist snapshot."""
from collections import Counter
import re
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field

from . import playlist_model, song_profiles
from .playlist_tags import EDITIONS, FIELDS, GENRES, LANGUAGES, MOODS, classify, evidence


class Turn(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=2000)


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message: str = Field(min_length=1, max_length=500)
    history: list[Turn] = Field(default_factory=list, max_length=4)
    mode: Literal["local", "enhance", "online"] = "local"


class State(TypedDict, total=False):
    tracks: list
    scope: str
    themes: list[str]
    wiki: list[str]
    question: Question
    songs: list[dict]
    model: dict
    report: dict
    answer: str
    online: bool


def collect(state: State, runtime: Runtime[playlist_model.ModelConfig]):
    tracks, scope = state["tracks"], state["scope"]
    unique = {t.netease_id: t for t in tracks}
    facts = evidence(list(unique), scope)
    songs = {key: classify(t, facts.get(key, {})) for key, t in unique.items()}
    wiki = [key for key, song in songs.items()
            if (not song["genre"] or not (song["language"] or song["instrumental"]))
            and "wiki" not in (facts.get(key, {}).get("metadata") or {})]
    song_profiles.sync(scope, songs)
    return {"songs": [songs[t.netease_id] for t in tracks], "wiki": wiki,
            "model": song_profiles.status(songs, runtime.context)}


def distribution(songs, field):
    counts = Counter(label for song in songs for label in song[field])
    return {"counts": dict(counts.most_common()), "known": sum(bool(s[field]) for s in songs)}


def summarize(state: State):
    songs = state["songs"]
    total = len(songs)
    stats = {field: distribution(songs, field) for field in FIELDS}
    sources = {k: dict(Counter(s["sources"][k] for s in songs if k in s["sources"])) for k in FIELDS}
    # Keep distinct platform credits separate without exposing their IDs in chat.
    credits = [(s["artist"], s["artist_ids"]) for s in songs]
    groups = Counter(pair for pair in credits if pair[0] != "未知歌手")
    names = Counter(name for name, _ in groups)
    seen = Counter()
    artists = Counter()
    for (name, _), n in groups.items():
        seen[name] += 1
        label = f"{name}（署名 {seen[name]}）" if names[name] > 1 else name
        artists[label] = n
    times = [s["duration_ms"] for s in songs if s["duration_ms"]]
    review = []
    if artists:
        name, hits = artists.most_common(1)[0]
        review.append(f"{total} 首歌里有 {len(artists)} 组已知艺人署名。")
        if hits > 1:
            review.append(f"「{name}」出现 {hits} 次，占全单 {hits/total:.0%}。")
        elif len(artists) > 1:
            review.append("每组已知署名只出现一次，适合用来发现不同的声音。")
    else:
        review.append(f"全单共 {total} 首，缺少艺人署名。")
    for field in ("language", "instrumental", "genre", "mood"):
        known, counts = stats[field]["known"], stats[field]["counts"]
        if not known:
            continue
        first = next(iter(counts))
        review.append(f"有{FIELDS[field]}线索的 {known} 首中，" + "、".join(
            f"{k} {n} 首" for k, n in list(counts.items())[:2]) + "。")
        if field == "mood" and known >= max(3, total * .6) and counts[first] > known / 2:
            review.append(f"在这 {known} 首中，「{first}」是较突出的情绪，可以把这组歌作为连续收听的主段。")
    if any(stats[k]["known"] * 2 < total for k in ("language", "genre", "mood")):
        review.append("部分标签覆盖不到一半，不宜据此概括全单。")
    repeated = sum(a == b and a[0] != "未知歌手" for a, b in zip(credits, credits[1:]))
    if repeated and len(artists) > 1:
        advice = f"有 {repeated} 对相邻歌曲署名相同。想增加变化，可以在这些位置穿插其他艺人的歌。"
    elif len(artists) == 1 and sum(artists.values()) == total and total > 1:
        advice = "这张歌单适合作为艺人专辑式收藏，建议按专辑分段，再把现场版和原版放在一起对照听。"
    elif total > 1:
        advice = f"可以用《{songs[0]['title']}》和《{songs[-1]['title']}》试听首尾，再把听感接近的曲目排在中段。"
    else:
        advice = "目前只有一首歌，可围绕它补充几首同风格作品，再比较整体听感。"
    return {"report": {"total": total, "duration_ms": sum(times), "timed": len(times),
                       "artists": dict(artists.most_common(5)), "artist_count": len(artists),
                       "sources": sources, "themes": state["themes"], "stats": stats, "review": "".join(review), "advice": advice}}


TOPICS = {"instrumental": "器乐|纯音乐", "language": "语种|语言|哪国", "genre": "曲风|风格|类别|流派|类型",
          "mood": "情绪|氛围|心情|听感", "edition": "版本"}
LABELS = {"instrumental": ["纯音乐"], "language": LANGUAGES, "genre": GENRES, "mood": list(MOODS.values()), "edition": list(EDITIONS)}


def local_answer(question, report, songs):
    text = question.message
    history = question.history
    if history and re.search("其中|这些|它们|举例|具体哪些|那几首|上面", text):
        text = history[-1].question + " " + text
    number = re.search(r"第\s*(\d{1,6})\s*首", text)
    title = re.search("《([^》]+)》", text)
    if number or title:
        if title:
            positions = [i for i, song in enumerate(songs, 1) if song["title"].casefold() == title[1].casefold()]
            if not positions:
                return "没有找到这个歌名，可以按歌单里的序号提问。", []
            if len(positions) > 1:
                return f"有多个同名版本，请指定序号，如第 {positions[0]} 首。", []
            index = positions[0]
        else:
            index = int(number[1])
        if not 1 <= index <= len(songs):
            return f"这张歌单只有 {len(songs)} 首，请检查序号。", []
        song = songs[index-1]
        lines = [f"第 {index} 首《{song['title']}》 · {song['artist']}"]
        for field, title in FIELDS.items():
            labels = "、".join(song[field])
            lines.append(f"{title} · {labels}（{song['sources'][field]}）" if labels else title + "未知")
        return "\n".join(lines), [song]
    for alias, label in {"英文": "英语", "日文": "日语", "韩文": "韩语", "普通话": "国语",
                         "伤感": "忧伤", "悲伤": "忧伤", "轻松": "放松", "说唱": "嘻哈"}.items():
        text = text.replace(alias, label)
    filters = {}
    for field in FIELDS:
        choices = LABELS[field]
        values = [label for label in choices if label.casefold() in text.casefold()]
        if field == "language" and "中文" in values:
            values = list(dict.fromkeys([*values, "国语", "粤语", "闽南语"]))
        if values:
            filters[field] = values
    if filters:
        matches = [s for s in songs if all(any(v in s[k] for v in values) for k, values in filters.items())]
        labels = "、".join("或".join(values) for values in filters.values())
        if not matches:
            return f"现有标签中没找到符合「{labels}」的歌，未知曲目没有计入。", []
        for field, pattern in TOPICS.items():
            if field not in filters and re.search(pattern, question.message):
                stat = distribution(matches, field)
                breakdown = "、".join(f"{k} {v} 首" for k, v in stat["counts"].items())
                return (f"「{labels}」共 {len(matches)} 首。{FIELDS[field]} · {breakdown or '暂无标签'}，"
                        f"未知 {len(matches)-stat['known']} 首。"), matches
        examples = "、".join(f"《{s['title']}》" for s in matches[:6])
        return f"符合「{labels}」的有 {len(matches)} 首，包括{examples}。", matches
    lines = []
    for field, pattern in TOPICS.items():
        if re.search(pattern, text):
            stat = report["stats"][field]
            labels = "、".join(f"{k} {n} 首" for k, n in stat["counts"].items())
            lines.append(f"{FIELDS[field]} · {labels or '暂无标签'}，未知 {len(songs)-stat['known']} 首。")
    if re.search("歌手|艺人|演唱|署名", text):
        names = "、".join(f"{k} {n} 首" for k, n in report["artists"].items())
        lines.append(f"共 {report['artist_count']} 组已知署名。" + names)
    if re.search("建议|优化|改进|排序|曲序|整理", text):
        lines.append(report["advice"])
    if re.search("时间|时长|多久", text):
        lines.append(f"有时长记录的 {report['timed']} 首共约 {round(report['duration_ms']/60000)} 分钟。")
    if lines:
        return "\n".join(lines), songs
    if re.search("评价|分析|总结|点评|怎么样|特点", text):
        return report["review"] + report["advice"], songs
    return "本地可以查标签、艺人和曲序。试试问“第 1 首是什么风格？”或“哪些歌适合放松？”", songs


async def respond(state: State, runtime: Runtime[playlist_model.ModelConfig]):
    question = state["question"]
    answer, sample = local_answer(question, state["report"], state["songs"])
    model = state["model"]
    if question.mode != "local" and not model["configured"]:
        model = {**model, "notice": model["notice"] or "未配置模型，已使用本地分析。"}
    if question.mode == "online" and model["configured"]:
        try:
            reply = await playlist_model.discuss(question.message, [t.model_dump() for t in question.history],
                                                 state["report"], sample, answer, runtime.context)
            if reply:
                scope = "、".join(f"{FIELDS[k]} {stat['known']} 首" for k, stat in state["report"]["stats"].items())
                return {"answer": f"全单 {len(state['songs'])} 首。以下判断仅限有标签的样本（{scope}）。\n{reply}", "online": True}
            notice = model["notice"] + "模型回复不可用，已使用本地回答。"
        except playlist_model.ModelRequestError as error:
            notice = f"{error}已使用本地回答。"
        model = {**model, "notice": notice}
    return {"answer": answer, "online": False, "model": model}


workflow = StateGraph(State, context_schema=playlist_model.ModelConfig)
workflow.add_sequence([collect, summarize, respond])
workflow.add_edge(START, "collect")
workflow.add_edge("respond", END)
graph = workflow.compile()


async def analyze(tracks, scope, question, themes=None):
    with tracing_context(enabled=False):
        result = await graph.ainvoke({"themes": themes or [], "tracks": tracks, "scope": scope, "question": question},
                                     context=playlist_model.settings())
    response = {k: result[k] for k in ("report", "answer", "online", "model")}
    response["wiki"] = result["wiki"]
    response["songs"] = [{k: song[k] for k in ("title", "artist", "sources", "state", "details", *FIELDS)} for song in result["songs"]]
    return response
