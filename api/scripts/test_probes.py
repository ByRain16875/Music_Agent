"""Offline regression tests. No live credentials or network calls."""

from email.utils import formatdate
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

import probe_export
import probe_musicbrainz as mb
import probe_netease as ncm


def response(status=200, after=None):
    return httpx.Response(
        status,
        request=httpx.Request("GET", mb.URL),
        headers={"Retry-After": after} if after else {},
        json={"recordings": [{"id": "demo", "title": "晴天", "releases": [{"title": "叶惠美"}] * 4}]},
    )


@pytest.fixture
def clock(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr(mb, "EXPORT_DIR", tmp_path)
    monkeypatch.setattr(probe_export, "EXPORT_DIR", tmp_path)
    monkeypatch.setattr(mb, "time", SimpleNamespace(
        time=lambda: 1700000000 + sum(sleeps), sleep=sleeps.append,
    ))
    return sleeps


def test_retry_and_shared_cooldown(clock, monkeypatch):
    get = Mock(side_effect=[response(503), response(429, "12"), response(503), response(), response()])
    monkeypatch.setattr(mb.httpx, "get", get)
    mb.search("晴天", "", 1)
    mb.search("第二首", "", 1)
    assert clock == [5, 12, 20, 3]
    assert get.call_count == 5


def test_server_deadline_survives_return(clock, monkeypatch):
    get = Mock(return_value=response(503, formatdate(1700000120, usegmt=True)))
    monkeypatch.setattr(mb.httpx, "get", get)
    with pytest.raises(httpx.HTTPStatusError):
        mb.search("晴天", "", 1)
    with pytest.raises(RuntimeError, match="120"):
        mb.search("晴天", "", 1)
    assert get.call_count == 1


@pytest.mark.parametrize("status,expected", [(400, 1), (503, 4)])
def test_bounded_retries(clock, monkeypatch, status, expected):
    get = Mock(return_value=response(status))
    monkeypatch.setattr(mb.httpx, "get", get)
    with pytest.raises(httpx.HTTPStatusError):
        mb.search("晴天", "", 1)
    assert get.call_count == expected


def test_full_musicbrainz_export(clock, tmp_path, monkeypatch):
    monkeypatch.setattr(mb.httpx, "get", Mock(return_value=response()))
    monkeypatch.setattr(sys, "argv", ["probe", "--title", "晴天"])
    assert mb.main() == 0
    path, = tmp_path.glob("musicbrainz_*.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["query"]["title"] == data["tracks"][0]["title"] == "晴天"
    assert len(data["raw_response"]["recordings"][0]["releases"]) == 4
    assert len(data["tracks"][0]["release_examples"]) == 3
    with pytest.raises(RuntimeError, match="已存在"):
        probe_export.export_json("test", {}, [], path)


def test_netease_snapshot(tmp_path, monkeypatch):
    song = {"originalId": 42, "name": "晴天", "url": "secret",
            "artists": [{"name": "周杰伦", "originalId": 2}],
            "album": {"name": "叶惠美", "id": "album", "token": "secret"}}
    result = SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"songs": [song]}))
    monkeypatch.setattr(ncm, "ENV_FILE", tmp_path / "empty.env")
    monkeypatch.setattr(ncm, "profile_dir", lambda _: tmp_path / "profile")
    monkeypatch.setenv("NCM_APP_ID", "test")
    monkeypatch.setenv("NCM_PRIVATE_KEY", "secret")
    monkeypatch.setattr(ncm, "cli_path", lambda: "cli.js")
    monkeypatch.setattr(ncm.subprocess, "run", Mock(return_value=result))
    path = tmp_path / "测试" / "歌曲.json"
    monkeypatch.setattr(sys, "argv", ["probe", "--keyword", "晴天", "--output", str(path)])
    assert ncm.main() == 0
    text = path.read_text(encoding="utf-8")
    assert "secret" not in text
    track, = json.loads(text)["tracks"]
    assert track["album"]["id"] == "album"
    assert track["artist_credits"][0]["originalId"] == 2


def test_portable_player(tmp_path, monkeypatch):
    monkeypatch.delenv("MPV_PATH", raising=False)
    binary = tmp_path / ("mpv.exe" if os.name == "nt" else "mpv")
    binary.touch(mode=0o755)
    assert ncm.player_path({"MPV_PATH": str(binary)}).split(os.pathsep)[0] == str(tmp_path)


