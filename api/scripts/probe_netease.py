"""Probe NetEase Open Platform through its official @music163/ncm-cli client.

From the project root, set NCM_APP_ID and NCM_PRIVATE_KEY in .env, then run:
    npm install --prefix api/scripts --no-save --package-lock=false @music163/ncm-cli@0.1.7
    python api/scripts/probe_netease.py --keyword "深海 刘森" --play 1
    python api/scripts/probe_netease.py --check-login
    python api/scripts/probe_netease.py --logout

The CLI keeps its own per-user session. Use --seconds 8 for a short test.
This tests the official client, not direct access to an audio URL.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from dotenv import dotenv_values

if __package__:
    from .probe_export import album_cover, export_json, public_entity
else:
    from probe_export import album_cover, export_json, public_entity

HERE = Path(__file__).resolve().parent
ENV_FILE = HERE.parents[1] / ".env"
INSTALL = "npm install --prefix api/scripts --no-save --package-lock=false @music163/ncm-cli@0.1.7"

# Pass config values through stdin, never the OS command line. Let the official
# client handle configuration, signatures, QR login and player selection.
CONFIG_RUNNER = """
const value = require('node:fs').readFileSync(0, 'utf8');
const key = process.argv.pop();
process.argv.push('config', 'set', key, value);
import(require('node:url').pathToFileURL(process.argv[1]).href);
"""


def cli_path() -> Path:
    if not shutil.which("node"):
        raise RuntimeError("需要 Node.js 18 或更新版本")
    roots = [HERE]
    installed = shutil.which("ncm-cli")
    if installed:
        if os.name != "nt":
            return Path(installed).resolve()
        roots.append(Path(installed).parent)
    for root in roots:
        package = root / "node_modules" / "@music163" / "ncm-cli"
        manifest = package / "package.json"
        if manifest.is_file():
            binary = json.loads(manifest.read_text(encoding="utf-8"))["bin"]
            entry = package / (binary if isinstance(binary, str) else binary["ncm-cli"])
            if entry.is_file():
                return entry
    raise RuntimeError(f"缺少官方 ncm-cli，请在项目根目录运行\n{INSTALL}")


def credentials(values: dict) -> dict[str, str]:
    config = {}
    for field, name in (("appId", "NCM_APP_ID"), ("privateKey", "NCM_PRIVATE_KEY")):
        value = (os.getenv(name) or values.get(name) or "").strip()
        if not value:
            raise RuntimeError("请在项目 .env 配置 NCM_APP_ID 和 NCM_PRIVATE_KEY，再检查授权")
        config[field] = value
    return config


def player_path(values: dict) -> str:
    configured = (os.getenv("MPV_PATH") or values.get("MPV_PATH") or "").strip()
    path = os.environ.get("PATH", "")
    if configured:
        mpv = Path(configured).expanduser().resolve()
        if not mpv.is_file() or mpv.name.lower() not in ("mpv.exe", "mpv"):
            raise RuntimeError("MPV_PATH 应填写 mpv.exe 的完整文件路径")
        path = str(mpv.parent) + os.pathsep + path
    if not shutil.which("mpv", path=path):
        raise RuntimeError("播放需要 mpv，请设置 MPV_PATH 或将 mpv 加入 PATH")
    return path


def profile_dir(app_id: str) -> Path:
    """Keep the CLI's device and refresh token together, outside the repository."""
    override = os.getenv("NCM_PROFILE_ROOT") or dotenv_values(ENV_FILE).get("NCM_PROFILE_ROOT")
    if override:
        base = Path(override).expanduser()
        if not base.is_absolute():
            raise RuntimeError("NCM_PROFILE_ROOT 请使用本机用户私有目录的绝对路径")
    elif os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "MusicAgent" / "ncm-cli" / hashlib.sha256(app_id.encode()).hexdigest()[:16]


class LoginRequired(RuntimeError):
    pass


class CommandUnavailable(RuntimeError):
    pass


