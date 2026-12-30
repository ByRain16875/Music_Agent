# Music Agent API

Run from the repository root in Windows CMD after [database setup](../docs/MUSIC_CATALOG.md).

```cmd
uv sync --project api
call api\.venv\Scripts\activate.bat
python -m uvicorn app.main:app --app-dir api --host 127.0.0.1 --port 8000
```

The music catalog requires PostgreSQL 18 and DATABASE_URL. Run [database setup or offline import](../docs/MIGRATION.md) for SQL scripts 001–014. See [metadata backfill](../docs/METADATA_BACKFILL.md) for enrichment jobs. The accounts schema persists device bindings, snapshots, profile fields and preferences. Comments remain in memory. Electron handles local files. Electron manages NetEase sessions, cloud writes and playback. See [batch collection](../docs/CATALOG_IMPORT.md).

## 网易云账号与本机数据

如果 `POST /api/auth/netease` 返回 503，先检查 PostgreSQL。`/api/health` 只检查 API 进程。使用 Docker Compose 的开发环境可运行 `docker compose up -d postgres`。如果 Windows 上已有位于 `%LOCALAPPDATA%\MusicAgent` 的便携版 PostgreSQL 18，请用下面的 PowerShell 命令启动原实例，避免同时启动两个占用 5432 端口的数据库。

```powershell
$root = Join-Path $env:LOCALAPPDATA 'MusicAgent'
& "$root\pgsql\bin\pg_ctl.exe" -D "$root\pgdata18" status
if ($LASTEXITCODE -eq 3) {
    & "$root\pgsql\bin\pg_ctl.exe" -D "$root\pgdata18" -l "$root\postgres.log" -w start
}
```

服务启动后在登录页点击 **重试**。若仍提示缺少数据库表或字段，确认 `DATABASE_URL` 指向原库，再按下方「歌单分析」中的步骤执行建表脚本。

- Electron 在网易云扫码确认或恢复已绑定身份后调用 `POST /api/auth/netease`。请求仅支持回环地址，需提供 `X-Music-Desktop` 值 `1`，Bearer 使用每个网易云账号独立的 32 字节随机设备密钥的十六进制表示。请求体包含 `id`、`name` 及可选的 `bio` 和 `avatar`，响应包含 `owner` 和 `token`。
- 本机 API 将设备密钥摘要与 UID 绑定，不能凭公开 UID 访问已有账号的缓存。网易云凭据只在桌面端使用。资料变化时由 Electron 使用同一设备密钥调用 `PUT /api/auth/netease/profile` 更新绑定记录。此协议依赖本机 Electron 核验平台身份，不适合部署成公网认证服务。保持 API 监听 127.0.0.1。
- 业务接口使用 `Authorization: Bearer <token>`。`GET /api/profile` 返回本机身份、网易云 UID 与资料。`POST /api/auth/logout` 撤销指定会话。旧版工作区和密码账号入口已移除。
- 桌面端通过 POST /api/library/platform-tracks 提交平台曲目，需要本机请求和 X-Music-Desktop 请求头，值为 1。provider 取 netease、qq 或 kugou，songs 每页最多 100 首。接口按输入顺序返回 Track 数组，平台登录凭证留在 Electron。
- `POST /api/library/resolve` 按传入的 `track_ids` 读取可访问的曲目。`GET /api/library/netease?account=数字账号` 仅读取目录，访问歌单时通过 `GET /api/library/netease/{id}?account=数字账号` 读取单张快照。未访问过时返回 null。
- `PUT /api/library/netease` 只接受目录版本、已知曲数和账号都匹配的单个快照。`PUT /api/library/netease/index` 在歌单目录读取完成后更新目录元数据并隐藏已删除的条目，保留上次完整曲目。两者都要求本机桌面请求头，只写入 PostgreSQL。实际的网易云操作由桌面端确认后发出。
- 用户的喜欢、歌单编辑、听歌记录由桌面端直接访问网易云。队列仅接受含网易云 ID 的曲目。
- `DELETE /api/account/data` 清除本人在 API 保存的队列、快照、平台歌曲缓存、歌曲画像、后台任务和内存评论。保留账号、资料和设置。此操作不修改网易云数据和设备上的本地文件。

## 音乐画像