@pytest.fixture
def netease(tmp_path, monkeypatch):
    """Simulate ncm-cli across invocations, including its unauthenticated JSON."""
    monkeypatch.setattr(ncm, "ENV_FILE", tmp_path / "empty.env")
    monkeypatch.setattr(ncm, "profile_dir", lambda _: tmp_path / "profile")
    monkeypatch.setattr(ncm, "cli_path", lambda: "cli.js")
    monkeypatch.setattr(ncm, "player_path", lambda _: "mpv-bin")
    monkeypatch.setattr(probe_export, "EXPORT_DIR", tmp_path / "exports")
    monkeypatch.setenv("NCM_APP_ID", "test")
    monkeypatch.setenv("NCM_PRIVATE_KEY", "secret")
    sim = SimpleNamespace(commands=[], authorized=False, elapsed=0, end=294)
    monkeypatch.setattr(ncm, "time", SimpleNamespace(
        monotonic=lambda: sim.elapsed,
        sleep=lambda seconds: setattr(sim, "elapsed", sim.elapsed + seconds),
    ))

    def cli(cmd, **kwargs):
        assert "secret" not in cmd and "NCM_PRIVATE_KEY" not in kwargs["env"]
        assert kwargs["env"]["USERPROFILE"] == str(tmp_path / "profile")
        command = cmd[2]
        sim.commands.append(command)
        data = {"success": True}
        if command == "login" and "--check" in cmd:
            if not sim.authorized:
                data = {"success": False, "message": "未登录，请执行 ncm-cli login 完成登录"}
        elif command == "login":
            sim.commands.append("scan")
            sim.authorized = True
        elif command == "logout":
            sim.authorized = False
        elif command == "search":
            data["songs"] = [{"name": "深海", "originalId": 123, "id": "a" * 32,
                              "duration": 294226, "visible": True}]
        elif command == "play":
            sim.elapsed = 0
        elif command == "state":
            if sim.elapsed >= sim.end:
                data["state"] = {"status": "stopped", "position": 0}
            else:
                data["state"] = {"status": "playing", "position": sim.elapsed}
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(data))

    monkeypatch.setattr(ncm.subprocess, "run", cli)

    def invoke(*options):
        monkeypatch.setattr(sys, "argv", ["probe", *options])
        return ncm.main()

    sim.invoke = invoke
    return sim


def test_session_reuse_and_logout(netease):
    assert netease.invoke("--check-login") == 1
    assert "scan" not in netease.commands
    assert netease.invoke("--login") == 0
    assert netease.invoke("--check-login") == 0
    assert netease.invoke("--play", "1") == 0
    assert netease.commands.count("scan") == 1
    assert "stop" not in netease.commands
    assert netease.elapsed >= 294
    assert netease.invoke("--logout") == 0
    assert netease.invoke("--check-login") == 1


def test_short_playback_is_opt_in(netease):
    assert netease.invoke("--play", "1", "--seconds", "8") == 0
    assert netease.elapsed == 8
    assert netease.commands[-1] == "stop"


def test_premature_stop_is_not_completion(netease):
    netease.end = 3
    with pytest.raises(SystemExit, match="无法确认整曲播放"):
        netease.invoke("--play", "1")
    assert "stop" not in netease.commands


def test_login_network_failure_does_not_trigger_qr():
    with pytest.raises(RuntimeError, match="网络异常"):
        ncm.logged_in(lambda *args: ncm.check_error("ENOTFOUND", "检查登录", True))



def test_transient_transport_errors_retry(clock, monkeypatch):
    get = Mock(side_effect=[httpx.ReadTimeout("slow"), httpx.ConnectError("reset"),
                            response(502), response()])
    monkeypatch.setattr(mb.httpx, "get", get)
    assert mb.search("Coldplay", "", 1)["recordings"]
    assert clock == [5, 10, 20]


def test_timeout_exhausted_keeps_cooldown(clock, monkeypatch):
    get = Mock(side_effect=[httpx.ConnectTimeout("timeout"), response()])
    monkeypatch.setattr(mb.httpx, "get", get)
    with pytest.raises(httpx.ConnectTimeout):
        mb.search("Coldplay", "", 1, retries=0)
    mb.search("Coldplay", "", 1)
    assert clock == [5]
