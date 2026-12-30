"""Cache public album thumbnails by URL, never accepting arbitrary client URLs."""
import asyncio
from hashlib import sha256
import os
import ssl
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time

import httpx
from dotenv import dotenv_values
from fastapi import HTTPException
from fastapi.responses import Response


def cache_root():
    env_file = Path(__file__).resolve().parents[2] / ".env"
    override = os.getenv("COVER_CACHE_DIR") or dotenv_values(env_file).get("COVER_CACHE_DIR")
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            raise ValueError("COVER_CACHE_DIR 必须使用绝对路径")
        return path
    if os.name == "nt" and Path("D:/").is_dir():
        return Path("D:/MA_cache")
    return Path(os.getenv("LOCALAPPDATA") or Path.home() / ".cache") / "MusicAgent" / "covers"


ROOT = cache_root()
TLS = ssl.create_default_context()
SLOTS = asyncio.Semaphore(4)
URLS = {}
IN_FLIGHT = {}
LIMIT = 3 * 1024 * 1024
TTL = 30 * 86400


def register(url):
    if not url:
        return None
    key = sha256(url.encode()).hexdigest()
    URLS[key] = url
    return "/api/covers/" + key


def urls(primary, fallback):
    first, second = register(primary), register(fallback)
    if first == second:
        return first, None
    if first and second and not (ROOT / first.split("/")[-1]).is_file() and (ROOT / second.split("/")[-1]).is_file():
        return second, first
    return first, second


def allowed(url):
    host = url.host
    return (url.scheme == "https" and url.port in (None, 443) and not url.userinfo
            and (host in {"coverartarchive.org", "archive.org", "y.gtimg.cn", "imge.kugou.com", "imgessl.kugou.com"}
                 or host.endswith((".archive.org", ".music.126.net"))))


def image_type(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


async def download(url):
    async with SLOTS, httpx.AsyncClient(verify=TLS, timeout=8, headers={"User-Agent": "MusicAgent/0.1.0"}) as client:
        target = httpx.URL(url)
        for _ in range(6):
            if not allowed(target):
                return None
            async with client.stream("GET", target) as response:
                if response.is_redirect and response.next_request:
                    target = response.next_request.url
                    continue
                response.raise_for_status()
                data = bytearray()
                async for block in response.aiter_bytes():
                    data.extend(block)
                    if len(data) > LIMIT:
                        return None
                if image_type(data):
                    return bytes(data)
                return None


async def load(key):
    path = ROOT / key
    now = time()
    try:
        data = path.read_bytes()
        if image_type(data) and now - path.stat().st_mtime < TTL:
            return data
    except OSError:
        data = None
    miss = path.with_suffix(".miss")
    if miss.exists() and now - miss.stat().st_mtime < 1800:
        return data
    if key not in URLS:
        return data
    try:
        fresh = await download(URLS[key])
        if fresh:
            ROOT.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=ROOT, delete=False) as temp:
                temp.write(fresh)
            os.replace(temp.name, path)
            return fresh
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            ROOT.mkdir(parents=True, exist_ok=True)
            miss.touch()
    except (httpx.HTTPError, OSError):
        pass
    return data


async def get(key):
    if key not in IN_FLIGHT:
        task = asyncio.create_task(load(key))
        IN_FLIGHT[key] = task
        task.add_done_callback(lambda _: IN_FLIGHT.pop(key, None))
    return await asyncio.shield(IN_FLIGHT[key])


async def warm(rows):
    async def one(url, fallback):
        for src in dict.fromkeys((url, fallback)):
            if src and await get(register(src).rsplit("/", 1)[1]):
                return 1
        return 0

    return sum(await asyncio.gather(*(one(*row) for row in rows)))


async def serve(key: str):
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise HTTPException(404)
    data = await get(key)
    if not data or not image_type(data):
        raise HTTPException(404, "暂无封面")
    return Response(data, media_type=image_type(data), headers={
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})
