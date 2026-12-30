"""Use a disposable PostgreSQL 18 database with all migrations."""
import asyncio
import os
from uuid import uuid4

import httpx
import pytest

from app import accounts, main


@pytest.mark.parametrize("exception,code", [
    (accounts.psycopg.OperationalError, "connection"),
    (accounts.psycopg.errors.UndefinedTable, "schema"),
    (accounts.psycopg.errors.UndefinedColumn, "schema"),
    (accounts.psycopg.errors.InsufficientPrivilege, "query"),
])
def test_binding_database_errors(monkeypatch, exception, code):
    from fastapi.testclient import TestClient

    def fail(*args, **kwargs):
        raise exception("private database details")

    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/test")
    monkeypatch.setattr(accounts.psycopg, "connect", fail)
    with TestClient(main.app, client=("127.0.0.1", 8010)) as client:
        result = client.post("/api/auth/netease", json={"id": "42", "name": "test"},
                             headers={"Authorization": "Bearer " + uuid4().hex + uuid4().hex,
                                      "X-Music-Desktop": "1"})
        assert result.status_code == 503
        assert result.headers["X-Music-Database-Error"] == code
        assert "private database details" not in result.text


def test_login_gate(monkeypatch):
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://localhost") as client:
            for path in ("library/netease", "profile", "playback/queue", "account/export"):
                assert (await client.get("/api/" + path)).status_code == 401
            assert (await client.post("/api/library/platform-tracks")).status_code == 401
            assert (await client.post("/api/ai/playlists/101/chat?version=1", json={"message": "分析"})).status_code == 401
            invalid = await client.post("/api/auth/register", json={"username": "xx", "password": "xyz"})
            assert invalid.status_code == 404 and "xyz" not in invalid.text
            endpoint = "/api/lyrics/parse"
            assert (await client.post(endpoint, json={})).status_code == 401
            monkeypatch.setitem(main.app.dependency_overrides, accounts.current_user, lambda: {"user_id": uuid4(), "netease_id": "42"})
            assert (await client.post(endpoint, json={})).status_code == 403
            client.headers["X-Music-Desktop"] = "1"
            payload = {"lrc": "[00:00]A", "romalrc": "[00:00]B", "tlyric": "[00:00]C"}
            assert (await client.post(endpoint, json=payload)).json()["lines"] == [
                {"text": "A", "translation": "C", "romanization": "B", "ms": 0}]
            paths = main.app.openapi()["paths"]
            for path in ("auth/register", "auth/login", "auth/workspace", "playlists", "library/likes",
                         "home", "recommendations", "library/recent", "playback/events"):
                assert "/api/" + path not in paths
    asyncio.run(check())


