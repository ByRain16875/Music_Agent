"""Conversation, selection and account boundaries. No model or NetEase traffic."""
import asyncio
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import accounts, main, playlist_model as model, recommendations as rec

URL = "/api/ai/recommendations"
CONFIG = model.ModelConfig("https://example.org/v1", "mock-key", "mock")


def test_local_preferences_and_limits():
    query = rec.Query(message="换成爵士，不要摇滚", history=[{"question": "睡前民谣", "answer": "好"}])
    intent = rec.local_intent(query)
    assert "放松" in intent.tags and "爵士" in intent.tags and "民谣" not in intent.tags
    assert "摇滚" in intent.avoid and "摇滚" not in intent.tags
    assert "振奋" in rec.local_intent(rec.Query(message="跑步")).tags
    for body in [{"count": 13}, {"count": 0}, {"mode": "enhance"}, {"exclude": ["-1"]}]:
        with pytest.raises(ValidationError):
            rec.Query(message="推荐", **body)


def test_unavailable_model(monkeypatch):
    async def fail(*args):
        raise model.TemporaryError("模型暂不可用")
    monkeypatch.setattr(model, "complete", fail)
    query = rec.Query(message="听点民谣", mode="online")
    intent, online, notice = asyncio.run(rec.interpret(query, CONFIG))
    assert not online and "民谣" in intent.tags and "暂不可用" in notice
    assert not asyncio.run(rec.interpret(query, model.ModelConfig()))[1]


def test_shortlist_limits_and_dedup(monkeypatch):
    tracks = [dict(external_id=str(i), title=f"曲目 {i}", artist="甲", cached=i < 60) for i in range(1, 90)]
    tracks.insert(1, dict(tracks[0], title="曲目 1 (Live)", external_id="100"))
    monkeypatch.setattr(rec, "shortlist", lambda *_: tracks)
    q = rec.Query(message="推荐")
    pool = rec.plan("dummy", q, rec.local_intent(q))
    assert len(pool["ids"]) == rec.POOL and len(pool["wiki"]) == rec.LOOKUPS
    assert set(pool["wiki"]) <= set(pool["ids"]) and "100" not in pool["ids"]


@pytest.fixture
def client(monkeypatch):
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires disposable database through migration 013")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(model, "settings", lambda: CONFIG)
    with TestClient(main.app, client=("127.0.0.1", 8001)) as c:
        assert c.get(URL).status_code == 401
        c.headers.update({"X-Music-Desktop": "1", "Authorization": "Bearer " + uuid4().hex + uuid4().hex})
        auth = c.post("/api/auth/netease", json={"id": "42", "name": "test"}).json()
        c.headers["Authorization"] = "Bearer " + auth["token"]
        try:
            del c.headers["X-Music-Desktop"]
            assert c.get(URL).status_code == 403
            c.headers["X-Music-Desktop"] = "1"
            assert "mock-key" not in c.get(URL).text
            yield c
        finally:
            accounts.rows("DELETE FROM accounts.users WHERE id=%s", auth["owner"])


def populate(client):
    songs = [dict(external_id=str(i), title=name, artist="甲" if i < 3 else "乙", album="合辑")
             for i, name in enumerate(["晚风", "晚风 (Live)", "长街", "旧梦"], 1)]
    return client.post("/api/library/platform-tracks", json={"provider": "netease", "songs": songs}).json()


