"""No network, real credentials, audio or personal playlist data."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from app import playlist_agent as agent, playlist_model as model
from app.playlist_tags import classify


def track(num, title="Sample", artist="演唱者", album="合辑"):
    return SimpleNamespace(netease_id=str(num), title=title, artist=artist, album=album, duration_ms=90000)


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    def local(scope, songs):
        for song in songs.values():
            song["state"] = "pending"
    monkeypatch.setattr(agent.song_profiles, "sync", local)
    monkeypatch.setenv("TOKENHUB_API_KEY", "")
    monkeypatch.setenv("TOKENHUB_REGION", "guangzhou")
    for key in ("OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL"):
        monkeypatch.setenv(key, "")
    monkeypatch.setattr(agent, "evidence", lambda ids, scope: {})


def run(tracks, message="分析歌单", mode="local", scope="private-owner", history=None):
    question = agent.Question(message=message, mode=mode, history=history or [])
    return asyncio.run(agent.analyze(tracks, scope, question))


def test_evidence_and_unknowns():
    song = classify(track(1, "晚风 (粤语版) (Live)", album="悲伤爵士"), {
        "language": "国语", "genre": "Pop", "tags": ["indie rock", "rock", "progressive metal"],
        "profile": {"moods": ["dreamy", "relaxed"], "lyrical_moods": ["joyful"]}})
    assert song["language"] == ["粤语"] and song["edition"] == ["现场"]
    assert song["genre"] == ["摇滚", "金属"] and song["mood"] == ["梦幻", "放松"]
    assert song["sources"]["genre"] == "曲库录音标签"
    assert classify(track(2, "Hello", artist="日本歌手"), {})["language"] == []
    assert classify(track(3, "未知"), {"pure_music": True, "language": "英语"})["instrumental"] == ["纯音乐"]
    assert classify(track(4, "未知"), {"language": "英语"})["sources"]["language"] == "专辑资料推测"


def test_local_graph_order_coverage_and_follow_up(monkeypatch):
    monkeypatch.setenv("TOKENHUB_API_KEY", "mock")
    monkeypatch.setattr(agent, "evidence", lambda ids, scope: {"12": {"tags": ["pop", "rock"]}})
    songs = [track(12, "放松 (粤语版)"), track(11, "放松"), track(7, "Untitled", "乙")]
    result = run(songs)
    assert result["report"]["stats"]["genre"] == {"known": 1, "counts": {"流行": 1, "摇滚": 1}}
    assert "不到一半" in result["report"]["review"] and "1 对" in result["report"]["advice"]
    assert result["report"]["duration_ms"] == 270000 and result["model"]["configured"]
    assert "粤语" in run(songs, "第 1 首风格")["answer"]
    assert "未知 2 首" in run(songs, "语种分布")["answer"]
    assert "第 3 首" in run(songs, "《Untitled》的语种")["answer"]
    assert "放松 1 首" in run(songs, "粤语歌的情绪分布")["answer"]
    reply = run(songs, "其中有哪些粤语歌", history=[{"question": "哪些歌适合放松", "answer": "2 首"}])
    assert "有 1 首" in reply["answer"] and "放松 (粤语版)" in reply["answer"]
    assert "未知" in run(songs, "哪些是爵士")["answer"]
    assert "未配置" not in result["model"]["notice"]


def test_partial_rows_and_synonyms(monkeypatch):
    row = {"index": 0, "language": ["普通话"], "genre": ["rock", "invalid"], "mood": ["忧郁"]}
    rows = [row, dict(row, index=1), dict(row, index=1), dict(row, index=2, mood=None),
            dict(row, index=4, language=["纯音乐"]), dict(row, index=9), None]
    result = model.parse_rows(rows, 5)
    assert set(result) == {0, 4}
    assert result[0] == dict(language=["国语"], genre=["摇滚"], mood=["忧伤"], instrumental=[], edition=[])
    assert result[4]["instrumental"] == ["纯音乐"] and not result[4]["language"]
    assert not model.parse_rows({}, 2)


def test_metadata_precedence():
    song = classify(track(1, "A (英语版)"), {"metadata": {
        "mark": 131073, "originCoverType": 2, "alia": ["Live"], "pop": 99,
        "wiki": {"language": "英语", "genres": ["爵士"]}}, "tags": ["pop"]})
    assert not song["language"] and song["instrumental"] == ["纯音乐"]
    assert song["edition"] == ["翻唱", "现场"] and song["genre"] == ["爵士"]
    assert not classify(track(1), {"metadata": {"pop": 100}})["genre"]


def test_same_name_different_artists(monkeypatch):
    monkeypatch.setattr(agent, "evidence", lambda ids, scope: {k: {"metadata": {"artist_ids": [k]}} for k in ids})
    result = run([track(11), track(12), track(11)])
    assert result["report"]["artist_count"] == 2
    assert "相邻" not in result["report"]["advice"]


def test_fallback_and_input_validation(monkeypatch):
    assert "未配置" in run([track(1)], mode="enhance")["model"]["notice"]
    monkeypatch.setenv("TOKENHUB_API_KEY", "mock")

    async def unavailable(*args, **kwargs):
        raise httpx.ConnectTimeout("unavailable")

    monkeypatch.setattr(httpx.AsyncClient, "post", unavailable)
    result = run([track(1, "舒缓民谣")], "情绪分布", mode="online")
    assert not result["online"] and "放松 1 首" in result["answer"]
    assert "超时" in result["model"]["notice"]
    assert result["songs"][0]["genre"] == ["民谣"]

    with pytest.raises(ValidationError):
        agent.Question(message="  ")


@pytest.mark.parametrize("base, endpoint", [
    ("https://example.org", "https://example.org/v1/chat/completions"),
    ("https://example.org/v1/", "https://example.org/v1/chat/completions"),
    ("https://example.org/proxy/api/v2", "https://example.org/proxy/api/v2/chat/completions"),
    ("http://127.0.0.1:1234/v1/chat/completions/", "http://127.0.0.1:1234/v1/chat/completions"),
])
def test_third_party_urls(base, endpoint):
    assert model.chat_endpoint(base) == endpoint


@pytest.mark.parametrize("base", ["example.org", "ftp://example.org", "https://user:password@example.org",
                                 "https://example.org?key=secret", "https://example.org/#comment"])
def test_invalid_provider_fails_closed(monkeypatch, base):
    monkeypatch.setenv("TOKENHUB_API_KEY", "must-not-be-sent")
    monkeypatch.setenv("OPENAI_BASE_URL", base)
    result = run([track(1)], mode="enhance")
    assert not result["model"]["configured"] and "OPENAI_BASE_URL" in result["model"]["notice"]
    assert "secret" not in str(result) and "password" not in str(result)


def test_custom_gateway(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("OPENAI_BASE_URL=https://gateway.example.org/proxy/v1/\n"
                   "OPENAI_API_KEY=test-key\nOPENAI_MODEL=vendor/example\n", encoding="utf-8")
    monkeypatch.setattr(model, "ENV", env)
    for key in ("OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL"):
        monkeypatch.delenv(key)
    monkeypatch.setenv("TOKENHUB_API_KEY", "legacy-key")
    calls = []

    def send(request):
        assert request.url == "https://gateway.example.org/proxy/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "vendor/example" and body["stream"] is False
        assert "thinking" not in body and "response_format" not in body
        data = json.loads(body["messages"][1]["content"])
        calls.append(data)
        if "songs" in data:
            content = '```json\n{"songs":[{"index":0,"language":["日语"],"genre":[],"mood":[]}]}\n```'
        else:
            content = '{"answer":"来自自定义接口的回答"}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(send), **kw))
    assert run([track(1)])["model"]["provider"] == "gateway.example.org"
    assert not calls
    batch = [{"identity_data": vars(track(1)), "local_tags": {}}]
    parsed, _ = asyncio.run(model.annotate(model.settings(), batch))
    assert parsed[0]["language"] == ["日语"]
    result = run([track(1)], mode="online")
    assert result["online"] and "来自自定义接口的回答" in result["answer"] and len(calls) == 2
    assert "test-key" not in repr(result) and "test-key" not in repr(model.settings())
    assert run([track(1)], "语种呢", mode="online")["online"] and len(calls) == 3


def test_incomplete_custom_config_and_auth_failure(monkeypatch):
    monkeypatch.setenv("TOKENHUB_API_KEY", "legacy-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://gateway.example.org/v1")
    assert not run([track(1)])["model"]["configured"]
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    assert not model.settings().url
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    async def denied(*args, **kwargs):
        return httpx.Response(401, text="sensitive response", request=httpx.Request("POST", model.settings().url))

    monkeypatch.setattr(httpx.AsyncClient, "post", denied)
    result = run([track(1)], mode="online")
    assert not result["online"] and "401" in result["model"]["notice"]
    assert "sensitive response" not in repr(result)
