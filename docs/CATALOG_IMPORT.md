# 曲库采集、导入与缓存

在项目根目录用 Windows CMD 执行。首次使用先完成[数据库迁移](MUSIC_CATALOG.md#快速初始化)和[网易云 CLI 配置](../api/scripts/README.md)。已有导出可直接从导入步骤开始，日常更新无需清库。

```cmd
uv sync --project api
call api\.venv\Scripts\activate.bat
python api\scripts\probe_netease.py --check-login
```

未登录时运行 `python api\scripts\probe_netease.py --login`。只采集 MusicBrainz 元数据时可跳过授权，去掉采集命令中的 `--netease`。

## 按艺人采集

脚本先按名称或别名定位 MusicBrainz 艺人，终端会打印艺人名、消歧说明和 MBID，遇到同名艺人时请核对。每个 Album 发行组选择一个正式发行版，优先普通版和较早发行的版本。默认包含该艺人名下的 Album + Soundtrack，跳过现场、混音、精选和 DJ 混音专辑，不采集单曲和 EP。

`--limit 50` 表示每位艺人累计至少 50 个曲位后停止开启下一张专辑。若前四张共 43 首、第五张有 9 首，就保留全部 52 首。多碟按盘号和曲序保存，合作曲、同名曲和缺少 ISRC 的曲目均保留。符合条件的专辑不足时只收已有专辑。

```cmd
python api\scripts\collect_catalog.py --artist "TWICE" --limit 50 --out api\exports\albums01
python api\scripts\collect_catalog.py --artist "TWICE" --sort popular --limit 50 --out api\exports\popular01
python api\scripts\collect_catalog.py --artist "TWICE" --sort balanced --limit 50 --out api\exports\balanced01
```

以上三条任选一条，导入时使用对应目录。`--sort` 仅决定按艺人采集时的专辑顺序，不改变曲序、CSV 指定歌名搜索或已有快照的补搜顺序。

| 模式 | 排序规则 |
|---|---|
| `newest`（默认） | 按首次发行时间从新到旧 |
| `popular` | 先比较 ListenBrainz 发行组独立听众数，同人数时比较收听次数，再比较发行时间 |
| `balanced` | 60% 热度 + 40% 新近程度。听众数除以候选专辑最高听众数，发行日期按不同日期从旧到新等距映射到 0–1。缺失的分项记 0 |

后两种模式需要在根目录 `.env` 设置 [LISTENBRAINZ_TOKEN](https://listenbrainz.org/settings/)。接口请求失败时保留断点，成功但没有任何候选专辑的听众统计时提示并按最新发行优先采集。不同模式分开缓存，续抓沿用原热度数据。如需刷新热度，请换新目录。

可重复传入 `--artist`。同时补搜网易云时加 `--netease 60`，本次最多新增 60 次关键词搜索，每个关键词最多保留 5 个音源，按 `originalId` 去重。音源搜索预算独立于专辑完整性，可重复运行继续补搜。

| 参数 | 默认值 | 作用 |
|---|---:|---|
| `--limit`、`--pages` | 未指定、1 | 显式指定 limit 时以两者乘积为目标。CSV 指定歌名时按页搜索录音，默认每页 25 条，最多 100 条 |
| `--per-artist` | 未指定 | 单独指定时作为每位艺人的目标，与 limit 同时指定时取较小值。两者都省略时按艺人采集目标为 10 首 |
| `--originals`、`--variants` | 1、0 | 同名普通专辑组和特殊专辑组的数量上限。指定歌名或补搜旧录音时仍按歌曲版本筛选 |
| `--netease`、`--netease-batch` | 0、20 | 本次新增搜索上限、每个网易云 JSON 合并的搜索次数 |
| `--interval`、`--retries` | 5、5 | 请求间隔秒数、MusicBrainz 每页失败后的重试次数 |

**续抓**时重跑原命令，已完成的文件、分页和网易云关键词会复用。达到搜索上限或出现临时网络错误时也可按此方式继续。需要重新采集时，使用新输出目录。

## 预演与提交

`import_catalog.py` 接受多个文件或目录，只扫描目录第一层的 JSON。默认在事务中预演并回滚。先核对目标库及数量，再加 `--apply` 提交。

```cmd
python api\scripts\import_catalog.py api\exports\albums01 --auto-confirm
python api\scripts\import_catalog.py api\exports\albums01 --auto-confirm --apply
```

- `--limit 5` 导入每个文件前 5 条，专辑快照会补齐第 5 首所在的整张专辑。录音按 MBID 去重，各专辑的曲位独立保存。旧录音快照仍可导入，已有数据不会自动清理。
- `--auto-confirm` 尝试确认唯一且相容的关联，已有确认和拒绝决定会保留。需要全部人工复核时，两条命令都去掉此参数。
- 提交后可在[数据库中核对匹配结果](MUSIC_CATALOG.md#检查与人工复核)。首页为空时，在探索页取消“仅显示可播放歌曲”，检查关联状态和网易云可见性。

## 补搜与指定曲目

中文搜索用 OpenCC 统一简繁。艺人输入名与主唱署名或别名一致时优先用输入名，合作曲按实际主唱处理。原始歌名和版本标记保留。日志分别列出搜索返回、同名、同名同艺人及保留的可见条数，可以区分接口无结果、歌名差异和艺人差异。旧目录中已完成的关键词会跳过，重新验证时用新输出目录。


已有 MusicBrainz 导出时，`--from-mb` 可以只补搜网易云。专辑快照默认按全部曲目补搜，显式指定数量时按整张专辑收尾。旧录音快照默认每位艺人取 10 首。可选的 `--prefer-visible` 参考旧导出的可见性和时长排序。下例同时导入原录音和补搜结果。

```cmd
python api\scripts\collect_catalog.py --from-mb api\exports\albums01 --prefer-visible api\exports\albums01 --per-artist 10 --netease 20 --out api\exports\refresh01
python api\scripts\import_catalog.py api\exports\albums01 api\exports\refresh01 --auto-confirm
python api\scripts\import_catalog.py api\exports\albums01 api\exports\refresh01 --auto-confirm --apply
```

批量指定曲目时，将以下内容保存为 UTF-8 文件 `api\exports\seeds.csv`。`artist` 必填，`title` 留空时按歌手采集。

```csv
artist,title
TWICE,YES or YES
M83,Midnight City
刘森,
```

```cmd
python api\scripts\collect_catalog.py --csv api\exports\seeds.csv --netease 20 --out api\exports\playlist01
```

将预演和提交命令中的目录换成 `api\exports\playlist01` 即可导入。

## 封面缓存

第一条命令校验并补写缺失的封面链接，第二条预热缩略图。已有链接时只需运行第二条。

```cmd
python api\scripts\backfill_covers.py --apply --limit 100
python api\scripts\backfill_covers.py --warm --limit 500
```

Windows 默认使用 `D:\MA_cache`，无 D 盘时使用 `%LOCALAPPDATA%\MusicAgent\covers`。可在根目录 `.env` 设置 `COVER_CACHE_DIR` 为绝对路径，重启后端生效。此目录不存歌曲音频。

## 歌词批量缓存

先导入音源。脚本默认递归扫描 `api\exports`，按 `originalId` 去重并核对加密 ID。以下命令依次执行预览、试抓三首可见音源和补齐所有已匹配导出 ID 的音源。

```cmd
python api\scripts\backfill_lyrics.py
python api\scripts\backfill_lyrics.py --visible-only --limit 3 --apply
python api\scripts\backfill_lyrics.py --apply
```

如需强制刷新单首，可指定批次及网易云数字 ID。

```cmd
python api\scripts\backfill_lyrics.py --exports api\exports\batch01 --original-id 1323035774 --force --apply
```

`--exports` 也可指定单个 JSON。`--interval` 默认 1 秒。成功后逐首提交，重跑会跳过有效缓存。获取歌词不会改变播放权限。[歌词缓存查询](MUSIC_CATALOG.md#歌词缓存)

## 可选清库

先停止采集、导入、后端和桌面端，保留 PostgreSQL 运行。下面的命令只预览目标和数量。

```cmd
python api\scripts\reset_catalog.py
```

**以下命令不可撤销。** 仅在确认数据可丢弃时运行。它会在同一事务中清空本机 5432 端口 `music_agent` 的曲库业务表（包括审核和歌词缓存），以及**所有账号的歌单、收藏、播放历史和播放队列**。账号、资料、偏好和登录会话保留。事务提交后删除 `api\exports` 的原始采集 JSON。保留 `catalog`、`extra`、`lyrics`、`pics`、`generated` 和 ZIP。可事先[导出曲库](MIGRATION.md)，账号行为不在备份范围。需要全新采集时换用新目录，避免复用旧的 `.partial` 文件。

```cmd
python api\scripts\reset_catalog.py --apply
```
