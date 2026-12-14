"""Run with python -m pytest scripts from api/. No account or network required."""
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

import collect_catalog as collector
from import_catalog import snapshot

from app import main, player, accounts


def test_batch_resume(tmp_path, monkeypatch):
    csv = tmp_path / "artists.csv"
    csv.write_text("artist,title\nA,\nA,\n", encoding="utf-8")
    args = SimpleNamespace(per_artist=10, artist=[], csv=csv, out=tmp_path, pages=2, limit=1, interval=3, netease=1,
                           originals=2, variants=1, from_mb=None, netease_batch=20)
    search = Mock(side_effect=[
        {"count": 2, "recordings": [{"id": str(i), "title": f"song{i}"}]} for i in range(2)
    ])
    cli = Mock(side_effect=[{"songs": [{"name": f"song{i}", "originalId": i+1,
                                       "artists": [{"name": "A"}]}]} for i in range(2)])
    monkeypatch.setattr(collector.mb, "search_query", search)
    monkeypatch.setattr(collector.ncm, "client", lambda: cli)
    monkeypatch.setattr(collector.ncm, "logged_in", lambda _: True)
    for _ in range(3):
        assert collector.collect(args) == 0
    assert [c.args[2] for c in search.call_args_list] == [0, 1]
    assert cli.call_count == 2
    assert sorted(snapshot(p)[1] for p in tmp_path.glob("*.json")) == [
        "musicbrainz", "netease", "netease"]


def test_player_flow(monkeypatch):
    commands = []
    state = {"status": "stopped", "position": 0, "private": "hidden"}

    def cli(stage, action, *args, **options):
        commands.append((action, args))
        if action == "login":
            return {"success": True}
        if action == "state":
            return {"state": state}
        state["status"] = {"play": "playing", "resume": "playing", "pause": "paused"}.get(action, "stopped")

    monkeypatch.setattr(player.mpv, "control", Mock(side_effect=OSError))
    monkeypatch.setattr(player.ncm, "client", lambda **kwargs: cli)
    monkeypatch.setattr(player.catalog, "audio", lambda _: dict(original_id="123", encrypted_id="a"*32))
    monkeypatch.setattr(main, "player", player.DesktopPlayer())
    events = []
    monkeypatch.setitem(main.app.dependency_overrides, accounts.current_user, lambda: "tester")
    monkeypatch.setattr(main, "record_event", events.append)

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://localhost") as client:
            url = "/api/playback/control"
            payload = {"track_id": "id", "action": "play"}
            assert (await client.post(url, json=payload)).status_code == 403
            client.headers["X-Music-Desktop"] = "1"
            for action, status in [("play", "playing"), ("pause", "paused"), ("resume", "playing"),
                                   ("state", "playing"), ("stop", "stopped")]:
                payload["action"] = action
                result = await client.post(url, json=payload)
                assert result.json() == {"status": status, "position": 0}
            assert (await client.post(url, json=payload)).status_code == 409
    asyncio.run(check())
    assert ("play", ("--song", "--encrypted-id", "a"*32, "--original-id", "123")) in commands
    assert [event.action for event in events] == ["play", "pause", "resume"]
    assert not any(cmd == "login" for cmd, _ in commands)


def test_cards_and_confirmed_source(monkeypatch):
    import psycopg
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires a migrated test database")
    monkeypatch.setenv("DATABASE_URL", url)
    with psycopg.connect(url, row_factory=psycopg.rows.dict_row) as db, db.transaction(force_rollback=True):
        rid = db.execute("INSERT INTO catalog.recordings(mbid,title,fetched_at) "
                         "VALUES(uuidv7(),'Test',now()) RETURNING id").fetchone()["id"]
        sid = db.execute("INSERT INTO catalog.source_tracks(provider,original_id,encrypted_id,visible,"
                         "title,artist_credits,fetched_at) VALUES('netease','12345678901',repeat('a',32),"
                         "true,'Other','[]',now()) RETURNING id").fetchone()["id"]
        monkeypatch.setattr(main.catalog, "query", lambda sql, args:
                            db.execute(main.catalog.CARDS + sql, args).fetchall())
        db.execute("INSERT INTO catalog.source_matches(recording_id,source_id,method) "
                   "VALUES(%s,%s,'manual')", (rid, sid))
        assert not main.track(str(rid)).playable
        assert main.track(str(rid)).availability == "pending"
        assert not any(row["id"] == sid for row in main.catalog.cards(q="Other"))
        assert not any(row["id"] == rid for row in main.catalog.cards(q="Test", playable_only=True))
        assert main.track(str(sid)).playable
        db.execute("UPDATE catalog.source_matches SET status='confirmed', reviewed_at=now() "
                   "WHERE source_id=%s", (sid,))
        assert main.track(str(rid)).playable
        assert main.catalog.audio(str(rid))["original_id"] == "12345678901"
        assert main.catalog.cards(ids=[str(sid)]) == []
        assert main.catalog.cards(q="Test", playable_only=True)[0]["id"] == rid
        db.execute("UPDATE catalog.source_tracks SET visible=false WHERE id=%s", (sid,))
        assert main.track(str(rid)).availability == "unavailable"
        assert not main.track(str(rid)).playable


