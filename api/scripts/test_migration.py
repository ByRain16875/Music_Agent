"""Offline package boundaries and integrity. Never connect to the working database."""
import json
from hashlib import sha256
from uuid import uuid4
from zipfile import ZipFile

import pytest

from migration import export_data, import_data
from scripts import import_catalog, reset_catalog


def make_package(root):
    files = {}
    for name in (*import_data.CORE, *import_data.DATA):
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"[]")
        files[name] = sha256(b"[]").hexdigest()
    (root / "extra/manifest.json").write_text(json.dumps({"version":1,"files":files}))
    return files


def test_package_boundaries(tmp_path, monkeypatch):
    files = make_package(tmp_path)
    (tmp_path / "private.env").write_bytes(b"not part of the catalog")
    batch = tmp_path / "01"
    batch.mkdir()
    raw = batch / "musicbrainz_a.json"
    raw.write_bytes(b"{}")
    export_data.archive(tmp_path,files)
    with ZipFile(tmp_path / "music_catalog.zip") as archive:
        assert set(archive.namelist()) == {"exports/" + name for name in [*files, "extra/manifest.json"]}
    docs, images = import_data.read_package(tmp_path)
    assert not images and set(docs) == import_data.DATA
    assert set(import_catalog.snapshot_paths(tmp_path)) == {raw, *(tmp_path / n for n in import_data.CORE)}
    monkeypatch.setattr(reset_catalog, "EXPORTS", tmp_path)
    assert reset_catalog.exports() == [raw]


def test_integrity_and_paths(tmp_path):
    files = make_package(tmp_path)
    manifest = tmp_path / "extra/manifest.json"
    manifest.unlink()
    with pytest.raises(ValueError, match="manifest"):
        import_data.read_package(tmp_path)
    files["pics/../outside"] = "0"*64
    manifest.write_text(json.dumps({"version":1,"files":files}))
    with pytest.raises(ValueError, match="未知路径"):
        import_data.read_package(tmp_path)
    make_package(tmp_path)
    (tmp_path/"lyrics/lyrics.json").write_bytes(b"truncated")
    with pytest.raises(ValueError, match="校验失败"):
        import_data.read_package(tmp_path)


def test_profile_merge_and_reject_mismatch(tmp_path):
    key = str(uuid4())
    old = dict(recording_mbid=key, version="scene-v2", model="A", provider="tokenhub",
               generated_at="2026-02-01T00:00:00Z", input_hash="a"*64,
               profile=dict(valence=None, energy=None, tempo_band=None, groove=None,
                            vocal_presence=None, moods=[], scenes=[], lyrical_moods=[],
                            themes=["love"], evidence={"themes":["lyrics"]}, basis="documented"),
               search={})
    folder = tmp_path/"generated"/"song_profiles"/"scene-v2"/key
    folder.mkdir(parents=True)
    newer = dict(old, generated_at="2026-03-01T00:00:00Z", input_hash="b"*64)
    path = folder / ("b"*64+".json")
    path.write_text(json.dumps(newer))
    assert import_data.profile_records(tmp_path,[old]) == [newer]
    path.write_text(json.dumps(old))
    with pytest.raises(ValueError, match="不一致"):
        import_data.profile_records(tmp_path,[])


def test_cache_only_copies_valid_files(tmp_path):
    raw = b"\xff\xd8\xffimage"
    pic = tmp_path / ("a"*64)
    pic.write_bytes(raw)
    dest = tmp_path / "covers"
    import_data.restore_pictures([(pic, sha256(raw).hexdigest())], dest)
    assert (dest/pic.name).read_bytes() == raw
    with pytest.raises(ValueError,match="变化"):
        import_data.restore_pictures([(pic,"b"*64)],tmp_path/"empty")
