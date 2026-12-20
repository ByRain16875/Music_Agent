"""Search MusicBrainz recordings without authentication or a running backend.

From api/ with the development dependencies installed:
    python scripts/probe_musicbrainz.py --title "Midnight City" --artist M83
    python scripts/probe_musicbrainz.py --title "晴天" --raw

Search results and the full response are saved as UTF-8 JSON in api/exports.
"""

import argparse
from contextlib import closing
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import sqlite3
import sys
import time

import httpx

if __package__:
    from .probe_export import EXPORT_DIR, export_json
else:
    from probe_export import EXPORT_DIR, export_json

BASE = "https://musicbrainz.org/ws/2/"
URL = BASE + "recording/"
USER_AGENT = "MusicAgent/0.1.0 (3210929616@qq.com)"


def phrase(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def retry_after(value: str) -> float:
    if value.isdecimal():
        return float(value)
    try:
        return max(0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def request(params: dict, interval: float, retries: int, url: str = URL) -> httpx.Response:
    # Serialize requests across shells. Only a timestamp lives in this local file.
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(EXPORT_DIR / ".musicbrainz.sqlite3", timeout=90)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS throttle (id INTEGER PRIMARY KEY, ready_at REAL)")
        for attempt in range(retries + 1):
            with db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT ready_at FROM throttle WHERE id=1").fetchone()
                wait = row[0] - time.time() if row else 0
                if wait > 60:
                    raise RuntimeError(f"MusicBrainz 要求延迟访问，请在 {wait:.0f} 秒后重试")
                if wait > 0:
                    print(f"MusicBrainz 等待 {wait:.1f} 秒后请求…", file=sys.stderr)
                    time.sleep(wait)
                failure = None
                try:
                    response = httpx.get(
                        url, params=params, timeout=httpx.Timeout(30, connect=10),
                        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                    )
                except httpx.RequestError as exc:
                    failure = exc
                    transient = isinstance(exc, (httpx.TimeoutException, httpx.NetworkError,
                                                  httpx.RemoteProtocolError))
                    reason = type(exc).__name__
                    server_wait = 0
                else:
                    transient = response.status_code in (429, 500, 502, 503, 504)
                    reason = f"HTTP {response.status_code}"
                    server_wait = retry_after(response.headers.get("Retry-After", ""))
                    if transient and server_wait:
                        reason += f" (Retry-After {server_wait:.0f}s)"
                delay = max(interval, server_wait, min(60, 5 * 2**attempt)) if transient else interval
                db.execute("REPLACE INTO throttle VALUES (1, ?)", (time.time() + delay,))
            if not transient or attempt == retries or delay > 60:
                if transient:
                    print(f"MusicBrainz {reason}，请至少等待 {delay:.0f} 秒再试", file=sys.stderr)
                if failure is not None:
                    raise failure
                return response
            print(f"MusicBrainz {reason}，准备第 {attempt + 1}/{retries} 次重试", file=sys.stderr)


def expression(title, artist):
    query = f"recording:{phrase(title)}" if title else ""
    if artist:
        query += (" AND " if title else "") + f"artist:{phrase(artist)}"
    return query


def search(title: str, artist: str, limit: int, interval: float = 3, retries: int = 3, offset: int = 0) -> dict:
    query = expression(title, artist)
    return search_query(query, limit, offset, interval, retries)


def search_query(query, limit, offset, interval, retries=3):
    response = request({"query": query, "fmt": "json", "limit": limit, "offset": offset}, interval, retries)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("recordings"), list):
        raise ValueError("响应缺少 recordings 数组")
    return data


def summary(recording: dict) -> dict:
    if not isinstance(recording, dict) or not recording.get("id") or not recording.get("title"):
        raise ValueError("录音缺少 MBID 或标题")
    return {
        "recording_mbid": recording["id"],
        "title": recording["title"],
        "artists": [
            {"name": credit.get("name"), "mbid": credit["artist"].get("id")}
            for credit in recording.get("artist-credit", []) if "artist" in credit
        ],
        "duration_ms": recording.get("length"),
        "isrcs": recording.get("isrcs", []),
        "first_release_date": recording.get("first-release-date"),
        "release_examples": [
            {"mbid": r.get("id"), "title": r.get("title"), "country": r.get("country")}
            for r in recording.get("releases", [])[:3]
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="测试 MusicBrainz 录音搜索，默认使用 demo 的 Midnight City")
    parser.add_argument("--title", default="Midnight City", type=str.strip)
    parser.add_argument("--artist", default="", type=str.strip, help="可选的艺人筛选")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--raw", action="store_true", help="终端显示完整响应，JSON 文件始终包含完整响应")
    parser.add_argument("--output", type=Path, help="指定新 JSON 文件路径，默认在 api/exports 自动命名")
    parser.add_argument("--interval", type=float, default=3, help="两次请求间隔秒数，默认 3")
    parser.add_argument("--retries", type=int, default=3, help="临时错误最大重试次数，默认 3")
    args = parser.parse_args()
    if not args.title or not 1 <= args.limit <= 100:
        parser.error("歌名不能为空，limit 取 1–100")
    if not 1 <= args.interval <= 60 or not 0 <= args.retries <= 5:
        parser.error("interval 取 1–60 秒，retries 取 0–5")

    try:
        data = search(args.title, args.artist, args.limit, args.interval, args.retries)
        records = [summary(item) for item in data["recordings"]]
        query = {"title": args.title, "artist": args.artist, "limit": args.limit}
        export_json("musicbrainz", query, records, args.output, raw_response=data)
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (sqlite3.Error, OSError) as exc:
        sys.exit(f"无法访问 MusicBrainz 限速文件。{exc}")
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        hint = "可能遇到限流或服务繁忙，请稍后重试" if status in (429, 503) else "请检查查询和访问限制"
        sys.exit(f"MusicBrainz HTTP {status}，{hint}")
    except httpx.RequestError as exc:
        sys.exit(f"MusicBrainz 连接失败，请检查网络、DNS、代理或超时设置。{exc}")
    except (ValueError, TypeError, AttributeError) as exc:
        sys.exit(f"MusicBrainz 返回格式异常。{exc}")

    print(json.dumps(data if args.raw else records, ensure_ascii=False, indent=2))
    if not records:
        print("MusicBrainz 已响应，但没有匹配录音。请尝试其他歌名或去掉艺人筛选。", file=sys.stderr)
        return 3
    print(f"MusicBrainz 搜索成功，取得 {len(records)} 条录音。", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
