# 数据源探测脚本

先用探测脚本确认两个平台能返回数据。批量抓取、入库和封面缓存见[曲库操作手册](../../docs/CATALOG_IMPORT.md)。在项目根目录的 Windows CMD 运行以下命令。

```cmd
uv sync --project api
call api\.venv\Scripts\activate.bat
python api\scripts\probe_musicbrainz.py --artist "M83" --title "Midnight City"
python api\scripts\probe_netease.py --check-login
```

## 环境准备

### Node.js（仅网易云探针需要）

`probe_netease.py` 通过官方 `@music163/ncm-cli` 客户端访问网易云，因此需要：

- **Node.js 18 或更新版本**（脚本会检查 `node` 是否在 PATH 中）
- 官方 CLI（从**项目根目录**执行）：

```cmd
npm install --prefix api/scripts --no-save --package-lock=false @music163/ncm-cli@0.1.7
```

### 网易云凭证（请自行前往[网易云音乐开放平台](https://developer.music.163.com/st/developer/)获取）

在**项目根目录**的 `.env` 中填写（脚本只读取这两个键，不会写入日志）：

```dotenv
NCM_APP_ID=你的 AppID
NCM_PRIVATE_KEY=你的私钥（PEM 内容）
```

> 私钥不会被打印、不会进入快照、不会作为命令行参数传给子进程——脚本通过 stdin 把配置传给 CLI，并通过 `hashlib.sha256` 只把**指纹**写到本地标记文件，用来判断是否需要重新配置。

### mpv（仅 `--play` 需要）

在github的mpv开发者提供的releases中获取对应设备使用的安装包，将安装包解压到系统固定目录。

| 文件名形式              | 说明                      | 是否推荐 |
| ----------------------- | ------------------------- | -------- |
| `mpv-x86_64-xxxx.7z`    | 普通 Windows 64 位版本    | **推荐** |
| `mpv-x86_64-v3-xxxx.7z` | 支持较新 CPU 指令集的版本 | 可选     |
| `mpv-aarch64-xxxx.7z`   | ARM64 版本                | 不需要   |
| `mpv-dev-xxxx.7z`       | 开发库                    | 不需要   |
| `ffmpeg-xxxx.7z`        | FFmpeg 工具               | 不需要   |

`--play` 会用 mpv 实际播放并校验整曲。二选一：

- 把 `mpv` 加入系统 `PATH`；或
- 在 `.env` 中设置 `MPV_PATH=D:\Program Files\mpv\mpv.exe`（必须是 `mpv.exe` 完整文件路径）。

---

## 各脚本说明

### `probe_export.py` — 共享导出工具

**作用**：被两个探针共用，把搜索结果保存为统一格式的 UTF-8 JSON 快照。

**不直接运行**。

- 导出目录：`api/exports/`
- 默认文件名：`{provider}_{UTC时间戳}.json`，例如 `musicbrainz_20261212T083000_123456Z.json`
- 文件已存在会**报错而不是覆盖**（防止误覆盖历史快照）
- 快照字段：`provider`、`fetched_at`、`query`、`count`、`tracks`，可选 `raw_response`

### `probe_musicbrainz.py` — MusicBrainz 录音搜索

**作用**：调用 MusicBrainz Web Service 的 `recording` 搜索接口，按「歌名 + 可选艺人」检索录音，输出 MBID、时长、ISRC、首批发行信息等。

**运行位置**：`api/`

```cmd
cd api
python scripts/probe_musicbrainz.py --title "Midnight City" --artist M83
python scripts/probe_musicbrainz.py --title "晴天" --raw
```

**参数**：

| 参数         | 默认值            | 说明                                              |
| ------------ | ----------------- | ------------------------------------------------- |
| `--title`    | `"Midnight City"` | 歌名，必填（空字符串会被拒绝）                    |
| `--artist`   | 空                | 可选艺人筛选                                      |
| `--limit`    | `3`               | 1–100                                             |
| `--raw`      | 关闭              | 终端也输出完整响应；**JSON 快照始终包含完整响应** |
| `--output`   | 自动命名          | 指定新的 JSON 路径，若已存在会报错                |
| `--interval` | `3`               | 两次请求最小间隔（秒），1–60                      |
| `--retries`  | `3`               | 临时网络和服务错误最大重试次数，0–5                         |

**特性**：

- 使用本地 SQLite 文件 `api/exports/.musicbrainz.sqlite3` 做**跨进程限速**，多个 shell 同时跑也遵守同一节奏
- 遇到 429、500、502、503、504 以及临时网络错误时按 `Retry-After` 与指数退避重试（5s、10s、20s…），并让下一次请求也等待
- 若服务端要求的等待超过 60 秒，直接报错而不是干等
- User-Agent 中已包含联系邮箱，**请按 MusicBrainz 规范保留可联系信息**；如需替换，改 `USER_AGENT` 常量即可

**退出码**：

- `0` 成功
- `3` MusicBrainz 正常响应但无匹配结果
- 其他（`sys.exit` 字符串）会打印中文错误原因

### `probe_netease.py` — 网易云搜索 / 播放 / 会话管理

**作用**：通过官方 `@music163/ncm-cli` 客户端测试网易云 Open Platform 的搜索与播放链路，并复用本机授权。

