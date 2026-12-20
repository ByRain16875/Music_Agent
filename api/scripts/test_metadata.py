import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

import backfill_metadata as job
from backfill_metadata import providers as meta


def test_netease_only_album_fields_and_both_ids():
    obj = {"originalId": 34780579, "id": "B"*32, "name": "小梦大半", "language": "国语",
           "company": "上海趣果", "genre": None, "description": "专辑介绍\n第二行",
           "publishTime": 1469462400000, "subed": True, "extMap": {"token": "secret"},
           "artists": [{"name": "陈粒", "subed": True}], "coverImgUrl": "http://p1.music.126.net/a.jpg"}

    def cli(stage, *command):
        assert command == ("album", "get", "--albumId", "B"*32, "--descFlag", "true", "--output", "json")
        return {"data": obj}

    data = meta.netease(cli, "34780579", "B"*32)
    assert data["publish_time_ms"] == 1469462400000
    assert not data["genre"] and data["language"] == "国语" and data["company"] == "上海趣果"
    assert data["cover_url"].startswith("https://") and data["artists"] == [{"name": "陈粒"}]
    assert not {"subed", "extMap"} & data.keys()
    with pytest.raises(ValueError):
        meta.netease(cli, "0", "B"*32)
    obj["id"] = "C"*32
    with pytest.raises(ValueError):
        meta.netease(cli, "34780579", "B"*32)


def test_lb_metadata_respects_level(monkeypatch):
    key, artist, genre = (str(uuid4()) for _ in range(3))
    tag = {"tag": "rock", "count": 3, "genre_mbid": genre}
    response = {key: {"recording": {"name": "song"}, "tag": {
        "recording": [], "release_group": [tag], "artist": [dict(tag, artist_mbid=artist)]}}}
    monkeypatch.setattr(meta, "request", lambda *a, **kw: response)
    data = meta.listenbrainz(None, "recording", [key])[key]
    assert data["tags"] == []
    assert data["artist_tags"] == [dict(name="rock", votes=3, genre_mbid=genre, artist_mbid=artist)]
    with pytest.raises(ValueError):
        meta.listenbrainz(None, "recording", [str(uuid4())])


def test_popularity_by_id_not_position(monkeypatch):
    a, b = str(uuid4()), str(uuid4())
    rows = [dict(artist_mbid=b, total_user_count=None, total_listen_count=None),
            dict(artist_mbid=a, total_user_count=0, total_listen_count=6)]
    monkeypatch.setattr(meta, "request", lambda *args, **kw: rows)
    result = meta.popularity(None, "artist", [a, b])
    assert result[a]["listeners"] == 0 and result[b]["listeners"] is None
    rows[1]["artist_mbid"] = b
    with pytest.raises(ValueError):
        meta.popularity(None, "artist", [a, b])
    rows[1].update(artist_mbid=a, total_user_count=-1)
    with pytest.raises(ValueError):
        meta.popularity(None, "artist", [a, b])


def test_musicbrainz_work_credits_and_genres(monkeypatch):
    key, genre = str(uuid4()), str(uuid4())
    data = dict(id=key, title="Song", genres=[dict(name="pop", id=genre)],
                tags=[dict(name="pop", count=4)], aliases=[],
                relations=[{"target-type": "work", "type": "performance", "work": {
                    "title": "Work", "relations": [
                        {"target-type": "artist", "type": "composer", "artist": {"name": "A"}}]}}])
    monkeypatch.setattr(meta.mb, "request", lambda *a: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: data))
    doc = meta.musicbrainz("recording", key)
    assert doc["tags"][0]["genre_mbid"] == genre
    assert doc["relations"][0]["credits"][0]["type"] == "composer"
    with pytest.raises(ValueError):
        meta.musicbrainz("recording", str(uuid4()))


def test_wikidata_authoritative_links_and_reverse_id(monkeypatch):
    def link(url):
        return dict(type="wikidata", target="url", entity=dict(resource=url))

    data = dict(relations=[link("https://www.wikidata.org/wiki/Q123"), link("https://fake.org/wiki/Q456")])
    assert meta.wikidata_ids(data) == ["Q123"]
    data["relations"].append(link("https://www.wikidata.org/wiki/Q456"))
    assert meta.wikidata_ids(data) == ["Q123", "Q456"]
    response = {"entities": {"Q123": {"type": "item", "id": "Q123", "claims": {
        "P434": [{"mainsnak": {"snaktype": "value", "datavalue": {"value": str(uuid4())}}}],
        "P18": [{"rank": "deprecated"}], "P99999": [{}]}}}}
    monkeypatch.setattr(meta, "request", lambda *a, **kw: response)
    assert list(meta.wikidata(None, ["Q123"])["Q123"]["claims"]) == ["P434"]
    assert not job.fetch(None, None, "wikidata", "artist", {"test": ["Q123"]}, ["test"])


