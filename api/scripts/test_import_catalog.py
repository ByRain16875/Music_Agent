"""Integration tests use an explicitly designated migrated PostgreSQL 18 database."""

import json
import os
from uuid import uuid4

import psycopg
import pytest

from import_catalog import isrc, run, snapshot


def export(path, provider, rows, day=1):
    data = dict(provider=provider, count=len(rows), tracks=rows,
                fetched_at=f"2026-01-{day:02d}T10:00:00+00:00")
    if provider == "musicbrainz":
        data["raw_response"] = {"recordings": rows}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_validation(tmp_path):
    assert isrc("tw-k97-03-00503") == "TWK970300503"
    with pytest.raises(ValueError):
        isrc("bad")
    with pytest.raises(ValueError):
        snapshot(export(tmp_path / "unknown.json", "unknown", []))


@pytest.fixture
def db():
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CATALOG_TEST_DATABASE_URL to a migrated test database")
    with psycopg.connect(url) as conn, conn.transaction(force_rollback=True):
        yield conn


def test_snapshots_and_review(db, tmp_path):
    title = str(uuid4())
    song = dict(originalId=str(uuid4().int), title=title, visible=True, duration_ms=101000,
                artist_credits=[{"name": "别名", "token": "discard"}])
    old = export(tmp_path / "old.json", "netease", [dict(song, visible=False)])
    new = export(tmp_path / "new.json", "netease", [song], day=2)
    assert run(db, [old, new]) == (0, 1, 1, 0)
    sid, visible, credits = db.execute(
        "SELECT id, visible, artist_credits FROM catalog.source_tracks WHERE title=%s", (title,)
    ).fetchone()
    assert visible and credits == [{"name": "别名"}]
    artist = dict(id=str(uuid4()), name="Artist", aliases=[{"name": "别名"}])
    rec = {"id": str(uuid4()), "title": title, "length": 100000,
           "artist-credit": [{"artist": artist}]}
    mb = export(tmp_path / "mb.json", "musicbrainz", [rec])
    assert run(db, [mb]) == (1, 0, 0, 1)
    assert run(db, [mb, old, new]) == (0, 0, 3, 0)
    rid, status, method = db.execute(
        "SELECT recording_id,status,method FROM catalog.source_matches WHERE source_id=%s", (sid,)
    ).fetchone()
    assert (status, method) == ("candidate", "metadata")
    db.execute("UPDATE catalog.source_matches SET status='confirmed', reviewed_at=now() "
               "WHERE source_id=%s", (sid,))
    refresh = export(tmp_path / "refresh.json", "netease", [dict(song, artist_credits=[])], day=3)
    assert run(db, [refresh]) == (0, 1, 0, 0)
    assert db.execute("SELECT has_matched_source FROM catalog.track_cards WHERE id=%s",
                      (rid,)).fetchone() == (True,)
    assert db.execute("SELECT artist_credits FROM catalog.source_tracks WHERE id=%s",
                      (sid,)).fetchone() == (credits,)


def test_limit_atomicity_and_isrc(db, tmp_path):
    code = "ZZABC" + str(uuid4().int)[-7:]
    title = str(uuid4())
    mb = export(tmp_path / "mb.json", "musicbrainz",
                [dict(id=str(uuid4()), title=title, isrcs=[code])], day=2)
    src = export(tmp_path / "ncm.json", "netease",
                 [dict(title="alternate", originalId=str(uuid4().int), isrc=code),
                  dict(title="invalid", originalId="bad")])
    with pytest.raises(ValueError), db.transaction():
        run(db, [mb, src])
    assert not db.execute("SELECT FROM catalog.recordings WHERE title=%s", (title,)).fetchall()
    assert run(db, [mb, src], limit=1) == (1, 1, 0, 1)


@pytest.mark.parametrize("count,duration,expected", [
    (1, 102000, ["confirmed"]), (1, 118000, ["candidate"]),
    (2, 100000, ["candidate", "candidate"]),
])
def test_optional_matching(db, tmp_path, count, duration, expected):
    title = str(uuid4())
    artist = dict(id=str(uuid4()), name="M83")
    mb = export(tmp_path / "mb.json", "musicbrainz", [
        {"id": str(uuid4()), "title": title, "length": 100000, "artist-credit": [{"artist": artist}]}
        for _ in range(count)])
    src = export(tmp_path / "ncm.json", "netease", [
        dict(originalId=str(uuid4().int), encryptedId="b"*32, title=title, visible=True,
             duration_ms=duration, artists=["m83"], album={"name": "Other album"})])
    assert run(db, [mb, src])[-1] == count
    run(db, [src], auto_confirm=True)
    def states():
        return [r[0] for r in db.execute(
            "SELECT status FROM catalog.source_matches m JOIN catalog.source_tracks s "
            "ON s.id=m.source_id WHERE title=%s", (title,))]
    assert states() == expected
    db.execute("UPDATE catalog.source_matches SET status='rejected', reviewed_at=now() "
               "WHERE source_id IN (SELECT id FROM catalog.source_tracks WHERE title=%s)", (title,))
    run(db, [src], auto_confirm=True)
    assert states() == ["rejected"] * count


