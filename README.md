<p align="center">
  <img src="app/public/ShengXian.png" width="108" height="108" alt="声线标志">
</p>

# 声线 · Music Agent

声线是一款面向 Windows 的桌面音乐应用。它把 MusicBrainz 的录音目录与网易云歌曲 ID 关联起来，支持搜索、播放、同步歌词、收藏和自建歌单。登录、歌单、喜欢和最近播放共用网易云音乐账号。

首次打开用网易云音乐 App 扫码确认。点击侧栏头像可查看和刷新资料、退出登录。**歌单**展示网易云自建和收藏的歌单，进入单张歌单后才获取曲目。爱心和加号会在你确认后写回网易云。**其他平台**保留 QQ 音乐和酷狗音乐的只读浏览。

在侧栏打开[歌曲世界杯](app/README.md#歌曲世界杯)，搜索歌手或乐队，合并重复版本后选取最多 32 首热门单曲随机抽签。每场可分别试听两首歌，再点选更喜欢的一首。赛后可以查看完整排名和世界杯对战图。支持经典淘汰赛和四强复活赛。

点击网易云歌曲旁的云朵，可关联有权使用的本地音频、选择保存离线副本，或交给网易云客户端或网页播放。本地音源优先。网易云只需扫码一次，歌单、搜索、歌词和在线收听共用同一会话。试听和单曲权限由平台确认。详见[播放与缓存](docs/PLAYBACK.md)。

首页展示网易云每日推荐、歌单与最近播放。点击 **AI 音乐助手** 描述心情和听歌需求，例如“下班了，想听 5 首轻松的民谣”，再追问“换成粤语”。[智能歌曲推荐](api/README.md#智能歌曲推荐)结合个人曲库和网易云百科选歌，支持播放、加入队列和加入歌单。

在助手右上角或歌单详情点击 **分析歌单**，查看逐曲标签、分布、歌单评价和曲序建议。新分析会自动查询网易云百科，再由用户决定是否用模型补齐缺失标签。支持对话追问。本地分析无需密钥，模型配置见[歌单分析](api/README.md#歌单分析)。

点击侧栏头像，在 **个人资料 → 音乐画像** 查看常见曲风、情绪、语种、艺人和各歌单摘要。可以先看已分析部分的画像，再选择一张待分析歌单继续完善。[画像计算说明](api/README.md#音乐画像)

## 技术栈

| 层次 | 当前实现 |
|---|---|
| 桌面与界面 | Electron 43、React 19、TypeScript、Vite 7，Canvas 2D 绘制封面倒影 |
| 本机 API | Python 3.12、FastAPI、Pydantic、Uvicorn，HTTPX 访问外部数据服务 |
| 音频播放 | Electron 主进程管理本机文件和缓存，Web Audio API 解码、播放、预载及交叉淡化。在线由 Electron 与 HTMLAudioElement 按授权播放 |
| 持久化 | PostgreSQL 18、psycopg 3，`catalog` 管理曲库与歌词，`accounts` 保存账号绑定、歌单快照、队列和偏好 |
| 歌单分析 | LangGraph 编排本地资料查询、可选的 [OpenAI 兼容接口或 TokenHub](api/README.md#使用第三方-base-url) 标注、统计和问答 |
| 采集与缓存 | JSON 快照、SQLite 分页断点和跨进程限速、本机封面缓存 |
| 开发与测试 | Docker Compose、uv、npm、pytest、TypeScript 类型检查 |

歌单标签补全由 Redis 8 和 Celery 后台处理。Windows 可用[启动脚本](api/README.md#启动后台补全)安装并检查本机队列。登录和歌单分析的排查步骤见 [CURRENT_ISSUES.md](CURRENT_ISSUES.md)。

## 数据从哪里来

| 数据平台 | 在声线中的作用 |
|---|---|
| [MusicBrainz](https://musicbrainz.org/) | 提供录音、艺人别名、专辑、发行版本和 ISRC，作为跨平台匹配依据 |
| [ListenBrainz](https://listenbrainz.org/) | 按发行组统计听众和收听次数，支持热门及综合专辑排序，录音热度用于网易云补搜排序 |
| [Cover Art Archive](https://coverartarchive.org/) | 按发行版或发行组提供封面，部分图片由 Internet Archive 托管 |
| [网易云音乐开放平台](https://developer.music.163.com/) | 独立曲库采集使用官方 CLI。桌面端通过[第三方适配器](docs/MUSIC_DATA_SOURCES.md)读取平台资料、歌词和账号授权音源 |
| 本机数据 | 按设备和网易云账号隔离队列、偏好、媒体关联和缓存 |

同名歌曲可能有不同录音版本。关联本地文件前请核对版本、演唱者和时长。

## 文档导航

首次运行按 **环境配置 → 建库 → 启动 API → 打开桌面端** 的顺序操作。查看平台资料无需预先采集曲库。桌面播放无需安装 ncm-cli 或 mpv。已有数据库请按顺序补齐迁移 008 至 [014](api/sql/014_playlist_analysis.sql)。模型批量补全还需[启动 Redis 和 Celery](api/README.md#启动后台补全)。从 012 以前版本升级需重新扫码。原声线账号与本地歌单数据保留在旧库中，不自动绑定或上传。

| 入口 | 主要内容 |
|---|---|
| [环境变量示例](.env.example) · [数据源探针](api/scripts/README.md) | 独立采集与诊断脚本的 Python 环境、网易云凭证和命令行工具 |
| [曲库导出与离线迁移](docs/MIGRATION.md) | 新同学可用一条命令建表并导入共享曲库、补采资料、歌词、封面及已生成的标签 |
| [数据库初始化与复核](docs/MUSIC_CATALOG.md) | 启动 PostgreSQL、执行迁移、检查数据、人工确认匹配和查询歌词 |
| [音乐资料补采](docs/METADATA_BACKFILL.md) | 录音别名、三层标签、热度快照、创作关系、Wikidata 与网易云专辑资料 |
| [录音听感与场景标注](docs/SONG_PROFILES.md) | 9 项推荐属性、TokenHub 联网标注、抽查与入库 |
| [曲库采集与导入](docs/CATALOG_IMPORT.md) | 按歌手或 CSV 采集、断点续抓、预演与提交、补搜音源、缓存封面和歌词 |
| [后端 API](api/README.md) | 启动 FastAPI、账号认证、接口路径、队列和云歌单快照 |
| [桌面端](app/README.md) | 安装前端依赖、开发运行、构建验证、播放器操作与组件入口 |
| [音乐数据来源](docs/MUSIC_DATA_SOURCES.md) | 数据平台、跨平台 ID 对照、版本与播放权限 |
| [开发进度](DEVELOPMENT_PROGRESS.md) | 已实现功能、现有限制、回归测试和下一步工作 |
| [开发计划](DEVELOPMENT_PLAN.md) · [项目约定](AGENTS.md) | 产品目标、模块分工、验收标准及技术方向 |

将 `.env.example` 复制为项目根目录下的 `.env` 后填写本机配置。请勿提交私钥、授权目录、令牌或个人数据。