def test_library(monkeypatch):
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires CATALOG_TEST_DATABASE_URL and migrations through 014")
    monkeypatch.setenv("DATABASE_URL", url)
    keys = [uuid4().hex + uuid4().hex for _ in range(2)]
    users = set()
    song = str(uuid4())
    source_id = str(uuid4().int)[:14]

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://localhost/api/") as c:
            async def sign(index, name="test"):
                res = await c.post("auth/netease", json={"id": str(42 + index), "name": name, "bio": "Hello",
                                   "avatar": "https://p1.music.126.net/photo.jpg"},
                                   headers={"Authorization": "Bearer " + keys[index], "X-Music-Desktop": "1"})
                assert res.is_success, res.text
                assert res.headers["cache-control"] == "no-store"
                users.add(res.json()["owner"])
                c.headers["Authorization"] = "Bearer " + res.json()["token"]
                profile = (await c.get("profile")).json()
                assert profile == {"id": res.json()["owner"], "display_name": name, "bio": "Hello",
                                   "avatar_url": "https://p1.music.126.net/photo.jpg", "netease_id": str(42 + index)}
                return profile["id"]

            first_user = await sign(0)
            assert (await c.get("profile/music")).status_code == 403
            endpoint = 'library/platform-tracks'
            item = dict(external_id=source_id, title='Test', artist='Artist', album='Album', duration_ms=61000)
            payload = dict(provider='qq', songs=[item, item])
            assert (await c.post('playback/netease/auth')).status_code == 404
            assert (await c.post(endpoint, json=payload)).status_code == 403
            c.headers['X-Music-Desktop'] = '1'
            first, duplicate = (await c.post(endpoint, json=payload)).json()
            assert first == duplicate and not first['playable'] and first['duration'] == '1:01'
            private_id = first['id']
            assert 'liked' not in first
            assert (await c.put('playback/queue', json={'track_ids': [private_id]})).status_code == 409
            netease = (await c.post(endpoint, json={**payload, 'provider': 'netease'})).json()[0]
            assert netease['id'] == song and netease['playable']
            assert netease["netease_id"] == source_id
            invalid = {**item, "external_id": "not-a-number"}
            assert (await c.post(endpoint, json={"provider": "netease", "songs": [invalid]})).status_code == 422
            cloud = dict(account="42", id="101", name="test", version="1", owned=True, editable=True,
                         track_ids=[song])
            directory = {"account": "42", "lists": [{**cloud, "count": 1}]}
            async def sync_index(data):
                res = await c.put("library/netease/index", json=data)
                assert res.is_success, res.text
                return res.json()

            detail = "library/netease/101?account=42"
            assert "track_ids" not in (await sync_index(directory))[0]
            assert (await c.get(detail)).json() is None
            chat = "ai/playlists/101/chat?version=1"
            question = {"message": "分析歌单"}
            assert (await c.post(chat, json=question)).status_code == 409
            assert (await c.put("library/netease", json=cloud)).is_success
            analysis = (await c.post(chat, json=question)).json()
            assert analysis["report"]["total"] == 1 and analysis["songs"][0]["title"] == "Test"
            assert (await c.get("profile/music")).json()["unique"] == 1
            assert not analysis["online"]
            assert (await c.post(chat, json={**question, "track_ids": [private_id]})).status_code == 422
            assert "track_ids" not in (await c.get("library/netease?account=42")).json()[0]
            assert (await c.get(detail)).json()["track_ids"] == [song]
            assert (await c.get("library/netease?account=41")).status_code == 403
            assert (await c.put("library/netease/index", json={**directory, "account": "41"})).status_code == 403
            assert (await c.put("library/netease", json={**cloud, "account": "41"})).status_code == 403
            special = await sync_index({"account": "42", "lists": [{**cloud, "liked_list": True}]})
            assert special[0]["liked_list"] and not special[0]["editable"]
            assert await sync_index({"account": "42", "lists": []}) == []
            assert (await c.post(chat, json=question)).status_code == 404
            assert (await c.get(detail)).json() is None
            await sync_index(directory)
            assert (await c.get(detail)).json()["track_ids"] == [song]
            assert (await c.put("library/netease", json={**cloud, "track_ids": []})).status_code == 409
            await sync_index({**directory, "lists": [{**cloud, "version": "2"}]})
            assert (await c.put("library/netease", json=cloud)).status_code == 409
            assert (await c.get(detail)).json()["version"] == "1"
            assert (await c.post(chat, json=question)).status_code == 409
            assert (await c.put("library/netease", json={**cloud, "track_ids": [private_id]})).status_code == 409
            kugou = (await c.post(endpoint, json={**payload, 'provider': 'kugou'})).json()[0]
            assert kugou['id'] not in (song, private_id)
            assert (await c.put("playback/queue", json={"track_ids": [song]})).is_success
            assert (await c.patch("settings", json={"theme": "light"})).is_success
            assert (await c.post("auth/logout")).status_code == 204
            assert (await c.get("profile")).status_code == 401
            assert await sign(1) != first_user
            assert (await c.get("profile/music")).json()["unique"] == 0
            assert (await c.post(chat, json=question)).status_code == 404
            assert (await c.get("library/netease?account=43")).json() == []
            assert (await c.get(detail)).status_code == 403
            command = {"action": "play", "track_id": private_id, "playback_id": str(uuid4())}
            assert (await c.post("playback/netease/control", json=command)).status_code == 404
            assert (await c.post("library/resolve", json={"track_ids": [private_id]})).json() == []
            assert (await c.get('tracks/' + private_id)).status_code == 404
            assert (await c.post('library/likes/' + private_id)).status_code == 404
            assert (await c.post(endpoint, json=payload)).json()[0]['id'] != private_id
            assert (await c.get("playback/queue")).json() == []
            assert (await c.get("settings")).json()["theme"] == "dark"
            assert (await c.delete("account/data")).is_success
            assert (await c.get('account/export')).json()['platform_tracks'] == []
            assert await sign(0, "new name") == first_user
            assert (await c.get("playback/queue")).json()[0]["id"] == song
            assert (await c.get("settings")).json()["theme"] == "light"
            assert (await c.delete("account/data")).is_success
            assert (await c.get("account/export")).json()["netease_lists"] == []

    accounts.rows("INSERT INTO catalog.source_tracks(id,provider,original_id,encrypted_id,visible,"
                  "title,artist_credits,fetched_at) VALUES(%s,'netease',%s,repeat('a',32),true,'Test','[]',now())",
                  song, source_id)
    try:
        asyncio.run(check())
    finally:
        accounts.rows("DELETE FROM accounts.users WHERE id=ANY(%s::uuid[])", list(users))
        accounts.rows("DELETE FROM catalog.source_tracks WHERE id=%s", song)


def test_device_binding(monkeypatch):
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires isolated database through migration 013")
    monkeypatch.setenv("DATABASE_URL", url)
    users = set()

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://localhost/api/") as client:
            key = uuid4().hex + uuid4().hex

            async def bind(device=key, uid="42"):
                return await client.post("auth/netease", json={"id": uid, "name": "test"},
                                         headers={"Authorization": "Bearer " + device})

            assert (await bind()).status_code == 403
            client.headers["X-Music-Desktop"] = "1"
            assert (await bind("bad")).status_code == 400
            assert (await bind(uid="00")).status_code == 422
            first, second, third = await asyncio.gather(bind(), bind(), bind(uuid4().hex + uuid4().hex))
            for result in (first, second, third):
                assert result.is_success, result.text
                users.add(result.json()["owner"])
            assert first.json()["owner"] == second.json()["owner"] != third.json()["owner"]
            assert first.json()["token"] != second.json()["token"]
            assert (await bind(uid="43")).status_code == 403
            for uid, status in [("43", 403), ("42", 204)]:
                updated = await client.put("auth/netease/profile", json={"id": uid, "name": "updated"},
                                           headers={"Authorization": "Bearer " + key})
                assert updated.status_code == status
            profile = await client.get("profile", headers={"Authorization": "Bearer " + second.json()["token"]})
            assert profile.json()["display_name"] == "updated"
            assert (await client.get("profile", headers={"Authorization": "Bearer " + key})).status_code == 401

    try:
        asyncio.run(check())
    finally:
        accounts.rows("DELETE FROM accounts.users WHERE id=ANY(%s::uuid[])", list(users))
