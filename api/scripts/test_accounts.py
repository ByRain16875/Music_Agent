"""Use a disposable PostgreSQL 18 database with migrations 001 and 002."""
import asyncio
import os
from uuid import uuid4
from unittest.mock import Mock

import httpx
import pytest

from app import accounts, main


def test_login_gate(monkeypatch):
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://localhost") as client:
            for path in ("home", "library/likes", "profile", "playlists", "account/export"):
                assert (await client.get("/api/" + path)).status_code == 401
            invalid = await client.post("/api/auth/register", json={"username": "xx", "password": "xyz"})
            assert invalid.status_code == 422 and "xyz" not in invalid.text
            endpoint = "/api/auth/netease?start=true"
            assert (await client.post(endpoint)).status_code == 401
            monkeypatch.setitem(main.app.dependency_overrides, accounts.current_user, lambda: uuid4())
            assert (await client.post(endpoint)).status_code == 403
            client.headers["X-Music-Desktop"] = "1"
            run = Mock(return_value={"success": True, "token": "private"})
            monkeypatch.setattr(accounts.ncm, "client", lambda: run)
            assert (await client.post(endpoint)).json() == {"authorized": True}
            assert run.call_count == 1
            run.side_effect = [accounts.ncm.LoginRequired(), {"qrCodeUrl": "https://163cn.tv/test"}]
            assert (await client.post(endpoint)).json() == {"authorized": False, "qr": "https://163cn.tv/test"}
            run.side_effect = PermissionError()
            assert (await client.post(endpoint)).status_code == 503
    asyncio.run(check())


def test_library(monkeypatch):
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires CATALOG_TEST_DATABASE_URL and both migrations")
    monkeypatch.setenv("DATABASE_URL", url)
    names = [uuid4().hex for _ in range(2)]
    song = str(uuid4())

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://localhost/api/") as c:
            async def sign(index, route="register"):
                payload = {"username": names[index], "password": "test-password"}
                res = await c.post("auth/" + route, json=payload)
                assert res.is_success, res.text
                c.headers["Authorization"] = "Bearer " + res.json()["token"]

            await sign(0)
            assert (await c.post("auth/login", json={"username": names[0], "password": "incorrect"})).status_code == 401
            assert (await c.post("library/likes/" + song)).json()["liked"]
            assert (await c.put("playback/queue", json={"track_ids": [song]})).is_success
            assert (await c.post("playback/events", json={"track_id": song})).is_success
            assert (await c.patch("settings", json={"theme": "light"})).is_success
            playlist = "playlists/" + (await c.post("playlists", json={"name": "夜晚"})).json()["id"]
            entry = playlist + "/tracks/" + song
            for _ in range(2):
                assert (await c.post(entry)).json()["track_ids"] == [song]
            assert (await c.post("auth/logout")).status_code == 204
            assert (await c.get("profile")).status_code == 401
            await sign(1)
            for path in ("library/likes", "library/recent", "playlists", "playback/queue"):
                assert (await c.get(path)).json() == []
            assert (await c.get("settings")).json()["theme"] == "dark"
            assert (await c.get(playlist)).status_code == 404
            assert (await c.delete(entry)).status_code == 404
            assert (await c.delete(playlist)).status_code == 404
            assert (await c.delete("account/data")).is_success
            await sign(0, "login")
            for path in ("library/likes", "library/recent", "playback/queue"):
                track = (await c.get(path)).json()[0]
                assert track["id"] == song and track["liked"]
            assert (await c.get("settings")).json()["theme"] == "light"
            assert (await c.get(playlist)).json()["tracks"][0]["id"] == song
            assert (await c.get("profile/stats")).json()["plays"] == 1
            assert (await c.delete(entry)).json()["tracks"] == []
            assert not (await c.delete("library/likes/" + song)).json()["liked"]
            assert (await c.delete("account/data")).is_success
            assert (await c.get("account/export")).json()["events"] == []

    accounts.rows("INSERT INTO catalog.source_tracks(id,provider,original_id,encrypted_id,visible,"
                  "title,artist_credits,fetched_at) VALUES(%s,'netease',%s,repeat('a',32),true,'Test','[]',now())",
                  song, str(uuid4().int)[:14])
    try:
        asyncio.run(check())
    finally:
        accounts.rows("DELETE FROM accounts.users WHERE username=ANY(%s)", names)
        accounts.rows("DELETE FROM catalog.source_tracks WHERE id=%s", song)