运行 `api/migration/init_db.py` 升级至 [014](sql/014_playlist_analysis.sql)。旧版本只保存逐曲分析结果，迁移仅在首次执行时恢复当前快照中每首歌都能匹配本账号歌曲画像的歌单。旧数据无法区分逐张分析和曲目恰好全部重合的情况。

- 歌单分析成功后保存本次解析出的网易云歌曲 ID。写入时核对用户、账号、版本与快照时间，歌单版本或曲目变化会清除完成标记。分析完成按本地报告生成计算，付费补全始终可选。
- 已登录的桌面端调用 `GET /api/profile/music` 读取[音乐画像](app/music_portrait.py)。接口汇总当前目录中的我喜欢、自建和收藏歌单。待分析条目只提供目录信息，已知空歌单单独计数。离线时以最近同步的目录为准。
- 每张已分析歌单汇总曲风、情绪、语种、器乐与艺人。总画像按网易云歌曲 ID 去重，分别统计歌曲数和覆盖的歌单数。每首歌可以有多个标签。优先采用本地分析和百科结果，缺失字段使用已获得的模型标签。画像只在本机汇总，不读取音频、调用模型或自动分析其他歌单。

## 智能歌曲推荐

使用已有的迁移 013 和下文的模型配置。四个接口都需要已登录的桌面会话与 `X-Music-Desktop: 1`。[推荐模块](app/recommendations.py)在 API 内执行，实时对话无需等待 Celery。

1. `GET /api/ai/recommendations` 返回模型可用配置、服务商、模型名和配置提示。配置完整时桌面端提供 **AI 推荐**，用户可切换到 **本地匹配**。进入页面不调用模型。
2. `POST /api/ai/recommendations/plan` 接收需求、最近四轮对话、数量、模式、喜欢和最近播放的歌曲 ID、已推荐 ID。在线模式先提取目标情绪、曲风、语种、指定歌手和排除项。在本人缓存的网易云曲目中检索，参考已分析的歌曲画像、平台标签与偏好，排除最近推荐的 120 个 ID 和可识别的重复版本。返回至多 40 个候选和其中至多 10 个未缓存百科的 ID。
3. Electron 用当前账号串行查询网易云百科，连续失败三次停止，用户也可提前跳过。`PUT /api/ai/recommendations/wiki` 校验归属后将有效字段合并到缓存，不写入歌单或变更画像任务。
4. `POST /api/ai/recommendations` 在原请求上附加 `ids`、`intent`。LangGraph 重新核对账号下的曲目，结合百科、曲库资料和已有标签进行排序。在线选曲仅接受候选序号，过滤越界和重复项，返回曲目卡片、标签来源和推荐理由。默认 6 首，支持 1–12 首，匹配不足时可能少于请求数量。新账号可先打开网易云歌单或在探索里搜索歌曲。

在线模式每轮最多两次模型请求，可能计费。发送需求、最近四轮问答与推荐歌名、候选的歌名、歌手、专辑、标签及来源。账号标识、喜欢和最近播放列表仅在本机处理。模型不可用时显示提示并使用本地规则。停止操作可取消后续请求，已发出的模型调用仍可能计费。界面按账号在内存中保存对话，点击 **新对话** 可清空。测试见[推荐测试](scripts/test_recommendations.py)。

## 歌单分析

在项目根目录更新依赖并将数据库迁移至 [014](sql/014_playlist_analysis.sql)。确认 `DATABASE_URL` 指向本机目标库，PostgreSQL 已就绪。

```powershell
uv sync --project api
.\api\.venv\Scripts\python.exe api\migration\init_db.py
```

重启 API 和桌面端。旧快照可离线读取，下次联网访问该歌单时补齐元数据。点击顶部 **AI 音乐助手**，在右上角点击 **分析歌单**，也可在歌单页直接分析。例如先问“有哪些粤语歌”，再问“其中哪些适合放松”。点击标签筛选歌曲，输入“第 3 首是什么风格”查看具体依据。