def test_model_uses_wiki_and_only_returns_real_tracks(client, monkeypatch):
    original = populate(client)
    calls = []

    async def complete(config, system, data, limit):
        calls.append(data)
        assert "liked" not in data and "recent" not in data and "exclude" not in data
        if "candidates" not in data:
            return {"tags": ["放松", "民谣"], "avoid": ["摇滚"], "artists": [], "hints": ["晚风"]}
        assert len(data["candidates"]) == 2
        card = data["candidates"][0]
        assert "id" not in card and "netease_id" not in card
        assert card["title"] == "晚风" and card["tags"]["genre"] == ["民谣"]
        assert card["sources"]["genre"] == "网易云百科"
        return {"answer": "适合在睡前放松。", "picks": [
            {"index": 99, "reason": "虚构"}, {"index": True, "reason": "类型错误"},
            {"index": 0, "reason": "轻柔的民谣"}, {"index": 0, "reason": "重复"}]}

    monkeypatch.setattr(model, "complete", complete)
    q = dict(message="再柔和些", history=[dict(question="睡前听歌", answer="好")],
             mode="online", liked=["1"], recent=["4"])
    plan = client.post(URL + "/plan", json=q).json()
    assert plan["online"] and set(plan["wiki"]) == {"1", "3", "4"}
    wiki = [{"id": "1", "genres": ["Folk"], "mood": ["放松"]}, {"id": "3", "genres": ["摇滚"]}]
    assert client.put(URL + "/wiki", json=wiki).json() == {"count": 2}
    query = dict(q, ids=plan["ids"] + ["999"], intent=plan["intent"])
    result = client.post(URL, json=query).json()
    assert result["online"] and len(result["picks"]) == 1 and len(calls) == 2
    assert result["picks"][0]["track"] == original[0]
    assert calls[1]["history"] == q["history"]
    assert client.put("/api/playback/queue", json={"track_ids": [original[0]["id"]]}).is_success
    more = client.post(URL + "/plan", json=dict(q, exclude=["1"])).json()
    assert "1" not in more["ids"] and "2" not in more["ids"] and "3" not in more["wiki"]


def test_local_language_and_instrumental_require_evidence(client):
    populate(client)
    wiki = [{"id": "1", "genres": ["民谣"], "language": "粤语"},
            {"id": "3", "genres": ["民谣"], "language": "英语"},
            {"id": "4", "genres": ["民谣"], "language": "纯音乐"}]
    assert client.put(URL + "/wiki", json=wiki).is_success
    for text, expected in [("粤语民谣", ["1"]), ("纯音乐民谣", ["4"]), ("日语民谣", [])]:
        query = {"message": text}
        plan = client.post(URL + "/plan", json=query).json()
        result = client.post(URL, json=dict(query, ids=plan["ids"], intent=plan["intent"])).json()
        assert [p["track"]["netease_id"] for p in result["picks"]] == expected


def test_local_only_and_empty_library(client, monkeypatch):
    populate(client)
    monkeypatch.setattr(model, "complete", lambda *_: pytest.fail("unexpected model traffic"))
    q = dict(message="爵士", mode="local")
    wiki = [{"id": "3", "genres": ["Jazz"]}]
    assert client.put(URL + "/wiki", json=wiki).is_success
    plan = client.post(URL + "/plan", json=q).json()
    result = client.post(URL, json=dict(q, ids=plan["ids"], intent=plan["intent"])).json()
    assert not result["online"] and [p["track"]["netease_id"] for p in result["picks"]] == ["3"]
    client.headers["Authorization"] = "Bearer " + uuid4().hex + uuid4().hex
    auth = client.post("/api/auth/netease", json={"id": "43", "name": "other"}).json()
    client.headers["Authorization"] = "Bearer " + auth["token"]
    try:
        assert client.put(URL + "/wiki", json=wiki).status_code == 409
        assert not client.post(URL + "/plan", json=q).json()["ids"]
        assert not client.post(URL, json=dict(q, ids=plan["ids"], intent=plan["intent"])).json()["picks"]
    finally:
        accounts.rows("DELETE FROM accounts.users WHERE id=%s", auth["owner"])


def test_malformed_ranking_falls_back_without_writing_profiles(client, monkeypatch):
    populate(client)

    async def malformed(*_):
        return {"answer": "invalid", "picks": [{"index": -1, "reason": "unknown"}]}
    monkeypatch.setattr(model, "complete", malformed)
    result = client.post(URL, json=dict(message="推荐", mode="online", ids=["1", "3", "4"], count=1,
                         intent=dict(tags=[], artists=[], hints=[], avoid=[]), liked=["3"])).json()
    assert not result["online"] and result["notice"]
    assert [p["track"]["netease_id"] for p in result["picks"]] == ["3"]
