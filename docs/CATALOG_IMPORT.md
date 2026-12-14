# 曲库采集、导入与播放

从 MusicBrainz 筛选录音，用网易云搜索对应音源，预演后把两类数据写入 PostgreSQL。脚本生成本地 JSON，桌面端通过 FastAPI 读取已提交的曲库。

## 快速操作

以下命令在 Windows CMD 运行。首次接手请先按 [数据库初始化](MUSIC_CATALOG.md) 建表，按 [.env.example](../.env.example) 配置项目根目录的 .env。只做元数据采集时可跳过网易云授权和 `--netease`。

```cmd
cd /d D:\Pro\Music_Agent
uv sync --project api
call api\.venv\Scripts\activate.bat
docker compose up -d postgres
python api\scripts\probe_netease.py --check-login
```

未授权时先运行 `python api\scripts\probe_netease.py --login` 完成扫码。首次使用网易云需安装 [官方 CLI 和 mpv](../api/scripts/README.md)。

### 已有 Coldplay 数据时先复核关联

已有两端导出时无需重新抓取。先预演，确认目标库和数量后再运行第二行。已导入快照也会重新参与匹配。此操作保留已有确认、拒绝和原始数据。

```cmd
python api\scripts\import_catalog.py api\exports\coldplay --auto-confirm
python api\scripts\import_catalog.py api\exports\coldplay --auto-confirm --apply
```

重启后端和桌面端后，首页只展示已确认且有可用音源的录音。在探索中取消勾选“仅显示可播放歌曲”可查看所有 MusicBrainz 录音和匹配状态。网易云原始搜索结果不再单独列入曲库。

### 1. 按歌手采集并预演

```cmd
python api\scripts\collect_catalog.py --artist "Coldplay" --per-artist 10 --netease 10 --out api\exports\coldplay01
python api\scripts\import_catalog.py api\exports\coldplay01 --auto-confirm
```

本例最终最多选 10 条录音，最多新增 10 次网易云关键词搜索，正常完成后最多生成 1 份 MusicBrainz 文件和 1 份网易云文件。预演会显示目标库、更新量和候选数，然后回滚。

### 2. 提交并准备封面

```cmd
python api\scripts\import_catalog.py api\exports\coldplay01 --auto-confirm --apply
python api\scripts\backfill_covers.py --apply --limit 100
python api\scripts\backfill_covers.py --warm --limit 500
```

导入时去掉 `--auto-confirm` 可保留所有新增关联供人工审核。封面脚本的 `--apply` 校验并写入缺失的公开链接，`--warm` 下载缩略图到本机缓存。两项可独立执行。若当前库已有封面链接，只需运行预热命令。

### 3. 验证桌面端

在已经授权的 CMD 窗口启动后端，使用单进程以保持当前播放器状态。

```cmd
python -m uvicorn app.main:app --app-dir api --host 127.0.0.1 --port 8000
```

在第二个 CMD 窗口启动 Electron，首次安装前端依赖时先在 app 目录运行 `npm install`。

```cmd
cd /d D:\Pro\Music_Agent\app
npm run dev
```

进入首页或探索查看已提交的歌曲。选择有音源的歌曲点击播放，暂停后拖动进度，再继续播放。离开前可点击停止，mpv 由网易云 CLI 独立运行。

## 已有数据的常用操作

### 从空曲库重新采集（可选）

普通增量导入无需清库。如果要从零开始，请先关闭桌面端、后端和正在运行的采集、导入任务，保持 PostgreSQL 运行。在项目根目录用 CMD 预览清理范围。

```cmd
api\.venv\Scripts\python.exe api\scripts\reset_catalog.py
```

确认目标和数量后，以下命令会**永久删除数据，不生成备份**。

```cmd
api\.venv\Scripts\python.exe api\scripts\reset_catalog.py --apply
```

脚本只操作本机 5432 端口的 music_agent 库，用 TRUNCATE 清空 catalog 的 14 张业务表（含歌词缓存）。数据库提交后，再删除 api\exports 及子目录中的 JSON，文件不进入回收站。保留表结构、迁移记录、限流文件、封面缓存、账号凭证和其他文件。数据库和文件系统无法一起回滚，文件被占用时请解除占用并重新预览。再次运行不带参数的预览，业务表和 JSON 数量均应为 0。

