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
