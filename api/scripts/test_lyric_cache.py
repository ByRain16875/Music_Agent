"""Synthetic NetEase responses only. No account, CLI or live lyrics needed."""
import json
import os
from unittest.mock import Mock
from uuid import uuid4

import pytest

import backfill_lyrics as batch
from app import catalog, lyric_cache, lyrics


def test_real_field_names_and_alignment():
    data = {"lyric": "[00:01.20]A\n[00:02.00]B", "transLyric": "[00:02.00]乙",
            "txtLyric": "A\nB", "romalrc": "[00:01.200]a\n[00:02.000]"}
    assert lyrics.extract({"data": data}) == [
        {"ms": 1200, "text": "A", "translation": None, "romanization": "a"},
        {"ms": 2000, "text": "B", "translation": "乙"}]
    assert lyrics.extract({"data": {"txtLyric": "A\nB"}})[1]["text"] == "B"
    assert lyric_cache.normalize({"data": {"romaLyric": "r"}})["roma_lyric"] == "r"


def test_matching_exports(tmp_path):
    key = "a" * 32
    raw = {"data": {"records": [{"id": key, "originalId": 123}]}}
    (tmp_path / "raw.json").write_text(json.dumps(raw))
    nested = tmp_path / "batch"
    nested.mkdir()
    (nested / "mb.json").write_text('{"provider": "musicbrainz"}')
    (nested / "ncm.json").write_text(json.dumps({
        "provider": "netease", "fetched_at": "2026-12-14T00:00:00+00:00",
        "count": 1, "tracks": [{"encryptedId": key, "originalId": "123"}]}))
    assert batch.exported_ids(tmp_path) == {"123": {key}}


@pytest.mark.parametrize("data", [
    {"originalId": 12, "lyric": "other"},
    {"songId": "b"*32, "lyric": "other"},
    {"originalId": 123, "lyric": ""},
    {"lyric": "missing identity"},
])
def test_bad_response_never_writes(data):
    db = Mock()
    with pytest.raises(ValueError):
        lyric_cache.fetch_and_store(db, {"original_id": "123", "encrypted_id": "a"*32},
                                    Mock(return_value={"data": data}))
    db.execute.assert_not_called()


def test_database_backfill_and_expiry(monkeypatch):
    url = os.getenv("CATALOG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires CATALOG_TEST_DATABASE_URL with migration 003")
    monkeypatch.setenv("DATABASE_URL", url)
    original = str(uuid4().int)[:15]
    encrypted = uuid4().hex
    ids = {original: {encrypted}}
    with catalog.connect() as db, db.transaction(force_rollback=True):
        key = db.execute("""INSERT INTO catalog.source_tracks
            (provider, original_id, encrypted_id, visible, title, artist_credits, fetched_at)
            VALUES ('netease',%s,%s,true,'Example','[]',now()) RETURNING id""",
                         (original, encrypted)).fetchone()["id"]
        pending, _ = batch.plan(db, ids)
        assert len(pending) == 1
        data = {"originalId": int(original), "songId": encrypted, "id": 0,
                "lyric": "[00:01.00]demo", "txtLyric": "demo", "romalrc": "[00:01.000]r"}
        run = Mock(return_value={"code": 200, "data": data})
        assert batch.backfill(db, pending, run, 0) == 0
        run.assert_called_once_with("获取歌词", "song", "lyric", "--songId", encrypted, "--output", "json")
        assert batch.plan(db, ids)[0] == []
        assert batch.plan(db, ids, force=True)[0][0]["source_id"] == key
        assert batch.plan(db, {original: {"bad"}})[1]["mismatch"] == 1
        db.execute("UPDATE catalog.source_lyrics SET fetched_at=now()-interval '2 days' WHERE source_id=%s", (key,))
        assert lyric_cache.read(db, key)["fresh"]
        run.return_value = {"data": {"originalId": original, "pureMusic": True}}
        lyric_cache.fetch_and_store(db, pending[0], run)
        db.execute("UPDATE catalog.source_lyrics SET fetched_at=now()-interval '2 days' WHERE source_id=%s", (key,))
        assert not lyric_cache.read(db, key)["fresh"]
        assert len(batch.plan(db, ids)[0]) == 1
        db.execute("DELETE FROM catalog.source_tracks WHERE id=%s", (key,))
        assert lyric_cache.read(db, key) is None
