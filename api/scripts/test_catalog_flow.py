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


def album_api(monkeypatch, sizes, failure=None):
    calls = []
    groups = [{"id": str(i), "title": str(i), "primary-type": "Album",
               "first-release-date": str(2025-i)} for i in range(len(sizes))]
    groups.insert(0, {"id": "live", "title": "Live", "primary-type": "Album",
                      "first-release-date": "2026", "secondary-types": ["Live"]})

    def request(params, interval, retries, url):
        path = url.removeprefix(collector.mb.BASE)
        calls.append(path)
        req = httpx.Request("GET", url)
        if path == "artist":
            data = {"artists": [{"id": "a", "name": "A"}]}
        elif path == "release-group":
            assert params["artist"] == "a"
            data = {"release-group-count": len(groups), "release-groups": groups}
        elif path == "release":
            i = params["release-group"]
            data = {"release-count": 2, "releases": [
                dict(id="extra", title="Deluxe", status="Official"),
                dict(id=i, title=i, status="Official")]}
        else:
            if failure and calls.count(path) == 1:
                return httpx.Response(failure, request=req)
            i = int(path.split("/")[1])
            tracks = [{"id": f"t{i}-{j}", "title": f"song{j}", "position": j+1,
                       "recording": {"id": f"r{i}-{j}", "title": f"song{j}"}}
                      for j in range(sizes[i])]
            data = {"id": str(i), "title": str(i), "artist-credit": [{"artist": {"name": "A", "id": "a"}}],
                    "media": [{"position": 1, "track-count": len(tracks), "tracks": tracks}]}
        return httpx.Response(200, json=data, request=req)

    monkeypatch.setattr(collector.mb, "request", request)
    monkeypatch.setattr(collector.ranking, "popular", lambda *_: {})
    return calls


def test_batch_resume(tmp_path, monkeypatch):
    csv = tmp_path / "artists.csv"
    csv.write_text("artist,title\nA,\nA,\n", encoding="utf-8")
    args = SimpleNamespace(per_artist=10, artist=[], csv=csv, out=tmp_path, pages=2, limit=1, interval=3, netease=1,
                           originals=2, variants=1, from_mb=None, netease_batch=20)
    calls = album_api(monkeypatch, [2, 3])
    args.variants = 0
    args.album_target = 1
    cli = Mock(side_effect=[{"songs": [{"name": f"song{i}", "originalId": i+1,
                                       "artists": [{"name": "A"}]}]} for i in range(2)])
    monkeypatch.setattr(collector.ncm, "client", lambda: cli)
    monkeypatch.setattr(collector.ncm, "logged_in", lambda _: True)
    for _ in range(3):
        assert collector.collect(args) == 0
    assert calls == ["artist", "release-group", "release", "release/0"]
    assert cli.call_count == 2
    assert sorted(snapshot(p)[1] for p in tmp_path.glob("*.json")) == [
        "musicbrainz", "netease", "netease"]


def test_album_backfill_uses_whole_last_album(tmp_path, monkeypatch):
    import sys
    calls = album_api(monkeypatch, [4, 8, 2])
    monkeypatch.setattr(sys, "argv", ["collect", "--artist", "A", "--per-artist", "11", "--out", str(tmp_path)])
    assert collector.main() == 0
    assert calls.count("release") == 2
    queued = []
    monkeypatch.setattr(collector, "collect_sources", lambda _, searches: queued.extend(searches))
    monkeypatch.setattr(sys, "argv", ["collect", "--from-mb", str(tmp_path), "--netease", "20",
                                      "--limit", "5", "--out", str(tmp_path / "backfill")])
    assert collector.main() == 0
    assert len(queued) == 12
    assert calls.count("release") == 2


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


def test_empty_records_resume_and_retry_malformed_song(tmp_path, monkeypatch, capsys):
    import json
    args = SimpleNamespace(out=tmp_path, netease=3, netease_batch=20, interval=0)
    searches = [collector.Search(title, "BRÍET") for title in ("Gröf", "Millikafli 2", "Draumurinn")]
    empty = {"code": 200, "data": {"records": [], "total": 0}}
    malformed = {"code": 200, "data": {"records": [{"artists": [{"originalId": 5, "name": "BRÍET"}]}]}}
    song = {"originalId": 12, "name": "Draumurinn", "artists": [{"name": "BRÍET"}]}
    cli = Mock(side_effect=[empty, malformed, {"code": 200, "data": {"records": [song]}}, empty])
    monkeypatch.setattr(collector.ncm, "client", lambda: cli)
    monkeypatch.setattr(collector.ncm, "logged_in", lambda _: True)
    with pytest.raises(RuntimeError, match="1 个搜索词"):
        collector.collect_sources(args, searches)
    assert "Millikafli 2 BRÍET" in capsys.readouterr().err
    data = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert data["query"]["matched_ids"] == {"Gröf BRÍET": [], "Draumurinn BRÍET": ["12"]}
    collector.collect_sources(args, searches)
    assert cli.call_count == 4
    assert "Millikafli 2 BRÍET" in cli.call_args.args


