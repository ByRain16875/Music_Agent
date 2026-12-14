# Music Agent 开发进度与交接

更新于 2026-12-14 · Windows 本地桌面版 · 多个声线账号共用本机播放器

当前已打通从歌曲采集、PostgreSQL 入库、FastAPI 查询到 Electron 控制 mpv 整曲播放的流程。**下一步先验证网易云开放平台的可播放范围，再扩大曲库。** 已确认的关联只代表录音身份，不能用来统计会员可播放率。

## 从这里接手

- [开发计划](DEVELOPMENT_PLAN.md) 列出目标与分工。[数据操作手册](docs/CATALOG_IMPORT.md) 说明安装、批量采集、续抓和故障处理。[数据库设计](docs/MUSIC_CATALOG.md) 说明表和视图。
- 已有 001 的环境先按[数据库设计](docs/MUSIC_CATALOG.md)补跑 002 和 003，进入 app 执行 `npm ci` 安装二维码组件。首次部署先按上述手册初始化数据库、Python 环境、Node 依赖和 mpv。参考 [.env.example](.env.example) 配置数据库、网易云应用凭证及播放器路径。不要提交 .env、登录目录或令牌。
- 继续开发无需清库。若只需修复已有 Coldplay 关联，用第 4 步的两条导入命令，将目录替换为 `api\exports\coldplay`，跳过清理和重新采集。

## 本次完成

