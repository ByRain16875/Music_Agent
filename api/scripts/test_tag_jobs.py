"""Real PostgreSQL and ASGI. Replace only the broker clock and model transport."""
import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app import accounts, main, playlist_model as model, tag_jobs
from scripts.playlist_coverage import measure


@pytest.fixture
def library(monkeypatch):
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires an isolated PostgreSQL database through migration 014")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(tag_jobs, "queue_status", lambda: {"redis": True, "celery": True})
    monkeypatch.setattr(model, "settings", lambda: model.ModelConfig("https://example.org/v1", "test", "mock"))
    queue = []
    monkeypatch.setattr(tag_jobs.process, "apply_async", lambda args, countdown, retry: queue.append((args[0], countdown)))
    with TestClient(main.app, client=("127.0.0.1", 8001), base_url="http://localhost/api/") as client:
        client.headers.update({"X-Music-Desktop": "1", "Authorization": "Bearer " + uuid4().hex + uuid4().hex})
        auth = client.post("auth/netease", json={"id": "42", "name": "test"}).json()
        client.headers["Authorization"] = "Bearer " + auth["token"]
        try:
            yield client, queue
        finally:
            accounts.rows("DELETE FROM accounts.users WHERE id=%s", auth["owner"])


def populate(c, size, account="42"):
    items = [dict(external_id=str(8000000000000000 + i), title=f"Song {i}", artist="Artist", album="Album")
             for i in range(size)]
    items[0].update(metadata={"mark": 131072, "originCoverType": 2, "alia": ["Live"],
                              "artist_ids": ["45"], "album_id": "99", "pop": 98, "publishTime": 123})
    items[1].update(title="Song 0", metadata={"originCoverType": 1})
    cards = c.post("library/platform-tracks", json={"songs": items, "provider": "netease"}).json()
    ids = [card["id"] for card in cards]
    lists = [{"id": key, "owned": True, "name": key, "version": "1"} for key in ("1", "2")]
    assert c.put("library/netease/index", json={"account": account, "lists": lists}).is_success
    for item in lists:
        assert c.put("library/netease", json={**item, "account": account, "track_ids": [*ids, ids[0]],
                                              "tags": ["怀旧"]}).is_success
    return items


def analyze(c, key=1):
    res = c.post(f"ai/playlists/{key}/chat?version=1", json={"message": "分析歌单"})
    assert res.is_success, res.text
    return res.json()


def action(c, name, budget=3, key=1):
    res = c.post(f"ai/playlists/{key}/job?version=1", json={"action": name, "budget": budget})
    assert res.is_success, res.text
    return res.json()


def deliver(queue):
    job, delay = queue.pop(0)
    tag_jobs.process.run(job)
    return delay


def response(data):
    return {"songs": [dict(index=s["index"], language=["英语"], genre=["Jazz"], mood=["治愈"],
                            edition=["remix"]) for s in data["songs"]], "_tokens": 120}


def test_music_portrait_progress_and_live_tags(library, monkeypatch):
    c, queue = library
    endpoint = "profile/music"
    assert c.get(endpoint).json()["pending"] == []
    items = populate(c, 4)
    entry = {"id": items[1]["external_id"], "language": "粤语", "genres": ["摇滚"], "mood": ["欢快"]}
    assert c.put("ai/playlists/1/wiki?version=1", json=[entry]).is_success
    before = c.get(endpoint).json()
    assert not before["analyzed"] and not before["unique"] and len(before["pending"]) == 2
    analyze(c)
    part = c.get(endpoint).json()
    assert part["unique"] == 4 and len(part["analyzed"]) == 1
    assert part["analyzed"][0]["highlights"] == ["摇滚", "欢快", "粤语", "纯音乐"]
    assert part["pending"][0]["id"] == "2" and not queue
    assert part["stats"]["genre"]["top"] == [{"label": "摇滚", "count": 1, "lists": 1}]
    analyze(c, 2)
    full = c.get(endpoint).json()
    assert not full["pending"] and full["unique"] == 4 and len(full["analyzed"]) == 2
    assert full["stats"]["genre"]["top"] == [{"label": "摇滚", "count": 1, "lists": 2}]
    assert sum(a["count"] for a in full["artists"]) == 4

    async def fake(config, system, data, limit):
        return response(data)

    monkeypatch.setattr(model, "complete", fake)
    action(c, "start")
    deliver(queue)
    updated = c.get(endpoint).json()
    assert updated["stats"]["genre"]["known"] == 4 and "爵士" in updated["summary"]
    assert "2 张歌单" in updated["summary"] and "3 首带有「放松」标签的爵士作品" in updated["summary"]
    assert updated["stats"]["language"]["known"] == 3 and updated["stats"]["instrumental"]["known"] == 1


