# 声线开发进度

更新于 2026-12-15。当前版本面向 Windows 本机使用。已打通从采集、入库、登录到播放、同步歌词和个人音乐库的流程。

## 接手入口

- 首次部署按[项目导航](README.md#文档导航)配置环境和曲库。已有环境按[后端](api/README.md)和[桌面端](app/README.md)说明分别启动。
- 扩充曲库请使用[采集与导入手册](docs/CATALOG_IMPORT.md)。平台权限见[数据来源](docs/MUSIC_DATA_SOURCES.md)，版本疑问用[复核查询](docs/MUSIC_CATALOG.md#检查与人工复核)定位。
- [开发计划](DEVELOPMENT_PLAN.md)描述目标和分工。下表记录当前代码实际支持的功能。

## 已完成

| 模块 | 当前能力 | 代码入口 |
|---|---|---|
| 数据库 | 三份迁移覆盖音乐目录、用户数据及歌词缓存，支持重复执行 | [迁移目录](api/migrations) |
| 曲库 | 按艺人或 CSV 采集，支持分页断点、限速重试、可选热度排序、网易云补搜、候选关联及人工复核 | [采集](api/scripts/collect_catalog.py) · [导入](api/scripts/import_catalog.py) |
| 登录与授权 | 声线注册、登录、会话撤销、授权复用、扫码登录和失效重试 | [会话](api/app/accounts.py) · [登录页](app/src/Access.tsx) |
| 个人音乐库 | 收藏、播放事件、队列、歌单、个人资料和偏好按账号保存。支持创建歌单、加入和移除歌曲 | [API](api/app/main.py) · [桌面工作台](app/src/App.tsx) |
| 搜索与播放 | 按曲名、艺人及别名、专辑检索。网易云 CLI 发起播放，mpv 支持暂停、继续、定位和音量。队列可调整下一首或移除歌曲，支持单次、列表循环和单曲循环 | [查询](api/app/catalog.py) · [播放器](api/app/player.py) · [播放栏](app/src/PlayerBar.tsx) |
| 歌词与封面 | 封面本机缓存，歌词按音源存入 PostgreSQL。支持批量预热、原文与翻译同步高亮。详情页展示虚化封面、动态水面倒影、透明播放栏和全宽进度条 | [歌词缓存](api/app/lyric_cache.py) · [封面场景](app/src/AlbumScene.tsx) |
| 客户端标志 | 登录与授权页使用 GIF，侧栏、页面图标和 Electron 窗口使用静态标志。Windows 任务栏使用独立应用 ID 和多尺寸 ICO | [窗口](app/electron/main.cjs) · [图标](app/electron/icon.cjs) · [素材](app/public) |

## 当前限制与后续工作

1. **音源可用性。** 匹配确认只说明版本相符。网易云可见性来自导入快照，声线账号共用当前 Windows 用户的 CLI 授权。后续需按账号和时间复核可见性，区分版本匹配率、可见率和实际整曲播放成功率。
2. **播放器与账号。** 本机播放器由单个 FastAPI 进程控制。队列可恢复，尚未实现重启后续播到原秒数。主题、音质和自动播放设置目前只保存偏好。评论仍在内存，公开分享和跨账号协作尚未开放。
3. **AI 与数据服务。** 首页以可播放曲库为主，聊天接口使用关键词匹配。下一步可基于收听事件、收藏和歌单建立推荐基线，再接入 LangGraph、Redis 和 Celery。离线播放与音乐生成仍待实现。

## 验证记录

2026-12-15 在隔离 PostgreSQL 18 数据库中执行 001–003 迁移和曲库约束测试，再对本机 `batch01` 预演并导入。该批次有 30 条录音、50 个音源，自动确认 44 条关联，剩余 6 条候选。歌词预览筛出 29 个可见音源。以上是本批次统计，未重新请求线上音源。

后端 47 项测试通过。桌面端类型检查和 Vite 构建通过。在 Electron 的 `musicapp://desktop` 页面验证了 PNG、登录动图及 Windows 图标文件加载。测试使用独立用户数据目录，未更改用户固定的任务栏快捷方式。

## 回归命令

在项目根目录用 Windows CMD 执行。数据库集成测试读取 `CATALOG_TEST_DATABASE_URL`，应指向已完成三份迁移的隔离库。未设置时数据库相关测试会跳过。

```cmd
api\.venv\Scripts\python.exe -m pytest api\scripts -q
cd app
npm run typecheck
npm run build
npm run electron
```

桌面验收时检查登录动图与任务栏图标、授权复用、暂停与拖动进度、切歌后的封面和歌词、队列调整及重登后的收藏和歌单。