TRUNCATE 释放表中数据占用的空间，Docker 虚拟磁盘文件未必立即缩小。此操作不做磁盘安全擦除。无需删除 Docker 卷或重建数据库。

### 增量采集

**为旧批次补搜网易云**。读取本地 MusicBrainz 结果，不重复请求 MusicBrainz。原来的单关键词 JSON 仍可导入。

```cmd
python api\scripts\collect_catalog.py --from-mb api\exports\m83-demo --netease 10 --out api\exports\m83-netease
python api\scripts\import_catalog.py api\exports\m83-netease --auto-confirm
python api\scripts\import_catalog.py api\exports\m83-netease --auto-confirm --apply
```

**批量指定曲目**。准备 UTF-8 文件 `api\exports\seeds.csv`，第一行是表头。title 留空按歌手采集，填写曲名会保留对特定版本的搜索意图。

```csv
artist,title
Coldplay,Yellow
M83,Midnight City
刘森,
```

```cmd
python api\scripts\collect_catalog.py --csv api\exports\seeds.csv --limit 10 --netease 20 --out api\exports\playlist01
```

## 抓取和排序依据

MusicBrainz 使用 [Recording Search](https://musicbrainz.org/doc/MusicBrainz_API/Search/RecordingSearch) 返回录音及其关联发行版。`score` 是查询相关度。多个版本可能同分。发行版数量、标签票数、播放次数含义不同。

1. 按歌手搜索先取带 ISRC 的正式专辑录音。普通版本不足时扩大到常规搜索。每种查询最多读取 `--pages` 页，每页 `--limit` 条。多个候选池合并后，最终每个歌手最多选取 `--per-artist` 与页数乘以每页条数两者中的较小值。候选池可能需要额外请求。
2. 可选配置根目录 .env 的 `LISTENBRAINZ_TOKEN`。在 [ListenBrainz 账号设置](https://listenbrainz.org/settings/) 获取个人令牌。能识别艺人 MBID 时，程序查询 [ListenBrainz 热门录音](https://listenbrainz.readthedocs.io/en/latest/users/api/popularity.html)，按独立听众数、累计收听次数排序，按录音 MBID 补查首页以外的热门录音。统计仅代表 ListenBrainz 样本，不能解释为网易云收藏数。
3. 未配置令牌、接口失败或记录没有热度时，参考 ISRC、正式发行数量、标签票数、发行数量和搜索相关度。导出文件的 `query.ranking` 标明本次使用 listenbrainz 或 metadata。
4. 先按录音 MBID 去重，排除视频，再按首位艺人 MBID 和规范化的基础歌名分组。优先覆盖不同的普通曲名，再补同名普通录音，最后补 live、remix、acoustic、现场、翻唱等版本。保留原始标题和 MBID 供对齐。版本识别参考标题、消歧信息，以及所列发行组是否全为 Live 或 Remix，未标明版本的现场录音仍可能混入。

| 参数 | 默认值 | 用途 |
|---|---:|---|
| `--pages` / `--limit` | 1 / 25 | 每类搜索页数和每页录音数，单页上限 100 |
| `--per-artist` | 10 | 按艺人抓取或从旧文件补搜时的每位录音上限。CSV 指定曲目逐条处理 |
| `--originals` | 1 | 每个艺人同一基础歌名的普通录音上限，可取 1–3 |
| `--variants` | 0 | 同组改编录音总上限，可取 0–2，0 表示排除已识别的改编 |
| `--netease` | 0 | 每次执行新增的网易云关键词请求上限 |
| `--netease-batch` | 20 | 每份 JSON 合并的搜索次数，每次按同曲名、同歌手或别名过滤，优先可见结果，最多保留 5 条，批内按 originalId 去重 |
| `--interval` | 5 | 批量采集连续请求最小间隔，单位秒，允许 1–60 |
| `--retries` | 5 | MusicBrainz 每页首次请求失败后的重试上限，允许 0–8 |

可加 `--prefer-visible api\exports\coldplay`，在当前候选中优先选取旧导出里有可见音源、标识有效且时长相容的录音。它只影响排序，不直接确认关联，也不能保证当前权限。用不同输出目录可重新查询。以下示例从旧录音中选取每位歌手最多 10 条补搜，不再请求 MusicBrainz。导入补搜结果前需确保原录音已入库。

```cmd
python api\scripts\collect_catalog.py --from-mb api\exports\coldplay --prefer-visible api\exports\coldplay --per-artist 10 --netease 10 --out api\exports\coldplay-refresh
```

网易云按关键词请求，批量合并只减少文件数。每批的关键词写入 `query.keywords`，忽略大小写、弯引号及多余空格去重。`query.matched_ids` 记录每个关键词保留的音源 ID，即使无结果也记录进度。中断或失败时保存已经完成的部分。重跑相同命令跳过完成的查询，已完成的 MusicBrainz 任务按参数复用。更换令牌后要重新排序或重新采集，请使用新的输出目录。旧目录和已入库的不同版本不会被自动删除。

### 收到 503 或连接超时时

HTTP 503 表示服务暂时不可用，可能由限流或服务负载引起。ReadTimeout 和 ConnectTimeout 表示读取或建连超时。遇到 429、500、502、503、504 或临时网络错误，脚本会退避重试。默认退避为 5、10、20、40、60 秒，取请求间隔、退避和 Retry-After 中的最大值。服务器要求超过 60 秒时暂停本次请求并保留冷却时间，按提示等待后再重跑。

日志会显示正式专辑、普通搜索或热门录音补查及对应页码。每个成功的 MusicBrainz 请求都会写入输出目录下的 `.partial` 进度文件。失败后保持输出目录、歌手、页数、每页大小及版本参数不变，再次执行原命令即可复用已完成的页。允许修改间隔和重试次数。成功导出后自动清除进度文件，导入程序只扫描 JSON。

```cmd
python api\scripts\collect_catalog.py --artist "Coldplay" --per-artist 10 --netease 10 --interval 8 --retries 5 --out api\exports\coldplay
```

## 导入、匹配与复核

`import_catalog.py` 支持多个文件或目录，只扫描指定目录的本层 JSON。`--limit` 在导入阶段表示每个文件只读取前 N 条。快照必须包含 provider、带时区的 fetched_at、count。MusicBrainz 读取 raw_response.recordings，网易云读取 tracks。导入按新到旧处理，相同或更旧的快照会跳过。一批文件在同一事务中执行，遇到错误整批回滚。建议大批数据分目录提交。需要全量曲库时使用 [MusicBrainz 快照](https://musicbrainz.org/doc/MusicBrainz_Database/Download) 和专用转换程序。

1. 优先按 ISRC 匹配。缺少编码且没有对应的 ISRC 命中时按歌名和至少一位歌手或别名匹配。统一全半角、弯引号、空白和大小写，保留版本标记，不要求专辑相同。
2. `--auto-confirm` 对名称匹配先排除时长差超过 3 秒的版本，以及消歧或发行组标明的现场、混音等高风险版本。缺失时长仍参与判断。只有一个符合条件的录音时才自动确认，其他关联保留为候选。自动确认数按音源关联统计，同一录音可对应多个 ID。
3. 关联确认和播放权限分开判断。只有确认关联、`visible=true` 且两个标识有效，录音才进入可播放列表。官方 App 能播放相同 ID 仍可能遇到 CLI 权限限制。实际播放还需要当前账号授权。

### 数据库检查

```cmd
docker compose exec postgres psql -X -U music -d music_agent
```

进入 psql 后执行以下查询。

```sql
SELECT title, artist, album, duration_ms, has_matched_source
FROM catalog.track_cards ORDER BY title, duration_ms;

SELECT original_id, title, artist_credits->0->>'name' AS artist,
       duration_ms, visible, fetched_at
FROM catalog.source_tracks WHERE provider = 'netease' ORDER BY original_id;

SELECT r.mbid, r.title, c.artist, c.album, r.duration_ms,
       s.original_id, s.title, s.artist_credits, s.duration_ms, s.visible,
       m.method, m.status
FROM catalog.source_matches m
JOIN catalog.recordings r ON r.id = m.recording_id
JOIN catalog.track_cards c ON c.id = r.id
JOIN catalog.source_tracks s ON s.id = m.source_id
ORDER BY m.status, r.mbid, s.original_id;
```

核对上面的第三个查询，确认艺人、专辑、录音版本和时长一致后，可在 psql 中逐条审核。将两行占位符换成查询返回的实际值。

```sql
\set mbid '录音的完整 MBID'
\set ncm_id '网易云 original_id'
UPDATE catalog.source_matches m
SET status = 'confirmed', reviewed_at = now(), reason = '人工核对录音版本'
FROM catalog.recordings r, catalog.source_tracks s
WHERE r.id = m.recording_id AND s.id = m.source_id
  AND r.mbid = :'mbid'::uuid AND s.provider = 'netease'
  AND s.original_id = :'ncm_id' AND m.status = 'candidate'
RETURNING m.recording_id, m.source_id, m.status;
```

预期更新一行。若更新零行，检查 ID 和当前状态。唯一约束报错说明该音源已确认给其他录音。确认关联只标识版本相符，播放时仍需检查当前授权、visible 和平台 ID。不要把不匹配的两首歌强制绑定。

使用 `\q` 退出 psql。若未配置自动确认或平台没有对应版本，曲库可能只有候选或独立网易云歌曲。

## 歌词批量缓存

先完成曲库导入及 [003 迁移](MUSIC_CATALOG.md#快速初始化)。在项目根目录使用运行后端的同一 Windows 用户和 Python 环境。建议先预览，再小批量试抓。

```cmd
python api\scripts\backfill_lyrics.py
python api\scripts\backfill_lyrics.py --visible-only --limit 3 --apply
```

默认递归读取 `api\exports`，用 `--exports api\exports\batch01` 指定批次，也可传单个 JSON。项目网易云导出取 `tracks[].encryptedId`，官方搜索响应取 `data.records[].id`。按 originalId 去重且与已入库音源的加密 ID 核对，跳过 MusicBrainz 文件和未入库或 ID 不符的歌曲。不会新增音源、自动匹配录音或改变播放权限。

- 默认预览不调用 CLI，不写数据库。`--apply` 逐首请求并提交。去掉 `--visible-only` 会处理所有匹配音源，包括不可播放的版本，仅请求歌词。播放接口仍检查 visible。
- `--original-id 1323035774` 指定单首，`--limit 3` 限制本次请求数，`--interval 2` 设置请求间隔为两秒，默认一秒。
- 已缓存歌词有效期 30 天，明确无歌词或纯音乐为 1 天。重复运行跳过有效缓存，`--force` 可刷新。单首失败继续处理，登录失效、命令不可用或限流时中止，已提交的结果保留。
- 查看缓存时可直接执行以下 SQL，检查四种歌词的字符数和更新时间。

```sql
SELECT s.original_id, s.title, length(l.lyric) AS original_chars,
       length(l.trans_lyric) AS translated_chars, length(l.txt_lyric) AS text_chars,
       length(l.roma_lyric) AS romanized_chars, l.no_lyric, l.pure_music, l.fetched_at
FROM catalog.source_lyrics l JOIN catalog.source_tracks s ON s.id=l.source_id
ORDER BY l.fetched_at DESC LIMIT 20;
```

## 缓存和故障排查

- Windows 有 D 盘时，FastAPI 和预热脚本默认共用 `D:\MA_cache`。没有 D 盘时使用 `%LOCALAPPDATA%\MusicAgent\covers`。可在根目录 .env 设置 `COVER_CACHE_DIR=D:/MA_cache` 覆盖默认值，重启后端生效。目录只存封面和缺图标记。图片有效期为 30 天，404 标记有效期为 30 分钟，有效期结束后在下次访问时刷新。浏览器可复用 1 天。
- 播放仅提交站内 ID。官方 CLI 处理授权，后端首次播放配置 mpv，优先用 Windows 的 ncm-mpv 管道读取进度和控制暂停、继续与跳转。播放权限和实际启动时间仍由平台、网络和本机播放器影响。
- 登录目录拒绝访问时，先使用之前扫码成功的 Windows 用户终端。也可在新 CMD 中运行下面命令创建独立会话，再用同一窗口启动后端。需要长期使用时把实际绝对路径填入 .env。不要将登录目录放入项目。

```cmd
set "NCM_PROFILE_ROOT=%LOCALAPPDATA%\MusicAgentDesktop"
python api\scripts\probe_netease.py --login
```

- 测试可运行 `python -m pytest api\scripts -q`。数据库测试需用环境变量 CATALOG_TEST_DATABASE_URL 单独指定执行过 001、002 和 003 迁移的测试库，否则跳过。