def test_music_portrait_invalidates_changed_lists(library):
    c, _ = library
    populate(c, 3)
    analyze(c)
    analyze(c, 2)
    snapshot = c.get("library/netease/1?account=42").json()
    assert c.put("library/netease", json={**snapshot, "account": "42", "id": "1",
                                          "track_ids": snapshot["track_ids"][1:]}).is_success
    assert [p["id"] for p in c.get("profile/music").json()["pending"]] == ["1"]
    analyze(c)
    lists = [dict(id="1", name="new", version="2", owned=True),
             dict(id="3", name="empty", version="1", owned=False, count=0)]
    assert c.put("library/netease/index", json={"account": "42", "lists": lists}).is_success
    state = c.get("profile/music").json()
    assert state["empty"] == 1 and not state["analyzed"] and not state["unique"]
    assert [p["id"] for p in state["pending"]] == ["1"]


def test_wiki_refresh_and_consent(library):
    c, queue = library
    ids = [item["external_id"] for item in populate(c, 25)]
    url = "ai/playlists/1/wiki?version=1"
    assert c.get(url).json() == {"ids": ids, "running": False}
    assert c.get(url.replace("version=1", "version=2")).status_code == 409
    entry = {"id": ids[1], "language": "粤语", "genres": ["摇滚"], "mood": ["欢快"]}
    assert c.put(url, json=[entry, entry]).status_code == 409
    assert c.put(url, json=[dict(entry, id="111")]).status_code == 409
    assert c.put(url, json=[dict(entry, id=i) for i in ids]).status_code == 422
    assert c.put(url, json=[entry]).json() == {"count": 1}
    assert c.get(url).json()["ids"] == [ids[0], *ids[2:], ids[1]]
    assert c.put(url, json=[{"id": ids[1], "genres": []}]).is_success
    song = analyze(c)["songs"][1]
    assert song["language"] == ["粤语"] and song["genre"] == ["摇滚"]
    assert song["mood"] == ["欢快"] and song["state"] == "completed"
    assert c.post("ai/playlists/1/chat?version=1", json={"message": "分析", "mode": "enhance"}).is_success
    assert not queue
    assert action(c, "start")["total"] == 24
    assert c.get(url).json() == {"ids": [], "running": True}
    action(c, "pause")
    deliver(queue)
    assert c.put(url, json=[dict(entry, id=ids[2], language="英语")]).is_success
    changed = analyze(c)
    assert not changed["job"]["can_resume"] and "资料已更新" in changed["job"]["notice"]
    assert c.post("ai/playlists/1/job?version=1", json={"action": "resume"}).status_code == 409
    assert not queue
    assert action(c, "start")["state"] == "running"


@pytest.mark.parametrize("redis_ready,missing", [(False, "Redis"), (True, "Celery")])
def test_queue_unavailable(library, monkeypatch, redis_ready, missing):
    c, queue = library
    populate(c, 2)
    status = {"redis": redis_ready, "celery": False}
    with monkeypatch.context() as patch:
        patch.setattr(tag_jobs, "queue_status", lambda: status)
        assert c.get("ai/queue").json() == status
        assert analyze(c)["model"]["remaining"] == 2
        job = action(c, "start")
        assert job["state"] == "error" and missing in job["notice"] and not queue
    assert action(c, "resume")["state"] == "running" and len(queue) == 1


def test_progress_budget_pause_and_shared_work(library, monkeypatch):
    c, queue = library
    items = populate(c, 65)
    calls = []

    async def fake(config, system, data, limit):
        assert all(set(row) == {"index", "title", "artist", "album", "verified", "missing"} for row in data["songs"])
        calls.append(len(data["songs"]))
        return response(data)

    monkeypatch.setattr(model, "complete", fake)
    before = analyze(c)
    assert not queue and not calls and before["report"]["themes"] == ["怀旧"]
    assert before["report"]["stats"]["mood"]["known"] == 0
    assert before["songs"][0] == before["songs"][-1]
    assert before["songs"][0]["edition"] == ["翻唱", "现场"]
    assert before["songs"][1]["edition"] == ["原曲"]
    entry = {"id": items[1]["external_id"], "genres": ["摇滚"], "language": "粤语"}
    assert c.put("ai/playlists/1/wiki?version=1", json=[entry]).is_success
    before = analyze(c)
    assert entry["id"] not in before["wiki"] and before["songs"][1]["language"] == ["粤语"]
    assert action(c, "start", 2)["total"] == 65
    action(c, "start", 10)
    assert len(queue) == 1
    deliver(queue)
    assert action(c, "pause")["state"] == "paused"
    deliver(queue)
    assert not queue and calls == [20]
    action(c, "resume")
    deliver(queue)
    deliver(queue)
    assert not queue and analyze(c)["job"]["state"] == "budget" and calls == [20, 20]
    action(c, "resume", 2)
    action(c, "start", key=2)
    for _ in range(8):
        if not queue:
            break
        deliver(queue)
    assert not queue and calls == [20, 20, 20, 5]
    after = analyze(c, 2)
    assert after["model"]["counts"]["completed"] == 65
    assert after["report"]["total"] == 66 and after["songs"][1]["genre"] == ["摇滚"]
    assert after["songs"][0]["language"] == [] and after["songs"][0]["instrumental"] == ["纯音乐"]
    assert after["songs"][0]["sources"]["genre"] == "模型推测"
    assert after["songs"][0]["details"]["genre"]["version"] == "mock"
    assert after["job"]["tokens"] + analyze(c)["job"]["tokens"] == 480
    report = measure(c.get("profile").json()["id"])
    assert report["unique"] == 65 and report["positions"] == 132
    assert report["platform"]["legacy_language"]["count"] == 2
    assert report["with_saved_model"]["empty"]["count"] == 0
    assert report["model_per_100"]["calls"] == 6.15
    assert c.delete("account/data").is_success
    assert c.get("account/export").json()["song_profiles"] == []


