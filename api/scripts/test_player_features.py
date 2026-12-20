"""Offline coverage for official lyrics envelopes and desktop volume."""
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError

from app import lyrics, player


def test_multiple_stamps_translation_offset_and_plain():
    data = {"data": {"lrc": {"lyric": "[ar:Test]\n[offset:20]\n[00:10.123][00:01.5]A\n[00:03.02]B"},
                     "tlyric": {"lyric": "[00:01.52]甲\n[00:03.04]乙"}}}
    assert lyrics.extract(data) == [
        dict(ms=1520, text="A", translation="甲"),
        dict(ms=3040, text="B", translation="乙"),
        dict(ms=10143, text="A", translation=None),
    ]
    assert lyrics.extract({"data": {"nonScrollingLyric": "one\ntwo"}}) == [
        dict(ms=None, text="one", translation=None), dict(ms=None, text="two", translation=None)]
    assert lyrics.extract({"data": {"noLyric": True, "message": "no lyrics"}}) == []


def test_lyrics_use_playable_source_only(monkeypatch):
    run = Mock(return_value={"data": {"originalId": 42, "lyric": "[00:00.00]test"}, "token": "secret"})
    source = Mock(side_effect=HTTPException(409, "unavailable"))
    monkeypatch.setattr(lyrics.catalog, "audio", source)
    monkeypatch.setattr(lyrics.ncm, "client", lambda: run)
    track = uuid4()
    with pytest.raises(HTTPException) as err:
        lyrics.lyrics(track, Response())
    assert err.value.status_code == 409
    run.assert_not_called()
    source.side_effect = None
    source.return_value = {"source_id": uuid4(), "original_id": "42", "encrypted_id": "a"*32}
    from unittest.mock import MagicMock
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = None
    monkeypatch.setattr(lyrics.catalog, "connect", lambda: db)
    db.__enter__.return_value = db
    assert lyrics.lyrics(track, Response()) == {"lines": [dict(ms=0, text="test", translation=None)]}
    source.assert_called_with(str(track))
    run.assert_called_once_with("获取歌词", "song", "lyric", "--songId", "a"*32, "--output", "json")
    run.side_effect = lyrics.ncm.CommandUnavailable("secret")
    with pytest.raises(HTTPException) as err:
        lyrics.lyrics(track, Response())
    assert err.value.status_code == 501 and "secret" not in err.value.detail


def test_volume_ipc_and_fallback(monkeypatch):
    desktop = player.DesktopPlayer()
    desktop.active = "song"
    desktop.active_user = "me"
    ipc = Mock(return_value={"status": "playing", "position": 4, "volume": 0})
    monkeypatch.setattr(player.mpv, "control", ipc)
    command = player.Command(action="volume", track_id="song", volume=0)
    with pytest.raises(HTTPException):
        desktop.execute(command, "another")
    ipc.assert_not_called()
    assert desktop.execute(command, "me")["volume"] == 0
    ipc.assert_called_once_with("volume", 0)
    for bad in (-1, 101, 1.5):
        with pytest.raises(ValidationError):
            player.Command(action="volume", track_id="song", volume=bad)
    ipc.side_effect = OSError()
    cli = Mock(return_value={"state": {"status": "playing", "position": 4}})
    monkeypatch.setattr(player.ncm, "client", lambda **kwargs: cli)
    desktop.execute(command.model_copy(update={"volume": 57}), "me")
    cli.assert_any_call("调节音量", "volume", "57")