def test_blank_musicbrainz_dates(db, tmp_path):
    rid, eid = str(uuid4()), str(uuid4())
    row = {"id": rid, "title": "Test", "first-release-date": "",
           "releases": [{"id": eid, "title": "Test album", "date": ""}]}
    run(db, [export(tmp_path / "blank.json", "musicbrainz", [row])])
    assert db.execute("SELECT first_release_date FROM catalog.recordings WHERE mbid=%s",
                      (rid,)).fetchone() == (None,)
    assert db.execute("SELECT release_date FROM catalog.releases WHERE mbid=%s",
                      (eid,)).fetchone() == (None,)


def test_choose_compatible_recording_before_counting_versions(db, tmp_path):
    title = "It’s  " + str(uuid4())
    artist = dict(id=str(uuid4()), name="Coldplay")
    mb = export(tmp_path / "mb.json", "musicbrainz", [
        {"id": str(uuid4()), "title": title, "length": length, "disambiguation": note,
         "artist-credit": [{"artist": artist}]}
        for length, note in [(295000, None), (300000, None), (296000, "Live 2012")]])
    src = export(tmp_path / "ncm.json", "netease", [
        dict(originalId=str(uuid4().int), title=title.replace("’  ", "' ").lower(),
             visible=False, duration_ms=296124, artists=["Coldplay"])])
    run(db, [mb, src])
    run(db, [mb, src], auto_confirm=True)
    assert db.execute(
        "SELECT duration_ms, status FROM catalog.recordings r JOIN catalog.source_matches m "
        "ON r.id=m.recording_id WHERE title=%s ORDER BY duration_ms", (title,)
    ).fetchall() == [(295000, "confirmed"), (296000, "candidate"), (300000, "candidate")]


def test_album_limit_keeps_shared_recording_and_all_discs(db, tmp_path):
    from album_selection import STRATEGY, tracks
    from probe_export import export_json

    recording = dict(id=str(uuid4()), title="Older")
    newer = export(tmp_path / "newer.json", "musicbrainz", [dict(recording, title="Newer")], day=2)
    group = {"id": str(uuid4()), "title": "Album", "primary-type": "Album"}
    discs = [{"position": i, "track-count": 1, "tracks": [
        dict(id=str(uuid4()), title="Song", position=1, recording=recording)
    ]} for i in (2, 1)]
    detail = {"id": str(uuid4()), "title": "Album", "media": discs,
              "artist-credit": [{"artist": dict(name="Artist", id=str(uuid4()))}]}
    rows = list(tracks(detail, group))
    assert [row["releases"][0]["media"][0]["position"] for row in rows] == [1, 2]
    album = export_json("musicbrainz", {"strategy": STRATEGY}, [{}, {}], tmp_path / "album.json",
                        raw_response={"recordings": rows})
    run(db, [newer])
    db.execute("UPDATE catalog.recordings SET fetched_at=now()+interval '1 day' WHERE mbid=%s",
               (recording["id"],))
    for _ in range(2):
        run(db, [album], limit=1)
        assert db.execute(
            "SELECT r.title, count(*) FROM catalog.recordings r JOIN catalog.release_tracks t "
            "ON t.recording_id=r.id WHERE r.mbid=%s GROUP BY r.title",
            (recording["id"],)).fetchall() == [("Newer", 2)]
    discs[0]["tracks"].clear()
    with pytest.raises(RuntimeError, match="曲目不完整"):
        list(tracks(detail, group))


