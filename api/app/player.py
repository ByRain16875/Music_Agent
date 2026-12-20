"""Single local desktop player. Never pass renderer input to the CLI."""
import subprocess
import time
from threading import Lock
from typing import Literal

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


class DesktopPlayer:
    def __init__(self):
        self.lock = Lock()
        self.active_user = None
        self.configured = False
        self.active = None

    def execute(self, command, user=None):
        with self.lock:
            if command.action != "play" and self.active and self.active_user != user:
                raise HTTPException(409, "当前播放已切换或结束")
            try:
                result = self.control(command.action, command.track_id, command.position, command.volume)
                if command.action == "play":
                    self.active_user = user
                return result
            except ncm.LoginRequired:
                raise HTTPException(428, "请重新授权网易云音乐") from None
            except PermissionError:
                raise HTTPException(503, "无法访问网易云登录目录，请在授权账号的终端启动后端") from None
            except RuntimeError as exc:
                raise HTTPException(502, str(exc)) from None
            except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
                raise HTTPException(502, "网易云播放器响应异常，请检查 mpv 和 CLI") from None

    def control(self, action, track_id, position=None, volume=None):
        if action == "volume" and volume is None:
            raise HTTPException(422, "请指定音量")
        if action == "play":
            source = catalog.audio(track_id)
            run = ncm.client(playback=True)
            # The official play command handles authorization and refresh itself.
            if not self.configured:
                run("播放器配置", "player", value="mpv")
                self.configured = True
            run("播放", "play", "--song", "--encrypted-id", source["encrypted_id"],
                "--original-id", source["original_id"])
            self.active = track_id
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
                    if state["status"] == "stopped" and action != "volume":
                        self.active = None
                    return state
            run = ncm.client(playback=True)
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
            if action != "volume":
                self.active = None
            if action == "play":
                raise HTTPException(502, "播放未启动，请核对网易云授权及歌曲权限")
            status = "stopped"
        if status not in {"playing", "paused", "buffering", "loading", "stopped"}:
            raise HTTPException(502, "无法确认播放器状态")
        result = {"status": status, "position": max(0, float(state.get("position") or 0))}
        if ended:
            result["ended"] = True
        return result


player = DesktopPlayer()
