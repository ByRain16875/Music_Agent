"""Windows local launcher. Run from api with python -m scripts.start_tag_services."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlparse
from urllib.request import urlopen
from zipfile import ZipFile

from app import tag_jobs

VERSION = "8.12.2"
PACKAGE = f"Redis-{VERSION}-Windows-x64-msys2"
SHA256 = "885bbe7c561448d65b7330a74b173a215a9003ef6299eaf765d6e0f9f775c16a"
API = Path(__file__).resolve().parents[1]


def redis_binary(root, installed_only):
    folder = root / f"redis-{VERSION}"
    server = folder / PACKAGE / "redis-server.exe"
    if server.is_file():
        return server
    if installed_only:
        raise RuntimeError("Run python -m scripts.start_tag_services in api to install Redis")
    url = f"https://github.com/redis-windows/redis-windows/releases/download/{VERSION}/{PACKAGE}.zip"
    print(f"Downloading Redis for Windows {VERSION} ...")
    with urlopen(url, timeout=45) as response:
        content = response.read()
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise RuntimeError("Redis archive checksum mismatch")
    archive = root / f"{PACKAGE}.zip"
    archive.write_bytes(content)
    with ZipFile(archive) as files:
        files.extractall(folder)
    if not server.is_file():
        raise RuntimeError("Redis executable missing from archive")
    return server


def launch(cmd, cwd, log, service):
    with log.open("ab") as output:
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=output,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(40):
        if proc.poll() is not None:
            break
        if tag_jobs.queue_status()[service]:
            print(f"{service} ready (PID {proc.pid})")
            return
        time.sleep(0.4)
    raise RuntimeError(f"Check {log} for {service} startup errors")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check only, do not start or download anything")
    parser.add_argument("--installed-only", action="store_true", help="Never download Redis")
    args = parser.parse_args()
    status = tag_jobs.queue_status()
    if args.check or all(status.values()):
        print(status)
        return 0 if all(status.values()) else 1
    if sys.platform != "win32":
        raise RuntimeError("Start Redis and Celery as described in api/README.md")
    root = Path(os.environ["LOCALAPPDATA"]) / "MusicAgent"
    root.mkdir(exist_ok=True)
    if not status["redis"]:
        url = urlparse(tag_jobs.broker)
        if (url.scheme != "redis" or url.hostname not in ("127.0.0.1", "localhost")
                or (url.port or 6379) != 6379 or url.username or url.password or url.query):
            raise RuntimeError("Start the configured Redis instance and retry")
        data = root / "redis-data"
        data.mkdir(exist_ok=True)
        launch([str(redis_binary(root, args.installed_only)), "--bind", "127.0.0.1", "--port", "6379",
                "--protected-mode", "yes", "--appendonly", "yes"], data, root / "redis.log", "redis")
    if not tag_jobs.queue_status()["celery"]:
        launch([sys.executable, "-m", "celery", "-A", "app.tag_jobs:celery", "worker",
                "--pool=solo", "--concurrency=1", "-Q", "playlist_tags", "--loglevel=WARNING",
                "--without-mingle", "--without-gossip"], API, root / "celery.log", "celery")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))