def test_chinese_album_match_preserves_version_and_credit(db, tmp_path):
    from collect_catalog import Search, artist_names
    artist = dict(id=str(uuid4()), name="G.E.M. 鄧紫棋")
    rec = {"id": str(uuid4()), "title": "畫 (G.E.M.重生版)",
           "artist-credit": [{"name": "G.E.M.", "artist": artist}]}
    search = Search(rec["title"], "邓紫棋", artist_names(rec, "邓紫棋"))
    assert search.keyword == "画 (G.E.M.重生版) 邓紫棋"
    song = dict(originalId=str(uuid4().int), title="画（G.E.M.重生版）", artists=["G.E.M.邓紫棋"])
    assert search.matches(song)
    assert not search.matches(dict(song, title="画"))
    assert not search.matches(dict(song, artists=["其他歌手"]))
    run(db, [export(tmp_path / "mb.json", "musicbrainz", [rec])])
    run(db, [export(tmp_path / "ncm.json", "netease", [song])], auto_confirm=True)
    assert db.execute("SELECT r.title, m.status FROM catalog.source_matches m "
                      "JOIN catalog.recordings r ON r.id=m.recording_id WHERE r.mbid=%s",
                      (rec["id"],)).fetchone() == (rec["title"], "confirmed")


def test_reset_removes_card_references_only(db):
    from reset_catalog import reset_database
    track = db.execute("INSERT INTO catalog.recordings(mbid,title,fetched_at) "
                       "VALUES(uuidv7(),'Reset',now()) RETURNING id").fetchone()[0]
    user = db.execute("INSERT INTO accounts.users(username,password_hash,display_name,queue_ids) "
                      "VALUES(%s,'hash','user',ARRAY[%s]) RETURNING id", (str(uuid4()), track)).fetchone()[0]
    db.execute("INSERT INTO accounts.playlists(user_id,name,track_ids) VALUES(%s,'list',ARRAY[%s])", (user, track))
    db.execute("INSERT INTO accounts.likes(user_id,track_id) VALUES(%s,%s)", (user, track))
    db.execute("INSERT INTO accounts.playback_events(user_id,track_id,action,position) VALUES(%s,%s,'play',0)", (user, track))
    for apply in (False, True):
        reset_database(db, apply)
        assert db.execute("SELECT display_name, queue_ids FROM accounts.users WHERE id=%s",
                          (user,)).fetchone() == ("user", [] if apply else [track])
        for table in ("playlists", "likes", "playback_events"):
            assert db.execute(f"SELECT count(*) FROM accounts.{table} WHERE user_id=%s",
                              (user,)).fetchone()[0] == int(not apply)


def test_directory_links_alias_and_disc_order(db, tmp_path, monkeypatch):
    from app import catalog, main
    from psycopg.rows import dict_row
    from album_selection import STRATEGY, tracks
    from probe_export import export_json

    def identifier():
        return str(uuid4())

    def query(statement, params):
        with db.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(catalog.CARDS + statement, params).fetchall()

    monkeypatch.setattr(catalog, "query", query)
    name = "BRÍET " + identifier()
    alias = identifier()
    artist = {"id": identifier(), "name": name, "type": "Person", "country": "IS",
              "disambiguation": "Artist note", "aliases": [{"name": alias}]}
    guest = {"id": identifier(), "name": "Guest"}
    group = {"id": identifier(), "title": name, "primary-type": "Album",
             "first-release-date": "2020", "disambiguation": "Album note"}
    rec = {"id": identifier(), "title": "Shared", "artist-credit": [{"artist": guest}]}
    detail = {"id": identifier(), "title": name, "artist-credit": [{"artist": artist}],
              "media": [{"position": i, "track-count": 1, "tracks": [
                  dict(id=identifier(), title=f"Disc {i}", position=1, recording=rec)
              ]} for i in (2, 1)]}
    batch = list(tracks(detail, group))
    album_path = export_json("musicbrainz", {"strategy": STRATEGY}, [{}, {}], tmp_path / "album.json",
                             raw_response={"recordings": batch})
    run(db, [album_path])
    found = main.directory(name.replace("Í", "I"))
    assert {e.kind for e in found} == {"artist", "album"}
    singer, = main.directory(alias)
    assert singer.description == "Artist note" and singer.country == "IS"
    page = main.directory_detail("artist", singer.id)
    album, = page.related
    assert album.description == "Album note" and album.date == "2020"
    song, = page.tracks
    assert song.release_id == album.id and song.artists[0].name == "Guest"
    assert main.fetch_tracks(q=alias)[0].id == song.id
    page = main.directory_detail("album", album.id)
    assert page.related[0].id == singer.id
    assert [t.disc for t in page.tracks] == [1, 2]
    assert len({t.slot_id for t in page.tracks}) == 2
    assert {t.id for t in page.tracks} == {song.id}
