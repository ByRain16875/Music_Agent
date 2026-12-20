# Music Agent API

Run from the repository root in Windows CMD after [database setup](../docs/MUSIC_CATALOG.md).

```cmd
uv sync --project api
call api\.venv\Scripts\activate.bat
python -m uvicorn app.main:app --app-dir api --host 127.0.0.1 --port 8000
```

The music catalog requires PostgreSQL 18 and DATABASE_URL. Run [database setup or offline import](../docs/MIGRATION.md) for SQL scripts 001–007. See [metadata backfill](../docs/METADATA_BACKFILL.md) for enrichment jobs. The accounts schema persists user libraries, profile fields and preferences. Comments remain in memory. Run one local worker for desktop playback. See [batch collection and playback](../docs/CATALOG_IMPORT.md).

## 登录与本机授权

- `POST /api/auth/register` 与 `POST /api/auth/login` 接收 JSON `{"username":"用户名","password":"至少八个字符的密码"}`，返回 `{"token":"…"}`。用户名 2–40 位，大小写折叠，密码 8–128 位。密码使用加盐 scrypt，服务端只存令牌摘要。会话有效期 7 天，客户端在当前窗口的 sessionStorage 保存令牌，401 时重新登录。
- 除注册、登录、健康检查和封面，业务接口需要 `Authorization: Bearer <token>`。退出调用 `POST /api/auth/logout`，仅撤销当前会话。保持后端绑定 127.0.0.1。
- `POST /api/auth/netease?start=true` 和播放控制还需 `X-Music-Desktop: 1`。先用官方 CLI 检查、续期，已授权返回 `{"authorized":true}`。未授权才通过 `login --background` 生成扫码地址，客户端本地渲染二维码，每 3 秒调用不带 start 的同一接口，约两分钟后可重试。播放时收到 428 会回到授权页。
- 登录目录由运行 FastAPI 的系统用户及应用 ID 决定。声线账号共用本机网易云授权，退出声线不会注销 CLI。若目录拒绝访问，先在启动服务的终端执行 `python api\scripts\probe_netease.py --check-login`。可改回原扫码用户启动，或为脚本和后端同时设置 `NCM_PROFILE_ROOT` 指向新的用户私有绝对路径，重启后重新扫码。无需删除原目录。
- 收藏使用 `GET /api/library/likes`、`POST|DELETE /api/library/likes/{id}`。最近播放展示最近 20 首不同歌曲，完整事件保存在 playback_events。继续播放单独计为 resume。统计时长仅累计上报完成的曲目，不能代表准确收听时长。队列仅接受可播放卡片，重新进入时恢复队首，不自动播放。
- `POST /api/playlists` 接收 `{"name":"夜跑"}`。通过 `POST|DELETE /api/playlists/{id}/tracks/{track_id}` 增删，重复加入同一歌曲不改变顺序。歌单按所有者隔离，is_public 暂不开放跨账号访问。资料和设置支持 GET/PATCH，音质、主题、自动播放目前仅保存偏好。
- `DELETE /api/account/data` 清除本人收藏、队列、歌单、播放事件和内存评论，保留账号、会话、资料和设置。

## 歌手与专辑

- `GET /api/directory?q=TWICE` 返回最多 12 个匹配的歌手和专辑。歌曲列表仍由 `GET /api/search` 分页提供，支持艺人别名和发行名。
- `GET /api/directory/artist/{id}` 和 `GET /api/directory/album/{id}` 返回 `item`、`related` 和 `tracks`。参数为站内艺人或发行版 UUID。详情包含所有本地曲目，包括暂不可播放的歌曲。
- 歌曲的 `artists[]` 保留各署名的 ID、显示名和连接词。`release_id` 指向专辑，专辑曲目另有 `slot_id`、`disc` 和 `position`，播放与收藏继续使用录音 ID。

## 播放栏与歌词

- 播放控制沿用 `POST /api/playback/control`，调音量用 `{"track_id":"歌曲 UUID","action":"volume","volume":45}`，范围为 0–100 的整数。play 也可附带 volume。优先使用 mpv IPC，无法连接管道时回退到官方 CLI。音量变化不写收听历史。
- 队首是当前歌曲，后续列表可置为下一首、移除或收藏。编辑顺序使用 `PUT /api/playback/queue`，不改动歌单。模式在桌面窗口内生效，初始为单次播放。播放结束时列表循环将队首先移到队尾，单曲循环重新播放队首。提前中断且未确认播完时不会自动重试。
- `GET /api/tracks/{id}/lyrics` 需要登录令牌及 `X-Music-Desktop: 1`，仅允许本机。通过与播放相同的音源选择逻辑获得加密歌曲 ID，先读 PostgreSQL，缓存缺失或到期时执行官方 `song lyric --songId`。接口仅返回 `lines` 数组，元素有毫秒时间 `ms`、原文 `text`、可空的译文 `translation` 和可选音译 `romanization`。无时间戳时 ms 为 null，只展示全文。
- 现有 MusicBrainz 录音采集和网易云搜索导出不含歌词。服务端按音源缓存原词、译文、纯文本及音译，刷新失败时可回退至旧缓存。支持[批量预热](../docs/CATALOG_IMPORT.md#歌词批量缓存)。409 表示没有可用音源，403 表示需要授权或不满足本机要求，501 表示当前命令不可用，502 表示调用失败。默认配置的 CLI 帮助不能证明项目应用拥有歌词权限。
- 若无法取词，在启动后端的同一用户环境中确认 `python api\scripts\probe_netease.py --check-login` 成功，再检查应用是否开通歌词接口。无歌词、权限受限或纯文本时播放键保持可见。

## Core resources

- `GET /api/home`, `/api/recommendations`, `/api/search`
- `GET /api/tracks`, `/api/tracks/{id}`
- `GET /api/tracks/{id}/metadata` returns recording aliases, credits, direct genres, first release and ListenBrainz statistics. Requires a signed-in account and a local recording UUID. Unknown recordings return 404.
- `GET /api/directory/{kind}/{key}` includes `info` for artists and albums. See [metadata sources and matching](../docs/METADATA_BACKFILL.md#客户端展示). Both metadata lookups require migration 005.
- `GET /api/library/likes`, `POST|DELETE /api/library/likes/{id}`, `/api/library/recent`, `/api/library/local`, `/api/library/downloads`
- `GET|PUT /api/playback/queue`, `POST /api/playback/events`, `POST /api/playback/control`
- `GET|POST|PATCH|DELETE /api/playlists` and playlist track/import/export routes
- `GET|POST /api/tracks/{id}/comments`, comment like/report routes
- `POST /api/ai/chat`
- `GET|PATCH /api/profile`, `/api/profile/stats`, `/api/settings`
- `GET /api/account/export`, `DELETE /api/account/data`

Interactive OpenAPI documentation is available at `/docs` when the server is running.

## PostgreSQL 18 music catalog

See [database setup](../docs/MUSIC_CATALOG.md) and [collection, ranking, import and cache warmup](../docs/CATALOG_IMPORT.md). The desktop client loads cover thumbnails from `GET /api/covers/{key}`.