- `POST /api/ai/playlists/{list_id}/chat?version=目录版本` 要求当前登录会话及本机桌面请求头。请求体包含 `message`、可选 `mode` 和最近四轮 `history`，每轮包含 `question` 和 `answer`。只读取当前账号已打开的完整网易云歌单快照，返回 `report`、`songs`、`answer`、`online` 及 `model`。歌单不可用返回 404，快照不完整、版本不符或空歌单返回 409。原 `/api/ai/chat` 保留关键词检索。
- 默认 `local` 由 LangGraph 组织曲库查询、规则标注、统计和问答。录音资料仅使用已确认的关联。专辑资料、曲名线索和模型结果均标注推测，缺失项保留未知。语种、器乐、曲风、情绪和版本按曲位统计，重复歌曲保留，多标签分别计数。报告显示有标签的曲目数及总数，不读取音频或歌词正文，也不改写网易云歌单。

- 每次新分析自动通过 `GET /api/ai/playlists/{list_id}/wiki?version=目录版本` 获取去重 ID。优先查询未缓存歌曲，再刷新其余歌曲。Electron 串行读取基础信息中的语种、曲风和明确提供的情绪，每批最多 20 首，通过同一地址的 PUT 写入个人缓存。可随时停止并使用已有资料。连续失败 3 次自动停止。查看运行中的任务或普通追问不重复查询。
- 画像按账号、平台与歌曲 ID 存储。每个维度保存来源、依据、可信度和版本，本地维度共用规则更新时间，模型维度单独记录时间。首次打开和普通本地追问不调用模型。统计按曲位计算，任务进度按去重歌曲计算。

### 启动后台补全

本地分析和百科查询不依赖队列。使用模型补全时，Windows 在项目根目录运行下列 PowerShell 命令。API 与工作进程应使用相同的 `DATABASE_URL`、`REDIS_URL` 和模型配置。

```powershell
Set-Location api
.\.venv\Scripts\python.exe -m scripts.start_tag_services
.\.venv\Scripts\python.exe -m scripts.start_tag_services --check
```

