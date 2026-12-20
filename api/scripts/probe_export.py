"""Shared JSON snapshot format for the two music API probes."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import re

EXPORT_DIR = Path(__file__).resolve().parents[1] / "exports"


def export_json(provider: str, query: dict, tracks: list[dict], output: Path | None,
                *, raw_response: dict | None = None) -> Path:
    now = datetime.now(timezone.utc)
    path = output or EXPORT_DIR / f"{provider}_{now:%Y%m%dT%H%M%S_%fZ}.json"
    payload = {
        "provider": provider,
        "fetched_at": now.isoformat(),
        "query": query,
        "count": len(tracks),
        "tracks": tracks,
    }
    if raw_response is not None:
        payload["raw_response"] = raw_response
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
    except FileExistsError:
        raise RuntimeError(f"导出文件已存在，请换一个文件名或省略 --output。{path}") from None
    except OSError as exc:
        raise RuntimeError(f"写入 JSON 失败。{exc}") from exc
    print(f"已导出 {len(tracks)} 条记录到 {path.resolve()}", file=sys.stderr)
    return path


def album_cover(item):
    """Allow only public NetEase artwork, excluding query strings and playback URLs."""
    for key in ("cover_url", "picUrl", "coverUrl", "coverImgUrl", "albumPicUrl"):
        url = item.get(key)
        if isinstance(url, str) and re.fullmatch(
            r"https?://[a-z0-9.-]+[.]music[.]126[.]net/[^?#]+[.](?:jpe?g|png|webp)", url, re.I
        ):
            return "https://" + url.split("://", 1)[1]
    return None


def public_entity(item):
    return {k: item[k] for k in ("name", "id", "originalId", "encryptedId")
            if isinstance(item.get(k), (str, int))}