def test_bad_row_retry_and_unknown(library, monkeypatch):
    c, queue = library
    populate(c, 3)
    seen = []

    async def fake(config, system, data, limit):
        seen.append(len(data["songs"]))
        if len(seen) == 1:
            return {"songs": [response(data)["songs"][0], {"index": 1, "genre": 2},
                              dict(index=2, language=[], mood=[], genre=[])]}
        if len(seen) <= 3:
            raise model.TemporaryError("限流")
        return response(data)

    monkeypatch.setattr(model, "complete", fake)
    analyze(c)
    action(c, "start")
    assert [deliver(queue) for _ in range(4)] == [0, 2, 4, 0]
    assert seen == [3, 1, 1]
    result = analyze(c)
    assert [row["state"] for row in result["songs"]] == ["completed", "failed", "unknown", "completed"]
    action(c, "retry_failed")
    deliver(queue)
    deliver(queue)
    result = analyze(c)
    assert result["model"]["counts"]["unknown"] == 1 and result["model"]["counts"]["completed"] == 2
    assert seen == [3, 1, 1, 1] and not queue


def test_persisted_labels_are_private_and_yield_to_wiki(library, monkeypatch):
    c, queue = library
    items = populate(c, 2)
    owner = c.get("profile").json()["id"]

    async def fake(config, system, data, limit):
        return response(data)

    monkeypatch.setattr(model, "complete", fake)
    analyze(c)
    action(c, "start")
    deliver(queue)
    deliver(queue)
    accounts.rows("""UPDATE accounts.song_profiles SET updated_at=now()-interval '1 day',
                    model_tags=jsonb_set(model_tags,'{mood,updated_at}',to_jsonb(now()-interval '1 day'))
                    WHERE user_id=%s""", owner)
    saved = analyze(c, 2)["songs"][1]
    assert saved["language"] == ["英语"] and saved["genre"] == ["爵士"]
    entry = {"id": items[1]["external_id"], "genres": ["摇滚"], "language": "粤语"}
    assert c.put("ai/playlists/1/wiki?version=1", json=[entry]).is_success
    fresh = analyze(c, 2)["songs"][1]
    assert fresh["language"] == ["粤语"] and fresh["genre"] == ["摇滚"]
    assert fresh["details"]["mood"] == saved["details"]["mood"]
    assert fresh["state"] == "completed" and not queue
    c.headers["Authorization"] = "Bearer " + uuid4().hex + uuid4().hex
    second = c.post("auth/netease", json={"id": "43", "name": "other"}).json()
    try:
        c.headers["Authorization"] = "Bearer " + second["token"]
        assert c.get("account/export").json()["song_profiles"] == []
        assert c.get("ai/playlists/1/job?version=1").json() is None
        assert c.post("ai/playlists/1/chat?version=1", json={"message": "分析歌单"}).status_code == 404
        populate(c, 2, account="43")
        isolated = analyze(c)["songs"][1]
        assert isolated["state"] == "pending" and not isolated["mood"] and not isolated["language"]
    finally:
        accounts.rows("DELETE FROM accounts.users WHERE id=%s", second["owner"])


def test_broker_outage_resume_and_stale_snapshot(library, monkeypatch):
    c, queue = library
    populate(c, 2)
    analyze(c)

    def offline(**kwargs):
        raise ConnectionError()

    with monkeypatch.context() as patch:
        patch.setattr(tag_jobs.process, "apply_async", offline)
        job = action(c, "start")
        assert job["state"] == "error" and job["can_resume"] and job["calls"] == 0
    assert action(c, "resume")["state"] == "running"
    snapshot = c.get("library/netease/1?account=42").json()
    assert c.put("library/netease", json={**snapshot, "account": "42", "id": "1"}).is_success
    deliver(queue)
    assert not queue and analyze(c)["job"] is None
    job = action(c, "start")
    assert job["calls"] == 0
    monkeypatch.setattr(model, "settings", lambda: model.ModelConfig("https://example.org/other", "test", "mock"))
    deliver(queue)
    job = analyze(c)["job"]
    assert job["state"] == "error" and not job["can_resume"] and job["calls"] == 0
    assert action(c, "start")["state"] == "running"


@pytest.mark.parametrize("status", [429, 503, None])
def test_transport_retries(monkeypatch, status):
    async def fail(*args, **kwargs):
        if status is None:
            raise httpx.ReadTimeout("private")
        return httpx.Response(status, request=httpx.Request("POST", "https://example.org"))
    monkeypatch.setattr(httpx.AsyncClient, "post", fail)
    import asyncio
    with pytest.raises(model.TemporaryError):
        asyncio.run(model.complete(model.ModelConfig("https://example.org", "mock", "test"), "", {}, 1))