def test_rank_versions_and_distinct_artists():
    def row(i, name, artist="A"):
        return {"id": str(i), "title": name, "artist-credit": [{"artist": {"id": artist}}]}
    rows = [row(1,"Rain (Live)"), row(2,"Rain - acoustic"), row(3,"Rain"),
            row(4,"Rain"), row(5,"RAIN"), row(6,"Rain","B"), row(7,"Fog"),
            row(8,"Rain （VIP remix）")]
    picked = collector.ranking.select(rows, "A", 2, 1, {"7": (100, 400), "2": (500, 600)})
    assert [r["id"] for r in picked] == ["7", "3", "6", "4", "2"]
    assert collector.ranking.family(row(9,"Don't Panic (feat. A)"))[1] is False


def test_artist_limit_finishes_album(tmp_path, monkeypatch):
    import sys
    calls = album_api(monkeypatch, [17, 20, 16, 11])
    monkeypatch.setattr(sys, "argv", ["collect", "--artist", "A", "--limit", "50", "--out", str(tmp_path)])
    assert collector.main() == 0
    rows = snapshot(next(tmp_path.glob("*.json")))[2]
    assert len(rows) == 53
    assert rows[-1]["id"] == "r2-15"
    assert calls.count("release") == 3
    assert len(collector.album_selection.prefix(rows, 17)) == 17
    assert len(collector.album_selection.prefix(rows, 18)) == 37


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



def test_album_sort_cache_and_complete_tracks(tmp_path, monkeypatch):
    import sys
    import json
    album_api(monkeypatch, [2, 3, 4])
    stats = Mock(return_value={"0": (5, 20), "1": (90, 500), "2": (100, 350), "live": (999, 999)})
    monkeypatch.setattr(collector.ranking, "popularity", stats)
    for mode in ("newest", "popular", "balanced", "popular"):
        monkeypatch.setattr(sys, "argv", ["collect", "--artist", "A", "--sort", mode,
                                          "--limit", "1", "--out", str(tmp_path)])
        assert collector.main() == 0
    assert stats.call_count == 2
    files = [json.loads(p.read_text(encoding="utf8")) for p in tmp_path.glob("*.json")]
    assert len(files) == 3
    assert {d["query"].get("sort", "newest"): d["count"] for d in files} == {
        "newest": 2, "popular": 4, "balanced": 3}


def test_album_stats_require_token_and_use_group_id(tmp_path, monkeypatch):
    artist = "8da127cc-c432-418f-b356-ef36210d82ac"
    group = "378fe5ec-3270-48d1-a91c-2cb58ba656c4"
    env = tmp_path / "empty.env"
    monkeypatch.delenv("LISTENBRAINZ_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="LISTENBRAINZ_TOKEN"):
        collector.ranking.popularity(artist, env, albums=True)
    monkeypatch.setenv("LISTENBRAINZ_TOKEN", "test")
    get = Mock(return_value=httpx.Response(200, request=httpx.Request("GET", "https://example.org"),
               json=[dict(release_group_mbid=group, total_user_count=12, total_listen_count=35)]))
    monkeypatch.setattr(collector.ranking.httpx, "get", get)
    assert collector.ranking.popularity(artist, env, albums=True) == {group: (12, 35)}
    assert get.call_args.args[0].endswith("top-release-groups-for-artist/" + artist)


def test_soundtrack_and_missing_stats(capsys):
    groups = [{"id": "a", "first-release-date": "2022", "secondary-types": ["Soundtrack"]},
              {"id": "b", "first-release-date": "2024"}, {"id": "c"}]
    assert not collector.album_selection.alternate(groups[0])
    ordered = collector.album_selection.ordered
    assert ordered(groups, "popular", {"a": (5, 20), "b": (5, 10)}) == groups
    assert [g["id"] for g in ordered(groups, "balanced", {})] == ["b", "a", "c"]
    assert "没有听众统计" in capsys.readouterr().err


def test_resume_failed_page(tmp_path, monkeypatch, capsys):
    args = SimpleNamespace(per_artist=10, out=tmp_path, pages=2, limit=1, interval=5, retries=2,
                           originals=2, variants=1)
    args.variants = 0
    args.album_target = 2
    args.sort = "popular"
    stats = Mock(return_value={"0": (100, 300)})
    monkeypatch.setattr(collector.ranking, "popularity", stats)
    calls = album_api(monkeypatch, [2], failure=503)
    with pytest.raises(RuntimeError, match="release/0.*HTTP 503"):
        collector.collect_artist(args, "A", "")
    assert len(list(tmp_path.glob("*.partial"))) == 1
    assert not list(tmp_path.glob("*.json"))
    args.interval = 10
    rows = collector.collect_artist(args, "A", "")
    assert len(rows) == 2
    assert calls == ["artist", "release-group", "release", "release/0", "release/0"]
    assert stats.call_count == 1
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


def test_explicit_song_uses_recording_search(tmp_path, monkeypatch):
    args = SimpleNamespace(pages=1, limit=25, originals=1, variants=0, per_artist=10, out=tmp_path, interval=3)
    rows = [dict(title="Other", id="a"), dict(title="Rain", id="b")]
    request = Mock(return_value=httpx.Response(200, json={"recordings": rows},
                   request=httpx.Request("GET", collector.mb.URL)))
    monkeypatch.setattr(collector.mb, "request", request)
    assert collector.collect_artist(args, "A", "Rain") == rows[1:]
    assert request.call_args.args[-1].endswith("/recording")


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
