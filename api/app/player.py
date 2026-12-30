"""Single local desktop player. Never pass renderer input to the CLI."""
import re
import subprocess
import time
from contextlib import contextmanager
from threading import Lock, Timer
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import catalog, mpv
if __package__ == "app":
    from scripts import probe_netease as ncm
else:
    from ..scripts import probe_netease as ncm


class Command(BaseModel):
    action: Literal["play", "pause", "resume", "stop", "state", "seek", "volume"]
    track_id: str
    volume: int | None = Field(None, ge=0, le=100, strict=True)
    position: float | None = Field(None, ge=0, allow_inf_nan=False)


class DesktopCommand(Command):
    track_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    playback_id: UUID


@contextmanager
def cli_errors():
    try:
        yield
    except ncm.LoginRequired:
        raise HTTPException(428, "请重新授权网易云音乐") from None
    except PermissionError:
        raise HTTPException(503, "无法访问本机网易云授权目录") from None
    except RuntimeError as exc:
        # The CLI wrapper translates raw responses to safe messages.
        raise HTTPException(502, str(exc)) from None
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        raise HTTPException(502, "网易云播放器响应异常，请检查 mpv 和官方 CLI") from None


def exact_source(track, run):
    original = track.netease_id or ""
    if not re.fullmatch(r"[1-9][0-9]{0,19}", original):
        raise HTTPException(409, "歌曲缺少网易云关联")
    matches = catalog.query("""SELECT original_id,encrypted_id FROM sources
                               WHERE original_id=%s AND playable LIMIT 1""", (original,))
    if matches:
        return matches[0]
    # Private playlist entries may have no Open Platform ID in the catalog.
    keyword = (track.title + " " + track.artist)[:100].strip()
    data = run("搜索", "search", "song", "--keyword", keyword, "--userInput", "搜索歌曲 " + keyword)
    for item in ncm.songs_from(data):
        if (item["originalId"] == original and item["visible"] in (True, "true", "1")
                and isinstance(item["encryptedId"], str)
                and re.fullmatch(r"[a-fA-F0-9]{32}", item["encryptedId"])):
            return {"original_id": original, "encrypted_id": item["encryptedId"]}
    raise HTTPException(409, "开放平台未返回这首歌的可用版本，请关联本地音频或打开网易云")


class DesktopPlayer:
    def __init__(self):
        self.lock = Lock()
        self.active_user = None
        self.configured = set()
        self.active = None
        self.playback_id = None
        self.deadline = 0
        self.timer = None

    def authorize(self, user, action):
        with self.lock, cli_errors():
            run = ncm.client(playback=True, user=user)
            if action == "logout":
                if self.active and self.active_user == user:
                    self.control("stop", self.active, user=user)
                run("退出登录", "logout")
                return {"authorized": False}
            if ncm.logged_in(run):
                return {"authorized": True}
            if action == "check":
                return {"authorized": False}
            result = run("获取二维码", "login", "--background", "--output", "json")
            qr = result.get("qrCodeUrl") if isinstance(result, dict) else None
            if not isinstance(qr, str) or not qr.startswith(("https://", "http://")) or len(qr) > 1500:
                raise HTTPException(502, "网易云未返回有效二维码")
            return {"authorized": False, "qr": qr}

    def _watch(self):
        # The renderer polls while playing or paused. Stop orphaned playback
        # after a crash or loss of the authenticated desktop session.
        self.timer = Timer(45, self._expire)
        self.timer.daemon = True
        self.timer.start()

    def _expire(self):
        with self.lock:
            self.timer = None
            if not self.active:
                return
            if time.monotonic() >= self.deadline:
                try:
                    self.control("stop", self.active, user=self.active_user)
                except (HTTPException, RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
                    pass
            if self.active:
                self._watch()

    def execute(self, command, user=None, track=None):
        with self.lock, cli_errors():
            key = getattr(command, "playback_id", None)
            if self.active and self.active_user != user:
                raise HTTPException(409, "另一声线账号正在使用本机播放器")
            if command.action != "play" and (self.playback_id != key or self.active != command.track_id):
                raise HTTPException(409, "播放已切换或结束")
            if command.action == "play":
                if self.active:
                    self.control("stop", self.active, user=user)
                self.active_user = user
                self.playback_id = key
            try:
                return self.control(command.action, command.track_id, command.position, command.volume,
                                    user=user, track=track)
            finally:
                if self.active and key:
                    self.deadline = time.monotonic() + 45
                    if not self.timer:
                        self._watch()

    def control(self, action, track_id, position=None, volume=None, *, user=None, track=None):
        if action == "volume" and volume is None:
            raise HTTPException(422, "请指定音量")
        if action == "play":
            run = ncm.client(playback=True, user=user)
            if user is not None and not ncm.logged_in(run):
                raise ncm.LoginRequired()
            source = exact_source(track, run) if track is not None else catalog.audio(track_id)
            # The official play command handles authorization and refresh itself.
            if user not in self.configured:
                run("播放器配置", "player", value="mpv")
                self.configured.add(user)
            self.active = track_id
            run("播放", "play", "--song", "--encrypted-id", source["encrypted_id"],
                "--original-id", source["original_id"])
            try:
                state = mpv.control("volume", volume) if volume is not None else mpv.control("state")
                if state["status"] != "stopped":
                    return state
            except OSError:
                pass
        else:
            if self.active != track_id:
                raise HTTPException(409, "当前播放已切换或结束")
            if action == "seek" and position is None:
                raise HTTPException(422, "请指定跳转位置")
            if action != "stop":
                try:
                    state = mpv.control(action, volume if action == "volume" else position)
                except OSError:
                    if action == "seek":
                        raise HTTPException(409, "未连接到 mpv 控制管道，暂时无法跳转") from None
                else:
                    if state["status"] == "stopped":
                        self.active = None
                    return state
            run = ncm.client(playback=True, user=user)
            if action == "volume":
                run("调节音量", "volume", str(volume))
            elif action != "state":
                run("播放器控制", action)
            if action == "stop":
                self.active = None
                return {"status": "stopped", "position": 0}
        # mpv may still be starting immediately after the play command returns.
        for attempt in range(4):
            if attempt:
                time.sleep(0.6)
            result = run("查询播放进度", "state", "--output", "json")
            state = result.get("state") if isinstance(result, dict) else None
            if not isinstance(state, dict) or not state.get("status"):
                raise HTTPException(502, "播放器未返回有效状态")
            status = str(state["status"]).lower()
            if action != "play" or status not in {"idle", "ended", "stopped"}:
                break
        if action == "play" and volume is not None and status in {"playing", "paused"}:
            run("调节音量", "volume", str(volume))
        ended = status == "ended"
        if status in {"idle", "ended", "stopped"}:
            self.active = None
            if action == "play":
                raise HTTPException(502, "播放未启动，请核对网易云授权及歌曲权限")
            status = "stopped"
        if status not in {"playing", "paused", "buffering", "loading", "stopped"}:
            raise HTTPException(502, "无法确认播放器状态")
        result = {"status": status, "position": max(0, float(state.get("position") or 0))}
        if state.get("duration"):
            result["duration"] = max(0, float(state["duration"]))
        if ended:
            result["ended"] = True
        return result


player = DesktopPlayer()