def test_backfill_without_mb_request(tmp_path, monkeypatch):
    src = tmp_path / "mb"
    src.mkdir()
    collector.export_json("musicbrainz", {}, [{}], src / "page.json", raw_response={
        "recordings": [{"id":"r","title": "Outro", "artist-credit": [{"artist": {"name": "M83","id":"a"}}]}]})
    args = SimpleNamespace(per_artist=10, artist=[], csv=None, from_mb=src, out=tmp_path / "ncm", netease=10,
                           originals=2, variants=1, netease_batch=20)
    cli = Mock(return_value={"songs": [{"name": "Outro", "artists": [{"name": "M83"}], "originalId": 42, "album": {
        "picUrl": "https://p1.music.126.net/a/1.jpg", "token": "discard"}}]})
    monkeypatch.setattr(collector.ncm, "client", lambda: cli)
    monkeypatch.setattr(collector.ncm, "logged_in", lambda _: True)
    assert collector.collect(args) == 0
    assert "Outro M83" in cli.call_args.args
    assert snapshot(next(args.out.glob("*.json")))[2][0]["album"] == {
        "cover_url": "https://p1.music.126.net/a/1.jpg"}


def test_pause_seek_resume_without_replaying(monkeypatch):
    desktop = player.DesktopPlayer()
    desktop.active = "track"
    cli = Mock(side_effect=AssertionError("must not replay through CLI"))
    monkeypatch.setattr(player.ncm, "client", cli)
    ipc = Mock(side_effect=[dict(status="paused", position=7),
                            dict(status="paused", position=45),
                            dict(status="playing", position=45)])
    monkeypatch.setattr(player.mpv, "control", ipc)
    for action, seconds in [("pause", None), ("seek", 45), ("resume", None)]:
        desktop.execute(player.Command(action=action, track_id="track", position=seconds))
        ipc.assert_called_with(action, seconds)
    cli.assert_not_called()

def test_batches_deduplicate_flush_after_error_and_resume(tmp_path, monkeypatch):
    import json
    args = SimpleNamespace(per_artist=10, out=tmp_path, netease=10, netease_batch=3, interval=0)
    searches = [collector.Search("A", name) for name in "abcdeA"]
    songs = [{"songs": [{"originalId": 1, "name": "A",
                         "artists": [{"name": x} for x in "abcde"]}]}] * 4
    cli = Mock(side_effect=[*songs, RuntimeError("offline"), *songs])
    monkeypatch.setattr(collector.ncm, "client", lambda: cli)
    monkeypatch.setattr(collector.ncm, "logged_in", lambda _: True)
    with pytest.raises(RuntimeError):
        collector.collect_sources(args, searches)
    collector.collect_sources(args, searches)
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 3
    assert cli.call_count == 6
    assert all(len(snapshot(p)[2]) == 1 for p in files)
    assert sorted(k for p in files for k in json.loads(p.read_text())["query"]["keywords"]) == ["A " + x for x in "abcde"]


def test_rank_versions_and_distinct_artists():
    def row(i, name, artist="A"):
        return {"id": str(i), "title": name, "artist-credit": [{"artist": {"id": artist}}]}
    rows = [row(1,"Rain (Live)"), row(2,"Rain - acoustic"), row(3,"Rain"),
            row(4,"Rain"), row(5,"RAIN"), row(6,"Rain","B"), row(7,"Fog"),
            row(8,"Rain （VIP remix）")]
    picked = collector.ranking.select(rows, "A", 2, 1, {"7": (100, 400), "2": (500, 600)})
    assert [r["id"] for r in picked] == ["7", "3", "6", "4", "2"]
    assert collector.ranking.family(row(9,"Don't Panic (feat. A)"))[1] is False


def test_leaders_outside_first_page(tmp_path, monkeypatch):
    def lookup(query, *args):
        key = "top" if query == "rid:top" else "other"
        return {"count": 1, "recordings": [{"id": key, "title": key}]}
    monkeypatch.setattr(collector.mb, "search_query", lookup)
    monkeypatch.setattr(collector.ranking, "popular", lambda *_: {"top": (500, 2000)})
    args = SimpleNamespace(per_artist=10, out=tmp_path, pages=1, limit=1, interval=3, originals=2, variants=1)
    assert collector.collect_artist(args, "A", "")[0]["id"] == "top"


def test_hot_play_needs_only_one_cli_command(monkeypatch):
    desktop = player.DesktopPlayer()
    cli = Mock()
    monkeypatch.setattr(player.ncm, "client", lambda **kwargs: cli)
    monkeypatch.setattr(player.catalog, "audio", lambda _: dict(original_id="123", encrypted_id="b"*32))
    monkeypatch.setattr(player.mpv, "control", lambda _: {"status": "playing", "position": 0})
    desktop.control("play", "one")
    desktop.control("play", "two")
    assert [call.args[1] for call in cli.call_args_list] == ["player", "play", "play"]


