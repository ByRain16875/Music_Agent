"""Control the existing ncm-cli mpv process via its Windows JSON IPC pipe."""
import asyncio
import json
import sys

PIPE = r"\\.\pipe\ncm-mpv"


async def exchange(action, position, pipe):
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    transport, _ = await loop.create_pipe_connection(lambda: protocol, pipe)
    sequence = 0

    async def request(*command):
        nonlocal sequence
        sequence += 1
        transport.write(json.dumps({"command": command, "request_id": sequence}).encode() + b"\n")
        while line := await reader.readline():
            result = json.loads(line)
            if result.get("request_id") != sequence:
                continue
            if result.get("error") == "property unavailable":
                return None
            if result.get("error") != "success":
                raise RuntimeError("mpv 未能执行播放控制命令")
            return result.get("data")
        raise ConnectionError("mpv disconnected")

    try:
        if await request("get_property", "idle-active"):
            return {"status": "stopped", "position": 0}
        if action == "volume":
            await request("set_property", "volume", position)
        if action in ("pause", "resume"):
            await request("set_property", "pause", action == "pause")
        if action == "seek":
            # The IPC pipe can open before the media header is ready.
            for _ in range(12):
                if await request("get_property", "time-pos") is not None:
                    break
                await asyncio.sleep(0.08)
            if not await request("get_property", "seekable"):
                raise RuntimeError("当前音源不支持拖动进度")
            duration = await request("get_property", "duration")
            if duration:
                position = min(position, max(0, duration - 0.1))
            await request("seek", position, "absolute+exact")
        if await request("get_property", "eof-reached"):
            return {"status": "stopped", "position": 0, "ended": True}
        paused = await request("get_property", "pause")
        elapsed = await request("get_property", "time-pos")
        status = "paused" if paused else "playing"
        if elapsed is None and action != "seek":
            status = "loading"
        elif not paused and await request("get_property", "paused-for-cache"):
            status = "buffering"
        return {"status": status,
                "volume": await request("get_property", "volume"),
                "duration": await request("get_property", "duration"),
                "position": position if action == "seek" else max(0, elapsed or 0)}
    finally:
        transport.close()


def control(action, position=None, pipe=PIPE):
    if sys.platform != "win32":
        raise OSError("Windows pipe unavailable")

    async def bounded():
        return await asyncio.wait_for(exchange(action, position, pipe), timeout=2)

    return asyncio.run(bounded(), loop_factory=asyncio.ProactorEventLoop)