启动器复用可用进程。首次在默认本机地址缺少 Redis 时，会下载并校验 [Windows 社区版 8.12.2](https://github.com/redis-windows/redis-windows/releases/tag/8.12.2)，仅绑定 `127.0.0.1:6379`。日志位于 `%LOCALAPPDATA%\MusicAgent` 下的 `redis.log` 和 `celery.log`。日后运行桌面端 `npm run dev` 会尝试启动已安装的组件。脚本不注册系统服务。详情见 [当前问题和排查方法](../CURRENT_ISSUES.md)。

`GET /api/ai/queue` 返回 `redis` 和 `celery` 的就绪状态，需要桌面请求头和有效会话。Redis 使用 `REDIS_URL`，默认 `redis://127.0.0.1:6379/0`。工作进程的心跳有效期为 15 秒。可用 `--check` 单独检查，成功时两项均为 True。

使用 Docker 时也可以在项目根目录启动 Compose 中的 Redis，再在本机以前台方式运行 Celery。确保 6379 端口空闲。

```powershell
docker compose up -d redis
Set-Location api
.\.venv\Scripts\python.exe -m celery -A app.tag_jobs:celery worker --pool=solo --concurrency=1 -Q playlist_tags --loglevel=INFO
```

- `GET /api/ai/playlists/{list_id}/job?version=目录版本` 返回当前快照的最近任务。向相同地址 POST 时可用 `{"action":"start","budget":5}`。操作包括 `start`、`pause`、`resume`、`retry_failed`、`retry_unknown`。均要求有效会话和桌面请求头。Redis 队列只传任务编号。
- 每批最多 20 首，面板默认预算按待处理歌曲数向上取整。每个任务最多 5000 次标注调用，重试也计入。暂停会等当前请求结束，恢复先使用剩余预算，耗尽后继续会追加所填预算。关闭面板后已授权批次继续执行。如果调用数长期为零，请检查工作进程是否在监听 `playlist_tags` 队列。
- 限流、超时和无效行最多自动重试两次，依次等待 2 秒和 4 秒。有效的空标签记为无法确定。失败与无法确定均可单独重试。服务未返回用量时不估算 tokens。进程异常导致调用结果不明时，过期的领取记录按失败处理，以便手动核对后重试。

### 使用第三方 Base URL

歌单助手支持兼容 OpenAI Chat Completions 的服务。可按下方示例填写项目根目录的 `.env` 文件。

```dotenv
OPENAI_BASE_URL=https://api.example.com/v1
OPENAI_API_KEY=替换为第三方网站提供的密钥
OPENAI_MODEL=替换为该网站提供的模型ID
```

保存后重新打开歌单分析面板，核对服务域名和模型名，再设置调用预算并点 **用模型补全**。后端每次分析都会读取配置，进程环境变量优先于文件。建议使用 HTTPS，密钥只填写在服务端。模型需能按提示返回 JSON 对象。请求使用 Bearer 鉴权和非流式 `POST`，响应从 `choices[0].message.content` 读取。

| 填写的 Base URL | 最终请求路径 |
|---|---|
| `https://api.example.com` | `/v1/chat/completions` |
| `https://api.example.com/v1/` | `/v1/chat/completions` |
| `https://api.example.com/proxy/v1` | `/proxy/v1/chat/completions` |
| `https://api.example.com/v1/chat/completions` | `/v1/chat/completions` |

- 设置 `OPENAI_BASE_URL` 后只使用该地址配套的 `OPENAI_API_KEY` 和 `OPENAI_MODEL`。配置不完整时使用本地分析，不会把 TokenHub 密钥发给第三方。留空时沿用 `TOKENHUB_API_KEY`、`TOKENHUB_MODEL` 和 `TOKENHUB_REGION`。离线标注脚本仍使用独立的 TokenHub 配置。
- 标签补全和在线提问分别开启，都可能产生费用。只有显式提交补全任务才会启动标注。旧客户端的 `enhance` 仅返回本地分析。`online` 只请求解读，每次提问单独调用，不消耗补全预算。切换歌单后仍可读取同账号已保存的「模型推测」。
- 模型标注只传曲名、艺人、专辑、批次内序号、待补维度和高可信标签。解读使用当前问题、最近四轮对话、本地回答、统计及最多 18 首示例，不附带账号标识、平台会话、音频或歌词。请勿在问题里输入敏感信息。切换歌单或关闭面板会清除当前对话。

## 歌手与专辑

- `GET /api/directory?q=TWICE` 返回最多 12 个匹配的歌手和专辑。歌曲列表仍由 `GET /api/search` 分页提供，支持艺人别名和发行名。
- `GET /api/directory/artist/{id}` 和 `GET /api/directory/album/{id}` 返回 `item`、`related` 和 `tracks`。参数为站内艺人或发行版 UUID。详情包含所有本地曲目，包括暂不可播放的歌曲。
- 歌曲的 `artists[]` 保留各署名的 ID、显示名和连接词。`release_id` 指向专辑，专辑曲目另有 `slot_id`、`disc` 和 `position`，云端操作使用对应的网易云歌曲 ID。

## 播放栏与歌词

- `GET|PUT /api/playback/queue` 读取或保存有序歌曲 UUID。桌面端按账号在本机保存当前歌曲、进度、音量与播放模式。
- `POST /api/lyrics/parse` 需本机桌面请求头，接收 `lrc`、`tlyric`、`romalrc`，返回 `lines`。每行含毫秒时间 `ms`、原文 `text`，可选译文 `translation` 和音译 `romanization`。无时间戳时显示全文。
- 详见[本地与在线播放](../docs/PLAYBACK.md)。独立的[批量预热](../docs/CATALOG_IMPORT.md#歌词批量缓存)仍使用曲库中的歌词表。

## Core resources

- `GET /api/search`
- `GET /api/tracks`, `/api/tracks/{id}`
- `GET /api/tracks/{id}/metadata` returns recording aliases, credits, direct genres, first release and ListenBrainz statistics. Requires a bound desktop session and a local recording UUID. Unknown recordings return 404.
- `GET /api/directory/{kind}/{key}` includes `info` for artists and albums. See [metadata sources and matching](../docs/METADATA_BACKFILL.md#客户端展示). Both metadata lookups require migration 005.
- `GET|PUT /api/playback/queue`
- `GET|POST /api/tracks/{id}/comments`, comment like/report routes
- `POST /api/ai/chat`
- `GET /api/profile`, `GET|PATCH /api/settings`
- `GET /api/account/export`, `DELETE /api/account/data`

Interactive OpenAPI documentation is available at `/docs` when the server is running.

## PostgreSQL 18 music catalog

See [database setup](../docs/MUSIC_CATALOG.md) and [collection, ranking, import and cache warmup](../docs/CATALOG_IMPORT.md). The desktop client loads cover thumbnails from `GET /api/covers/{key}`.