| 范围 | 已实现的行为 | 代码入口 |
|---|---|---|
| 数据库 | PostgreSQL 18 的 catalog 架构含 14 张业务表，分别保存录音、艺人、发行、平台音源、关联与歌词缓存。track_cards 提供展示数据 | [迁移](api/migrations/001_music_catalog.sql) |
| 账号与音乐库 | 注册登录、退出、复用本机网易云授权或扫码。收藏、播放事件、最近播放、队列、歌单、资料与偏好按用户保存 | [迁移](api/migrations/002_accounts.sql) · [接口](api/README.md) · [登录页](app/src/Access.tsx) |
| 采集 | MusicBrainz 分页、限速、退避、断点续抓。可选 ListenBrainz 排序。默认每位艺人最多 10 条，同名普通版 1 条，改编版 0 条。网易云按歌名和艺人过滤，每个关键词最多留 5 条，默认每 20 次搜索合并一个 JSON | [采集](api/scripts/collect_catalog.py) · [排序](api/scripts/recording_selection.py) |
| 导入与对齐 | 支持预演、事务提交、按快照时间更新及旧数据复核。优先 ISRC，缺失时比对规范化歌名与艺人或别名。名称匹配先排除明确版本冲突和双方时长差超过 3 秒的录音，再判断唯一性。保留已有确认和拒绝 | [导入](api/scripts/import_catalog.py) |
| 目录与界面 | FastAPI 从数据库查询。首页与探索默认展示可播放录音。探索可取消筛选查看其余状态。原始搜索命中不混入曲库。歌曲行收藏按钮独立于播放操作 | [查询](api/app/catalog.py) · [界面](app/src/App.tsx) |
| 播放栏和歌词 | 音量、播放顺序编辑、三种播放模式、当前行预览及封面展开歌词页。按音源缓存网易云原词、译文、纯文本和音译。已用用户提供的 What is Love 样本验证入库和回读，批量实抓待验证。见[操作说明](docs/CATALOG_IMPORT.md#歌词批量缓存) | [播放栏](app/src/PlayerBar.tsx) · [取词](api/app/lyrics.py) |
| 播放和缓存 | 网易云官方 CLI 管理登录、续期和发起播放。FastAPI 通过 mpv IPC 暂停、继续及定位。封面支持本机缓存和预热，Windows 有 D 盘时默认用 `D:\MA_cache`。这里缓存的是封面 | [播放](api/app/player.py) · [mpv](api/app/mpv.py) · [封面](api/app/covers.py) |

架构计划中的 Web Audio API 尚未接管播放。当前播放状态位于单个后端进程，启动时使用单进程。评论仍在内存。旧版内存数据无法从已结束的进程恢复。清空 catalog 会让个人音乐库中的旧歌曲 ID 失去关联，重导可能产生不同 ID。

## 关键证据与限制

- 交接时本机只读检查有 60 条录音、146 个网易云音源、116 条关联，尚未应用新版自动确认。3 个导出 JSON 均位于 coldplay 目录。此前显示的 206 条包含独立搜索命中。详见[修改前审计](docs/COLDPLAY_ALIGNMENT_AUDIT.md)。
- 上一轮隔离 PostgreSQL 18 回放同批数据，确认 26 条关联，覆盖 16 条录音。仅《Fix You》一条满足 CLI 播放条件。其余 15 条已确认但接口暂不可用，32 条仅有候选，12 条未匹配。再次复核新增确认 0 条。上轮后端测试 35 项通过，前端类型检查与构建通过。此结果不预测新一轮在线采集。
- 当前本地及 npm 查询到的 `@music163/ncm-cli` 均为 0.1.7。[官方说明](https://github.com/NetEase/skills/blob/58ff0771d6977feb847d6bfe322280eec4bec004/netease-music-cli/SKILL.md#L79-L84) 要求 `visible=false` 不播放、不入播放队列。项目还检查数字 originalId 和 32 位十六进制 encryptedId。可播放标记依据导入快照，最终结果仍取决于当前账号、平台授权和播放器。
- 用户观察到同 ID 在 VIP App 可播，CLI 不可见，并发现与收费情况相关。现有 JSON 没有独立的会员权益或拒绝原因字段。未验证是会员权益、应用权限还是单曲授权造成。当前环境未复测真实 VIP 账号。重新登录不会自动更新数据库中的旧快照。

## Windows CMD 复测流程

### 1. 清理前先验证账号并保留对照

在原扫码授权的 Windows 用户下执行。以下搜索会在 exports 根目录新增一份 JSON，如需留存对照，请在清理前将必要信息记录到目录外。

```cmd
cd /d D:\Pro\Music_Agent
call api\.venv\Scripts\activate.bat
docker compose up -d postgres
python api\scripts\probe_netease.py --check-login
python api\scripts\probe_netease.py --login --keyword "Fix You Coldplay" --limit 10
```

按 originalId 核对同一版本。旧样本中 1391258367 可见，22447802 不可见，两者时长均为 296124 ms。检查 App 中是否为预期会员账号。若 CLI 复用了其他账号，使用 `python api\scripts\probe_netease.py --logout` 后重新执行上面的登录搜索。仅对可见结果使用 `--play N`，N 为当次搜索从 1 开始的序号。

### 2. 可选的彻底重采

关闭 Electron、FastAPI 及采集导入任务，保持 PostgreSQL 运行。先预览。

```cmd
python api\scripts\reset_catalog.py
```

**仅在确定全部业务数据和全部导出 JSON 均可丢弃时执行下一行。** 该脚本限定本机 5432 的 music_agent 数据库，清空 catalog 全部 14 张业务表，包括人工审核记录，再递归永久删除 api\exports 下所有 JSON，不生成备份。数据库提交和文件删除分两步完成，出错后重新预览。保留表结构、迁移记录、登录、.env、封面缓存及非 JSON 文件。旧 .partial 文件可能复用已抓页面，需要全新请求时使用未使用过的输出目录。

```cmd
python api\scripts\reset_catalog.py --apply
```

### 3. 用固定曲目复测

[对照清单](docs/playback_check.csv) 固定了《Fix You》《Trouble in Town》和《深海》，避免随机采样漏掉对照歌曲。CSV 指定曲名不锁定平台 ID，仍需逐项比对。若 MusicBrainz 失败任务大于 0，先重跑同一命令续抓。检查两个来源均有结果后再导入。

```cmd
python api\scripts\collect_catalog.py --csv docs\playback_check.csv --limit 25 --netease 3 --interval 8 --out api\exports\check01
```

若要按歌手扩展，另用 `python api\scripts\collect_catalog.py --artist "Coldplay" --per-artist 10 --netease 10 --interval 8 --out api\exports\coldplay02`。导入时改用对应目录。多位歌手共用一次运行的网易云搜索上限。清空旧导出后无法再引用旧目录做可见音源优先排序。

### 4. 预演、提交和验收

第一行预演后回滚。核对目标库、两端记录数和关联数后执行第二行。导入目录只读取该层 JSON。

```cmd
python api\scripts\import_catalog.py api\exports\check01 --auto-confirm
python api\scripts\import_catalog.py api\exports\check01 --auto-confirm --apply
python -m uvicorn app.main:app --app-dir api --host 127.0.0.1 --port 8000
```

第二个 CMD 窗口运行桌面端。

```cmd
cd /d D:\Pro\Music_Agent\app
npm run dev
```

首次打开先注册声线账号，服务端按 `probe_netease.py --check-login` 相同逻辑检查本机授权。未登录时使用网易云音乐 App 扫码，确认后自动进入首页。退出声线账号保留本机网易云凭证。验收时取消探索页的“仅显示可播放歌曲”，确认没有无关艺人混入。对已确认且可见的歌曲测试整曲、暂停后续播、拖动定位、收藏不触发播放。若首页为空，先检查采集日志的 CLI 可见数量、关联状态及两个 ID。没有可见结果时无需反复清库。

## 待解决事项与建议顺序

1. **确认会员播放权限。** 记录同一 ID、账号会员类型、采集时间、CLI 版本、visible、官方 App 整曲结果及脱敏错误信息。向[网易云开放平台](https://developer.music.163.com/)核实当前应用能否使用用户会员权益、支持哪些曲库、是否需另行申请。若不支持，考虑跳转官方客户端或接入有相应授权的音源。
2. **处理权限变化。** 当前 visible 按平台音源保存，多账号会共用快照。设计按账号和时间刷新可用状态的方案，保留录音身份及人工决定。分别统计匹配率、接口可见率和实际整曲成功率。
3. **提高匹配质量。** 增加版本歧义审核、歌手同名消歧及失败原因统计。缺失时长仍可能误配。固定样本通过后再扩大歌手范围。
4. **完善账号管理。** 补充设备会话管理、登录限流和隐私选项。继续验证真实扫码、凭证续期及队列恢复。
5. **继续产品开发。** 测量首次播放和封面加载耗时，补充错误恢复。再按开发计划接入 Redis、Celery 和 LangGraph 推荐工作流。当前推荐主要按可播放状态与入库顺序筛选，尚未形成个性化推荐闭环。

回归命令为 `python -m pytest api\scripts -q` 和 app 目录下的 `npm run typecheck`、`npm run build`。数据库集成测试需另配已迁移的隔离库 `CATALOG_TEST_DATABASE_URL`，缺少时部分测试会跳过。