def test_disk_cover_cache(tmp_path, monkeypatch):
    from app import covers
    from unittest.mock import AsyncMock
    image = bytes.fromhex("ffd8ff") + b"example"
    download = AsyncMock(return_value=image)
    monkeypatch.setattr(covers, "ROOT", tmp_path)
    monkeypatch.setattr(covers, "download", download)
    path = covers.register("https://coverartarchive.org/release/example/front-250")
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://localhost") as client:
            first, second = await asyncio.gather(client.get(path), client.get(path))
            assert first.content == second.content == image
            assert (await client.get(path)).content == image
            assert (await client.get("/api/covers/invalid")).status_code == 404
    asyncio.run(check())
    download.assert_awaited_once()
    assert not covers.allowed(httpx.URL("https://archive.org.example.com/x"))
    assert not covers.allowed(httpx.URL("http://127.0.0.1/a"))



def test_resume_failed_page(tmp_path, monkeypatch, capsys):
    args = SimpleNamespace(per_artist=10, out=tmp_path, pages=2, limit=1, interval=5, retries=2,
                           originals=2, variants=1)
    def result(i):
        return {"count": 2, "recordings": [{"id": str(i), "title": f"Song {i}"}]}

    error = httpx.HTTPStatusError("busy", request=httpx.Request("GET", collector.mb.URL),
                                  response=httpx.Response(503))
    search = Mock(side_effect=[result(1), error, result(2)])
    monkeypatch.setattr(collector.mb, "search_query", search)
    monkeypatch.setattr(collector.ranking, "popular", lambda *_: {})
    with pytest.raises(RuntimeError, match="正式专辑 2/2.*HTTP 503"):
        collector.collect_artist(args, "Coldplay", "")
    assert len(list(tmp_path.glob("*.partial"))) == 1
    assert not list(tmp_path.glob("*.json"))
    args.interval = 10
    rows = collector.collect_artist(args, "Coldplay", "")
    assert len(rows) == 2
    assert [call.args[2] for call in search.call_args_list] == [0, 1, 1]
    assert search.call_args.args[-2:] == (10, 2)
    assert "复用已完成页" in capsys.readouterr().err
    assert not list(tmp_path.glob("*.partial"))
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_filter_search_hits_and_visible_priority(tmp_path, monkeypatch):
    args = SimpleNamespace(out=tmp_path, netease=1, netease_batch=10)
    songs = [dict(name="Fix You", artists=[{"name": "Coldplay"}], originalId=i, visible=i == 8)
             for i in range(1, 9)]
    songs[0]["artists"] = [{"name": "Other"}]
    songs[1]["name"] = "Fix You (Live)"
    cli = Mock(return_value={"songs": songs})
    monkeypatch.setattr(collector.ncm, "client", lambda: cli)
    monkeypatch.setattr(collector.ncm, "logged_in", lambda _: True)
    collector.collect_sources(args, [collector.Search("Fix You", "Coldplay")])
    rows = snapshot(next(tmp_path.glob("*.json")))[2]
    assert [r["originalId"] for r in rows] == ["8", "3", "4", "5", "6"]


def test_artist_cap_and_live_release(monkeypatch):
    args = SimpleNamespace(pages=1, limit=25, originals=1, variants=0, per_artist=10)
    rows = [{"title": str(i), "id": str(i)} for i in range(20)]
    rows[0]["releases"] = [{"release-group": {"secondary-types": ["Live"]}}]
    rows[1]["artist-credit"] = [{"artist": {"name": "Other", "id": "other"}}]
    monkeypatch.setattr(collector.ranking, "popular", lambda *_: {})
    picked, _ = collector.fetch_recordings(args, "Coldplay", "", lambda *_: {"recordings": rows})
    assert [r["id"] for r in picked] == [str(i) for i in range(2, 12)]


def test_prefer_visible_before_cap(tmp_path):
    collector.export_json("netease", {}, [
        dict(title="Fix You", artists=["Coldplay"], originalId="12", visible=True,
             duration_ms=296124, encryptedId="a"*32),
        dict(title="Other", artists=["Coldplay"], originalId="13", visible=False,
             duration_ms=296124, encryptedId="b"*32)
    ], tmp_path / "ncm.json")
    rows = [{"title": title, "length": length, "id": str(i),
             "artist-credit": [{"artist": {"name": "Coldplay", "id": "artist"}}]}
            for i, (title, length) in enumerate([("Other", 295000), ("Fix You", 300000),
                                                 ("Fix You", 295000)])]
    preferred = collector.preferred_ids(rows, collector.visible_index(tmp_path))
    assert preferred == {"2"}
    assert collector.ranking.select(rows, "Coldplay", 1, 0, preferred=preferred)[0]["id"] == "2"
