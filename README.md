<p align="center">
  <img src="app/public/ShengXian.png" width="108" height="108" alt="声线标志">
</p>

# 声线 · Music Agent

声线是一款面向 Windows 的桌面音乐应用。它把 MusicBrainz 的录音目录与网易云授权音源关联起来，支持搜索、播放、同步歌词、收藏和自建歌单。个人音乐库保存在本机 PostgreSQL 中。

项目正在为 AI 音乐助手积累曲库与用户偏好数据。目前首页按音源可用性展示歌曲，对话接口使用关键词检索。个性化推荐、场景歌单和音乐生成仍在规划中。

## 技术栈

| 层次 | 当前实现 |
|---|---|
| 桌面与界面 | Electron 43、React 19、TypeScript、Vite 7，Canvas 2D 绘制封面倒影 |
| 本机 API | Python 3.12、FastAPI、Pydantic、Uvicorn，HTTPX 访问外部数据服务 |
| 音频播放 | 网易云官方 `ncm-cli` 发起播放，mpv 通过 Windows JSON IPC 处理暂停、定位和音量 |
| 持久化 | PostgreSQL 18、psycopg 3，`catalog` 管理曲库与歌词，`accounts` 管理账号和个人音乐库 |
| 采集与缓存 | JSON 快照、SQLite 分页断点和跨进程限速、本机封面缓存 |
| 开发与测试 | Docker Compose、uv、npm、pytest、TypeScript 类型检查 |

Compose 提供可选的 Redis 8 服务。Redis 缓存、Celery 任务队列、LangGraph 编排和 Web Audio API 播放方案尚未接入当前播放流程。

## 数据从哪里来

| 数据平台 | 在声线中的作用 |
|---|---|
| [MusicBrainz](https://musicbrainz.org/) | 提供录音、艺人别名、专辑、发行版本和 ISRC，作为跨平台匹配依据 |
| [ListenBrainz](https://listenbrainz.org/) | 按发行组统计听众和收听次数，支持热门及综合专辑排序，录音热度用于网易云补搜排序 |
| [Cover Art Archive](https://coverartarchive.org/) | 按发行版或发行组提供封面，部分图片由 Internet Archive 托管 |
| [网易云音乐开放平台](https://developer.music.163.com/) | 通过[官方 CLI](https://www.npmjs.com/package/@music163/ncm-cli)搜索音源、获取歌词、扫码授权和播放 |
| 声线本地账号 | 记录收藏、播放历史、歌单、队列与设置，按账号隔离 |

同名歌曲可能有不同录音版本。只有匹配已确认、平台标识有效且采集时可见的音源才进入首页。实际播放仍取决于当前网易云账号和应用权限。

## 文档导航

首次运行按 **环境配置 → 建库 → 采集导入 → 启动 API → 打开桌面端** 的顺序操作。已有曲库可直接从后两步开始。

| 入口 | 主要内容 |
|---|---|
| [环境变量示例](.env.example) · [数据源探针](api/scripts/README.md) | Python 环境、网易云凭证、CLI 和 mpv 安装、单曲搜索与试听 |
| [曲库导出与离线迁移](docs/MIGRATION.md) | 新同学可用一条命令建表并导入共享曲库、补采资料、歌词、封面及已生成的标签 |
| [数据库初始化与复核](docs/MUSIC_CATALOG.md) | 启动 PostgreSQL、执行迁移、检查数据、人工确认匹配和查询歌词 |
| [音乐资料补采](docs/METADATA_BACKFILL.md) | 录音别名、三层标签、热度快照、创作关系、Wikidata 与网易云专辑资料 |
| [录音听感与场景标注](docs/SONG_PROFILES.md) | 9 项推荐属性、TokenHub 联网标注、抽查与入库 |
| [曲库采集与导入](docs/CATALOG_IMPORT.md) | 按歌手或 CSV 采集、断点续抓、预演与提交、补搜音源、缓存封面和歌词 |
| [后端 API](api/README.md) | 启动 FastAPI、账号认证、接口路径、播放与授权排错 |
| [桌面端](app/README.md) | 安装前端依赖、开发运行、构建验证、播放器操作与组件入口 |
| [音乐数据来源](docs/MUSIC_DATA_SOURCES.md) | 数据平台、跨平台 ID 对照、版本与播放权限 |
| [开发进度](DEVELOPMENT_PROGRESS.md) | 已实现功能、现有限制、回归测试和下一步工作 |
| [开发计划](DEVELOPMENT_PLAN.md) · [项目约定](AGENTS.md) | 产品目标、模块分工、验收标准及技术方向 |

将 `.env.example` 复制为项目根目录下的 `.env` 后填写本机配置。请勿提交私钥、授权目录、令牌或个人数据。
