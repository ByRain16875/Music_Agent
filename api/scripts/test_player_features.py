"""Offline coverage for official playback, desktop controls and lyrics."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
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


def test_desktop_lyrics_without_cli():
    from app.main import parse_lyrics, LyricsInput
    assert parse_lyrics(LyricsInput()) == {"lines": []}
    with pytest.raises(ValidationError):
        LyricsInput(lrc="x" * 500001)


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


def test_expired_authorization_blocks_play(monkeypatch):
    cli = Mock(side_effect=player.ncm.LoginRequired())
    factory = Mock(return_value=cli)
    monkeypatch.setattr(player.ncm, "client", factory)
    desktop = player.DesktopPlayer()
    play = player.DesktopCommand(action="play", track_id=str(uuid4()), playback_id=uuid4())
    with pytest.raises(HTTPException) as error:
        desktop.execute(play, "me", SimpleNamespace(netease_id="123"))
    assert error.value.status_code == 428
    assert desktop.active is None
    factory.assert_called_once_with(playback=True, user="me")
    cli.assert_called_once_with("检查登录", "login", "--check", "--output", "json")


@pytest.mark.parametrize("invalid", [{"originalId": 124}, {"visible": False}, {"visible": None},
                                     {"encryptedId": "bad"}])
def test_never_substitute_another_recording(monkeypatch, invalid):
    monkeypatch.setattr(player.catalog, "query", Mock(return_value=[]))
    track = SimpleNamespace(netease_id="123", title="Title", artist="Singer")
    row = dict(name=track.title, originalId=123, encryptedId="a" * 32, visible=True)
    run = Mock(return_value={"songs": [{**row, **invalid}]})
    with pytest.raises(HTTPException) as error:
        player.exact_source(track, run)
    assert error.value.status_code == 409


def test_reject_stale_commands_and_stop_abandoned_session(monkeypatch):
    desktop = player.DesktopPlayer()
    desktop.active, desktop.active_user, desktop.playback_id = str(uuid4()), "alice", uuid4()
    cli = Mock()
    monkeypatch.setattr(player.ncm, "client", Mock(return_value=cli))
    ipc = Mock()
    monkeypatch.setattr(player.mpv, "control", ipc)
    for user, key, action in (("alice", uuid4(), "stop"), ("bob", desktop.playback_id, "state"),
                              ("bob", uuid4(), "play")):
        command = player.DesktopCommand(action=action, track_id=desktop.active, playback_id=key)
        with pytest.raises(HTTPException) as error:
            desktop.execute(command, user)
        assert error.value.status_code == 409
    ipc.assert_not_called()
    cli.assert_not_called()
    desktop._expire()
    cli.assert_called_once_with("播放器控制", "stop")
    assert desktop.active is None and desktop.timer is None


def test_mpv_pipe_can_open_before_stream_is_ready(monkeypatch):
    async def check():
        props = {"time-pos": None, "seekable": False, "duration": None}
        commands = []

        async def connect(factory, pipe):
            reader = factory()._stream_reader

            def write(line):
                message = json.loads(line)
                cmd = message["command"]
                commands.append(cmd)
                value = props.get(cmd[1]) if cmd[0] == "get_property" else None
                if cmd == ["get_property", "time-pos"] and props.get("opening"):
                    props.update({"time-pos": 0, "seekable": True, "duration": 12})
                reader.feed_data(json.dumps({"request_id": message["request_id"], "data": value,
                                             "error": "success"}).encode() + b"\n")
            return SimpleNamespace(write=write, close=lambda: None), None

        monkeypatch.setattr(asyncio.get_running_loop(), "create_pipe_connection", connect, raising=False)
        assert (await player.mpv.exchange("state", None, "fake"))["status"] == "loading"
        props["opening"] = True
        state = await player.mpv.exchange("seek", 2.1, "fake")
        assert state["position"] == 2.1 and ["seek", 2.1, "absolute+exact"] in commands
        props["paused-for-cache"] = True
        assert (await player.mpv.exchange("state", None, "fake"))["status"] == "buffering"

    asyncio.run(check())