**运行位置**：**项目根目录**

```cmd
python api/scripts/probe_netease.py --keyword "深海 刘森"
python api/scripts/probe_netease.py --keyword "深海 刘森" --play 1
python api/scripts/probe_netease.py --keyword "深海 刘森" --play 1 --seconds 8
python api/scripts/probe_netease.py --check-login
python api/scripts/probe_netease.py --login
python api/scripts/probe_netease.py --logout
python api/scripts/probe_netease.py --stop
```

**参数**：

| 参数            | 说明                                                    |
| --------------- | ------------------------------------------------------- |
| `--keyword`     | 搜索关键词，默认 `"Midnight City M83"`                  |
| `--limit`       | 最多展示结果数，1–100，默认 3                           |
| `--output`      | 指定 JSON 快照路径（默认 `api/exports/netease_*.json`） |
| `--login`       | 搜索前检查并复用登录，仅在需要时扫码                    |
| `--play N`      | 用 mpv 播放第 N 条结果（从 1 开始，须 ≤ limit）         |
| `--seconds S`   | 短时测试：播放命令返回 S 秒后停止（需配合 `--play`）    |
| `--check-login` | 只检查能否复用登录，不弹二维码                          |
| `--logout`      | 退出本项目的网易云账号                                  |
| `--stop`        | 停止当前播放                                            |

**行为要点**：

- **会话存放位置**：
  - Windows：`%LOCALAPPDATA%\MusicAgent\ncm-cli\<appId 哈希前 16 位>`
  - Linux/macOS：`$XDG_STATE_HOME/MusicAgent/ncm-cli/<appId 哈希前 16 位>`（缺省为 `~/.local/state/...`）
  - 目录权限 `0o700`，且**不在仓库内**
- 只有首次使用或私钥变更时才重新配置 CLI，否则直接复用
- 快照只保留目录字段（`name`、`id`、`originalId`、`encryptedId`、`album` 白名单字段等），**不会**包含凭证、播放 URL、token
- `--play` 会持续读取播放器 `state`，直到状态变为 `stopped`/`ended`/`idle`，且最远进度与标称时长相符才判定成功；提前停止会报错「无法确认整曲播放」
- `--seconds` 是**短时测试开关**：先播放再等 N 秒停止，不做整曲校验
- 超时保护：等待时间超过「标称时长 + 120 秒」会报错
- 该脚本**不会**构造或访问音频 URL，只依赖官方客户端的播放能力

**退出码**：

- `0` 成功
- `1` `--check-login` 时未登录
- `3` 搜索成功但无结果
- `130` 播放中按 `Ctrl+C` 手动停止

### `test_probes.py` — 离线回归测试

**作用**：在**无网络、无凭证、无后端**的前提下，用 Mock 验证两个探针的核心逻辑不被回归破坏。

**运行位置**：`api/`（与源码同级更方便让 pytest 找到模块）

```cmd
cd api
pytest scripts/test_probes.py -q
```

**覆盖点（便于你知道改哪里会触发测试失败）**：

- MusicBrainz：429/503 重试节奏、跨进程共享冷却、`Retry-After` 解析、超时上限、快照完整性、文件已存在时报错
- 网易云：快照脱敏（不含 `secret`）、会话复用与 `--logout`、`--seconds` 短时停止、**提前停止不算成功**、登录网络异常时不误触发二维码
- 便携播放器：`MPV_PATH` 指向的 mpv 能正确加入 PATH

> 测试通过 `monkeypatch` 替换 `mb.httpx.get`、`ncm.subprocess.run`、`ncm.time` 等，不会发起真实请求。

---

## 导出快照

两个探针把原始采集结果写入 `api/exports/`。跨机器交接请用[离线迁移工具](../../docs/MIGRATION.md)，包括歌词、封面和[模型属性](../../docs/SONG_PROFILES.md)。

```text
api/exports/
├── musicbrainz_20261212T083000_123456Z.json
├── netease_20261212T083100_654321Z.json
└── .musicbrainz.sqlite3     # MusicBrainz 跨进程限速状态
```

快照字段（统一）：

```json
{
  "provider": "musicbrainz | netease",
  "fetched_at": "2026-12-12T08:30:00+00:00",
  "query": { "...": "..." },
  "count": 3,
  "tracks": [ "..." ],
  "raw_response": { "...": "仅 MusicBrainz 提供" }
}
```

---

## ⚠️ 注意事项速查

1. **MusicBrainz 每秒最多 1 次请求**，脚本默认间隔 3 秒更保守；不要用循环并发调用。
2. **网易云部分歌曲仅提供试听**，`--play` 若进度远小于标称时长会明确报错，这是预期行为。
3. **`.env` 不要提交到 Git**；脚本本身不会打印私钥，但请自行确认 `.gitignore` 覆盖了它。
4. **扫码二维码不要转发**；授权会保存在本机目录，换机器需重新 `--login`。
5. **`--output` 指向已存在的文件会报错**，这是刻意的防覆盖设计；如需新快照请换文件名。
6. 修改 `USER_AGENT`（MusicBrainz）时，请保留可联系信息，否则容易被返回 503。