def check_error(output: str, stage: str, failed: bool = False) -> None:
    # Don't echo raw CLI output: it may contain tokens, signed URLs or keys.
    if failed and "unknown command" in output.lower():
        raise CommandUnavailable(f"{stage}命令不可用，请检查当前应用的命令权限与 CLI 版本")
    if re.search(r"超限|限流|too many requests", output, re.I):
        raise RuntimeError(f"{stage}失败，网易云请求额度或频率受限")
    if re.search(r"ENOTFOUND|EAI_AGAIN|ETIMEDOUT|ECONN|fetch failed", output, re.I):
        raise RuntimeError(f"{stage}网络异常，请检查 DNS、代理或网络连接")
    if re.search(r"签名失败|验签失败|签名错误|invalid (private key|signature)", output, re.I):
        raise RuntimeError(f"{stage}签名失败，请核对 appId、privateKey 及私钥格式")
    if re.search(r"未登录|请先登录|登录.*(?:过期|失效)|重新登录|未授权|not logged in|unauthorized", output, re.I):
        raise LoginRequired(f"{stage}需要用户授权，请使用 --login 扫码登录")
    if failed or re.search(r"^(?:Error:|错误[：:]|播放失败)", output, re.M | re.I):
        raise RuntimeError(f"{stage}失败，请检查凭证、接口权限、登录状态和 CLI 版本")


def response_json(output: str, stage: str):
    """Skip CLI banners and handle business errors even if the process exited 0."""
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    decoder = json.JSONDecoder()
    for start in re.finditer(r"(?m)^\s*[\[{]", output):
        try:
            data, _ = decoder.raw_decode(output[start.start():].lstrip())
        except ValueError:
            continue
        if isinstance(data, dict):
            code = data.get("code")
            if data.get("success") is False or (code is not None and str(code) not in {"0", "200"}):
                check_error(json.dumps(data, ensure_ascii=False), stage, True)
        return data
    check_error(output, stage)


class SongResponseError(RuntimeError):
    """A search response cannot be safely marked as a completed search."""


def songs_from(data) -> list[dict]:
    """Walk result envelopes, but never treat nested artist IDs as song IDs."""
    page = data.get("data", data) if isinstance(data, dict) else None
    if isinstance(page, dict) and "records" in page:
        records = page["records"]
        if records is None and str(page.get("total")) == "0":
            return []
        if not isinstance(records, list):
            raise SongResponseError("网易云搜索返回的 records 不是数组")
        if any(not isinstance(row, dict) or not row.get("originalId")
               or not (row.get("name") or row.get("songName")) for row in records):
            raise SongResponseError("网易云搜索 records 中存在缺少歌曲 ID 或歌名的条目")
        data = records
    if data == []:
        return []
    stack = [data]
    songs = []
    empty = False
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(reversed(item))
        elif isinstance(item, dict):
            if "originalId" in item and ("name" in item or "songName" in item):
                artists = [public_entity(a) for a in item.get("artists") or [] if isinstance(a, dict)]
                album = item.get("album") if isinstance(item.get("album"), dict) else {}
                cover = album_cover(album) or album_cover(item)
                album = public_entity(album)
                if cover:
                    album["cover_url"] = cover
                songs.append({
                    "title": item.get("name") or item.get("songName"),
                    "originalId": str(item["originalId"]),
                    "encryptedId": item.get("encryptedId") or item.get("id"),
                    "visible": item.get("visible"),
                    "duration_ms": item.get("duration"),
                    "artists": [a.get("name") for a in artists],
                    "artist_credits": artists,
                    "album": album or None,
                    "isrc": item.get("isrc"),
                })
            else:
                empty |= any(item.get(k) == [] for k in ("songs", "data", "list", "result", "songList"))
                stack.extend(reversed(list(item.values())))
    if not songs and not empty:
        raise SongResponseError("无法识别网易云歌曲列表，请检查 ncm-cli 搜索响应格式")
    return songs