def test_redirect_and_ambiguous_wikidata_links(monkeypatch):
    def item(qid, value):
        claim = {"mainsnak": {"snaktype": "value", "datavalue": {"value": value}}}
        return {"id": qid, "type": "item", "claims": {"P436": [claim]}}

    entities = {
        "Q1": dict(item("Q2", "a"), redirects={"from": "Q1", "to": "Q2"}),
        "Q3": item("Q3", "b"), "Q4": item("Q4", "other"), "Q5": item("Q6", "c"),
    }
    monkeypatch.setattr(meta, "request", lambda *a, **kw: {"entities": entities})
    pending = {"a": ["Q1"], "b": ["Q3", "Q4"], "c": ["Q5"], "d": ["Q7"]}
    results = job.fetch(None, None, "wikidata", "release_group", pending, list(pending))
    assert set(results) == {"a", "b"}
    assert results["a"]["id"] == "Q2" and results["a"]["source_qids"] == ["Q1"]
    assert results["b"]["id"] == "Q3"
    entities["Q4"] = item("Q4", "b")
    assert not job.fetch(None, None, "wikidata", "release_group", pending, ["b"])
    entities["Q1"]["claims"] = {}
    assert not job.fetch(None, None, "wikidata", "release_group", pending, ["a"])


def test_acousticbrainz_negative_class_and_mbid(tmp_path):
    import probe_acousticbrainz as ab

    key = uuid4()
    sample = {"metadata": {"tags": {"musicbrainz_recordingid": [str(key)]}},
              "highlevel": {"mood_sad": {"all": {"not_sad": .94, "sad": .06},
                                          "probability": .94, "value": "not_sad"}}}
    path = tmp_path / f"{key}-0.json"
    path.write_text(json.dumps(sample))
    assert ab.extract(path)["scores"] == {"sad": .06}
    (tmp_path / f"{key}-1.json").write_text(json.dumps(sample))
    assert ab.coverage(tmp_path, {key})["verified_matches"] == 1
    sample["metadata"]["tags"]["musicbrainz_recordingid"] = [str(uuid4())]
    path.write_text(json.dumps(sample))
    with pytest.raises(ValueError):
        ab.extract(path)


def test_album_candidates_require_unique_evidence(monkeypatch):
    from app import metadata

    first = dict(name="Twicetagram", hits=13, total=13, linked=False)
    other = dict(first, name="Merry & Happy")
    items = [other, first]
    monkeypatch.setattr(metadata.catalog, "query", lambda *args: items)
    assert metadata.album_details(uuid4(), "twicetagram") == first
    items.append(dict(first))
    assert not metadata.album_details(uuid4(), "twicetagram")
    first["linked"] = True
    assert metadata.album_details(uuid4(), "twicetagram") is first


def test_snapshot_latest_alias_and_preview_only(tmp_path, monkeypatch):
    key = str(uuid4())
    for i in [2, 1]:
        row = dict(id=key, title="test", aliases=[dict(name=f"alias{i}"), dict(name="test")])
        data = dict(provider="musicbrainz", fetched_at=f"2025-01-0{i}T12:00:00Z", count=1,
                    raw_response=dict(recordings=[row]))
        (tmp_path / f"musicbrainz_{i}.json").write_text(json.dumps(data), encoding="utf-8")
    assert job.saved_aliases(tmp_path)[key][1]["aliases"] == [{"name": "alias2"}]
    monkeypatch.setattr(job, "plan", lambda *a: {key: None})
    monkeypatch.setattr(job, "fetch", lambda *a: pytest.fail("preview called network"))
    args = SimpleNamespace(source="musicbrainz", limit=1, probe=False, apply=False)
    assert job.execute(None, None, args, "artist") == 0
    args.probe = True
    monkeypatch.setattr(job, "fetch", lambda *a: {key: {"tags": []}})
    assert job.execute(None, None, args, "artist") == 0


@pytest.fixture
def db():
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CATALOG_TEST_DATABASE_URL to an isolated DB migrated through 005")
    with psycopg.connect(url, row_factory=dict_row) as conn, conn.transaction(force_rollback=True):
        yield conn


