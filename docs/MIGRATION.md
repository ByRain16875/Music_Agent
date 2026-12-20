# 曲库离线迁移

目标是把一台开发机的曲库交给另一台开发机。只迁移音乐数据。账号、会话、收藏、歌单、播放历史、密钥、音频和网易云登录状态都留在原机。迁移无需调用外部接口。播放仍需接收方自行授权。

## 导出方

在项目根目录运行，确认 `.env` 中的 `DATABASE_URL` 指向源库，PostgreSQL 已启动，源库至少已执行 001–005。封面取自当前 `COVER_CACHE_DIR`，未配置时 Windows 优先使用 `D:\MA_cache`。

```powershell
.\api\.venv\Scripts\python.exe api\migration\export_data.py --zip
```

把生成的 **`api/exports/music_catalog.zip`** 交给有权使用这些数据的同学。只打包本次生成的曲库文件和与录音匹配的 scene-v2 标注。请核对歌词、图片等资料的共享权限。无需发送 `.env`、原始采集批次或整个数据库。新增曲目、补采或标注后重新导出，以更新清单和压缩包。

## 接收方

1. 按[环境说明](../api/scripts/README.md)安装 Python 3.12、uv 和 Docker，按 `.env.example` 配置自己的 `.env`。把 ZIP 解压到项目的 `api` 目录，使清单位于 `api/exports/extra/manifest.json`。已有本地导出时可解压到另一处，使用 `--exports "D:\handoff\exports"` 指定解压出的目录。
2. 从项目根目录启动 PostgreSQL 18。确认服务就绪，`DATABASE_URL` 指向目标数据库，优先使用新库。

```powershell
uv sync --project api
docker compose up -d postgres
docker compose exec -T postgres pg_isready -U music -d music_agent
```

3. **一键建表并入库**。脚本先校验清单，再执行编号 SQL，按依赖顺序写入曲库并恢复本机封面缓存。

```powershell
.\api\.venv\Scripts\python.exe api\migration\import_data.py --apply
```

之后按[后端说明](../api/README.md)和[桌面端说明](../app/README.md)启动应用。无需配置 TokenHub 或 ListenBrainz 才能导入。需要单独建表或预演时，按顺序运行下面两条命令。

```powershell
.\api\.venv\Scripts\python.exe api\migration\init_db.py
.\api\.venv\Scripts\python.exe api\migration\import_data.py
```

预演需要已建表的库，结束时回滚数据写入，不复制图片。建表脚本按顺序执行 [api/sql](../api/sql) 根目录的编号脚本，各自提交，不运行 `tests` 下的文件。

## 包内数据

| `api/exports/` 子目录 | 内容 |
|---|---|
| `catalog/` | 从数据库重建 MusicBrainz 和网易云两份兼容快照，可用原有 `import_catalog.py` 单独导入基础曲库 |
| `extra/` | 文件校验清单、音源匹配及人工复核、封面地址、MusicBrainz、ListenBrainz、Wikidata、网易云专辑资料及热度历史 |
| `lyrics/` | 各平台音源的时间轴歌词、纯文本、翻译、音译、纯音乐及无歌词标记、采集时间 |
| `pics/` | 当前曲库引用且本机已有的有效封面，沿用 URL 摘要文件名，无扩展名。不打包缺图标记 |
| `generated/` | 数据库已有属性及 `song_profiles/scene-v2/` 单曲标注。尚未导入源库的本地标注也可迁移 |

`01/` 等原始采集批次继续保留在原机。找到清单时以清单中的曲库快照为准；只有旧采集文件时也可以运行导入脚本，但没有导出的补采资料不会自动补齐。迁移之后用[原有采集流程](CATALOG_IMPORT.md)增量入库。

## 复核与恢复

- 以录音 MBID 和平台原始 ID 重新建立关联，两台机器内部 UUID 可以不同。导入保留已有人工复核和更新的歌词；标注按录音、模型、版本取最新一条。若已存在相互冲突的已确认音源，先[人工复核](MUSIC_CATALOG.md#检查与人工复核)。
- 校验失败时重新复制完整包。不要混合不同批次的清单。曲库写入使用一个事务，数据失败会回滚。建表和缓存文件独立于该事务，已成功复制的有效封面可以复用。
- 在目标库执行下面的查询，与导出日志核对。标注数量需同时考虑数据库标注和单曲缓存，重复项只计一次。

```sql
SELECT (SELECT count(*) FROM catalog.recordings) AS recordings,
       (SELECT count(*) FROM catalog.source_tracks) AS sources,
       (SELECT count(*) FROM catalog.source_matches WHERE status='confirmed') AS confirmed,
       (SELECT count(*) FROM catalog.source_lyrics) AS lyrics,
       (SELECT count(*) FROM catalog.entity_metadata) AS metadata,
       (SELECT count(*) FROM catalog.listenbrainz_popularity) AS popularity,
       (SELECT count(*) FROM catalog.netease_albums) AS albums,
       (SELECT count(*) FROM catalog.recording_profiles) AS profiles;
```