def logged_in(run) -> bool:
    try:
        result = run("检查登录", "login", "--check", "--output", "json")
    except LoginRequired:
        return False
    if not isinstance(result, dict) or result.get("success") is not True:
        raise RuntimeError("无法确认网易云登录状态，请检查网络和 CLI 版本")
    return True


def wait_for_track(run, song: dict) -> None:
    """Observe the player. A successful play command alone doesn't prove completion."""
    duration = float(song.get("duration_ms") or 0) / 1000
    start = time.monotonic()
    last_update = start
    furthest = 0.0
    previous = None
    stopped = 0
    print(f"正在测试《{song['title']}》，标称时长 {duration:.1f} 秒。Ctrl+C 可停止。", file=sys.stderr)
    while True:
        time.sleep(2)
        result = run("查询播放进度", "state", "--output", "json")
        state = result.get("state") if isinstance(result, dict) else None
        if not isinstance(state, dict) or not state.get("status"):
            raise RuntimeError("CLI 未返回播放状态，无法确认是否播完。未发送停止命令。")
        status = str(state["status"]).lower()
        position = float(state.get("position") or 0)
        now = time.monotonic()
        if status != previous or now - last_update >= 15:
            print(f"播放器 {status}，进度 {position:.1f} 秒，已等待 {now - start:.1f} 秒", file=sys.stderr)
            last_update = now
        previous = status
        furthest = max(furthest, position)
        if status in ("stopped", "ended", "idle"):
            stopped += 1
            if stopped >= 2 and (furthest or now - start >= 20):
                if duration and 0 < furthest and abs(duration - furthest) <= min(6, duration * 0.1):
                    print(f"播放结束，最后观测进度 {furthest:.1f}/{duration:.1f} 秒，与整曲时长相符。", file=sys.stderr)
                    return
                raise RuntimeError(
                    f"播放器已停止，最远进度 {furthest:.1f} 秒，无法确认整曲播放。"
                    "请检查是否仅提供试听、网络中断或播放器异常。"
                )
        else:
            stopped = 0
        if now - start > (duration or 3600) + 120:
            raise RuntimeError("等待播放结束超时，未发送停止命令。可使用 --stop 手动停止。")


def client(*, playback=False, user=None):
    values = dotenv_values(ENV_FILE, encoding="utf-8-sig", interpolate=False)
    config = credentials(values)
    entry = cli_path()
    directory = profile_dir(config["appId"])
    if user is not None:
        directory = directory / "desktop" / hashlib.sha256(str(user).encode()).hexdigest()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = os.environ.copy()
    if playback:
        env["PATH"] = player_path(values)
    for name in ("NCM_APP_ID", "NCM_PRIVATE_KEY"):
        env.pop(name, None)
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME"):
        env[name] = str(directory)

    def run(stage: str, *command: str, value: str | None = None):
        cmd = ["node", entry, *command]
        if value is not None:
            cmd = ["node", "-e", CONFIG_RUNNER, entry, *command]
        interactive = stage == "登录"
        result = subprocess.run(
            cmd, cwd=directory, env=env, input=value, capture_output=not interactive,
            encoding="utf-8", errors="replace", timeout=180 if interactive else 30,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" and not interactive else 0,
        )
        output = result.stdout or ""
        if result.returncode or not output.strip():
            check_error(output + (result.stderr or ""), stage, bool(result.returncode))
        return response_json(output, stage)

    # Reconfigure only on first use or key rotation, not at every launch.
    marker = directory / ".configured"
    fingerprint = hashlib.sha256(config["privateKey"].encode()).hexdigest()
    if not marker.is_file() or marker.read_text(encoding="ascii") != fingerprint:
        for key, value in config.items():
            run("配置", key, value=value)
        marker.write_text(fingerprint, encoding="ascii")
    return run