def test_fks_level_dedup_history_and_rollback(db):
    key, aid = str(uuid4()), str(uuid4())
    now = datetime.now(timezone.utc)
    rid = db.execute("INSERT INTO catalog.recordings(mbid,title,fetched_at) VALUES(%s,'T',now()) "
                     "RETURNING id", (key,)).fetchone()["id"]
    with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
        job.save(db, "musicbrainz", "artist", key, {"name": "wrong type"}, now)
    artist = db.execute("INSERT INTO catalog.artists(mbid,name) VALUES(%s,'A') RETURNING id",
                        (aid,)).fetchone()["id"]
    db.execute("INSERT INTO catalog.recording_artists(recording_id,position,artist_id,credited_name)"
               " VALUES(%s,1,%s,'A')", (rid, artist))
    tag = dict(name="jazz", votes=2, genre_mbid=str(uuid4()))
    for provider in ["listenbrainz", "musicbrainz"]:
        job.save(db, provider, "recording", key, {"tags": [tag]}, now)
    job.save(db, "mb_snapshot", "recording", key, {"aliases": [{"name": "B"}]}, now)
    job.save(db, "mb_snapshot", "recording", key, {"aliases": [{"name": "old"}]}, now-timedelta(days=1))
    job.save(db, "musicbrainz", "artist", aid, {"tags": [tag]}, now)
    assert db.execute("SELECT name FROM catalog.recording_aliases WHERE recording_id=%s",
                      (rid,)).fetchall() == [{"name": "B"}]
    assert db.execute("SELECT kind FROM catalog.recording_tag_evidence WHERE recording_id=%s ORDER BY kind",
                      (rid,)).fetchall() == [{"kind": "artist"}, {"kind": "recording"}]
    for days, n in [(0, 1), (0, 2), (0, None), (1, 3)]:
        job.save(db, "popularity", "recording", key, dict(listeners=n, listens=n), now+timedelta(days=days))
    assert db.execute("SELECT listeners FROM catalog.listenbrainz_popularity WHERE mbid=%s ORDER BY day",
                      (key,)).fetchall() == [{"listeners": 2}, {"listeners": 3}]
    with pytest.raises(ValueError), db.transaction():
        job.save(db, "musicbrainz", "artist", aid, {"tags": []}, now)
        raise ValueError("rollback")
    assert db.execute("SELECT name FROM catalog.entity_tags WHERE mbid=%s", (aid,)).fetchone()["name"] == "jazz"
    db.execute("DELETE FROM catalog.recordings WHERE id=%s", (rid,))
    assert not db.execute("SELECT FROM catalog.entity_metadata WHERE mbid=%s", (key,)).fetchall()
    assert not db.execute("SELECT FROM catalog.listenbrainz_popularity WHERE mbid=%s", (key,)).fetchall()


def test_netease_plan_requires_confirmed_and_skips_cached(db):
    from psycopg.types.json import Jsonb

    album_id = str(uuid4().int)
    encrypted = uuid4().hex.upper()
    args = SimpleNamespace(album_id=album_id, force=False)
    rec = db.execute("INSERT INTO catalog.recordings(mbid,title,fetched_at) VALUES(uuidv7(),'T',now()) "
                     "RETURNING id").fetchone()["id"]
    src = db.execute("""INSERT INTO catalog.source_tracks(provider,original_id,title,album,artist_credits,fetched_at)
                     VALUES('netease',%s,'T',%s,'[]',now()) RETURNING id""",
                     (str(uuid4().int), Jsonb(dict(originalId=album_id, id=encrypted)))).fetchone()["id"]
    db.execute("INSERT INTO catalog.source_matches(recording_id,source_id,method) VALUES(%s,%s,'metadata')",
               (rec, src))
    assert not job.plan(db, "netease", "album", args)
    db.execute("UPDATE catalog.source_matches SET status='confirmed',reviewed_at=now() WHERE source_id=%s",
               (src,))
    assert job.plan(db, "netease", "album", args) == {album_id: encrypted}
    data = meta.netease(lambda *a: {"data": dict(originalId=album_id, id=encrypted,
                         name="A", artists=[], description="intro")}, album_id, encrypted)
    for _ in range(2):
        job.save(db, "netease", "album", album_id, data, datetime.now(timezone.utc))
    assert not job.plan(db, "netease", "album", args)
    assert db.execute("SELECT description FROM catalog.source_album_details WHERE source_id=%s",
                      (src,)).fetchall() == [{"description": "intro"}]


def test_track_info_prefers_direct_evidence_and_latest_measured_counts(db, monkeypatch):
    from app import main, catalog

    monkeypatch.setattr(catalog, "query", lambda q, args: db.execute(catalog.CARDS + q, args).fetchall())
    mbid = str(uuid4())
    rid = db.execute("INSERT INTO catalog.recordings(mbid,title,fetched_at) VALUES(%s,'Track',now()) "
                     "RETURNING id", (mbid,)).fetchone()["id"]
    now = datetime.now(timezone.utc)
    composer = {"target": "artist", "type": "composer", "entity": {"name": "Example"}}
    data = {"tags": [{"name": "rock", "genre_mbid": str(uuid4()), "votes": 3}],
            "aliases": [{"name": "TRACK"}, {"name": "曲名"}],
            "relations": [{"target": "work", "credits": [composer, composer]}]}
    job.save(db, "musicbrainz", "recording", mbid, data, now)
    job.save(db, "popularity", "recording", mbid, dict(listens=0, listeners=0), now)
    job.save(db, "popularity", "recording", mbid, dict(listens=None, listeners=None), now+timedelta(days=1))
    info = main.track_metadata(rid)
    assert info.genres == ["rock"] and info.aliases == ["曲名"]
    assert info.credits == {"作曲": ["Example"]}
    assert info.listens == 0 and info.stats_day == now.date()