def probe(args) -> int:
    run = client(playback=args.play or args.stop)
    if args.logout:
        run("退出登录", "logout")
        print("已退出此脚本使用的网易云账号。", file=sys.stderr)
        return 0
    if args.stop:
        run("停止播放", "stop")
        return 0
    if args.check_login:
        active = logged_in(run)
        print("已登录，可复用授权。" if active else "未登录，请使用 --login 或 --play 进行授权。")
        return 0 if active else 1
    if args.play:
        run("播放器配置", "player", value="mpv")
    if args.login or args.play:
        if logged_in(run):
            print("已复用网易云登录状态。", file=sys.stderr)
        else:
            print("请用网易云音乐 App 扫码。授权会保存在本机，请勿转发二维码。", file=sys.stderr)
            run("登录", "login")
            if not logged_in(run):
                raise RuntimeError("尚未完成网易云授权，请重新扫码")

    data = run("搜索", "search", "song", "--keyword", args.keyword,
               "--userInput", f"搜索歌曲 {args.keyword}")
    songs = songs_from(data)[:args.limit]
    export_json("netease", {"keyword": args.keyword, "limit": args.limit}, songs, args.output)
    print(json.dumps(songs, ensure_ascii=False, indent=2), flush=True)
    if not songs:
        print("网易云已响应，未找到匹配歌曲。", file=sys.stderr)
        return 3
    print(f"网易云取得 {len(songs)} 条歌曲。", file=sys.stderr)
    if args.play:
        if args.play > len(songs):
            raise RuntimeError("播放序号超出本次返回的歌曲数量")
        song = songs[args.play - 1]
        if song["visible"] in (False, "false", "0"):
            raise RuntimeError("该歌曲标记为不可播放，请选择其他结果")
        encrypted = str(song["encryptedId"])
        if not re.fullmatch(r"[a-fA-F0-9]{32}", encrypted) or not song["originalId"].isdigit():
            raise RuntimeError("缺少有效的歌曲 ID，跳过播放")
        try:
            run("播放", "play", "--song", "--encrypted-id", encrypted,
                "--original-id", song["originalId"])
            if args.seconds:
                print(f"短时测试，{args.seconds} 秒后停止。", file=sys.stderr)
                time.sleep(args.seconds)
                run("停止播放", "stop")
            else:
                wait_for_track(run, song)
        except KeyboardInterrupt:
            run("停止播放", "stop")
            print("已手动停止播放。", file=sys.stderr)
            return 130
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="测试网易云搜索与整曲播放，复用本机授权")
    parser.add_argument("--keyword", default="Midnight City M83", type=str.strip)
    parser.add_argument("--limit", type=int, default=3, help="最多展示的结果数")
    parser.add_argument("--output", type=Path, help="指定新 JSON 文件路径，默认在 api/exports 自动命名")
    parser.add_argument("--login", action="store_true", help="搜索前检查并复用登录，仅在需要时扫码")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--play", type=int, metavar="N", help="用 mpv 整曲播放第 N 条，序号从 1 开始")
    action.add_argument("--check-login", action="store_true", help="仅检查并尝试续期，不弹出扫码")
    action.add_argument("--logout", action="store_true", help="退出本项目的网易云账号")
    action.add_argument("--stop", action="store_true", help="停止当前播放")
    parser.add_argument("--seconds", type=int, help="仅用于短时测试，指定播放命令返回多少秒后停止")
    args = parser.parse_args()
    if args.seconds is not None and (not args.play or args.seconds <= 0):
        parser.error("--seconds 需要配合 --play，且必须大于 0")
    if not args.keyword or not 1 <= args.limit <= 100 or (
        args.play is not None and not 1 <= args.play <= args.limit
    ):
        parser.error("关键词不能为空，limit 取 1–100，播放序号应在 1 和 limit 之间")
    try:
        return probe(args)
    except subprocess.TimeoutExpired:
        sys.exit("网易云 CLI 超时，请检查网络连接或重新扫码")
    except RuntimeError as exc:
        sys.exit(str(exc))
    except PermissionError:
        sys.exit("无法访问网易云登录目录，请在完成授权的 Windows 用户终端下运行")
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit("网易云测试失败，请检查 .env 编码、CLI 安装和返回格式")


if __name__ == "__main__":
    sys.exit(main())
