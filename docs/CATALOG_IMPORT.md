# 曲库采集、导入与缓存

在项目根目录用 Windows CMD 执行。首次使用先完成[数据库迁移](MUSIC_CATALOG.md#快速初始化)和[网易云 CLI 配置](../api/scripts/README.md)。已有导出可直接从导入步骤开始，日常更新无需清库。

```cmd
call api\.venv\Scripts\activate.bat
python api\scripts\probe_netease.py --check-login
```

未登录时运行 `python api\scripts\probe_netease.py --login`。只采集 MusicBrainz 元数据时可跳过授权，去掉采集命令中的 `--netease`。

## 按艺人采集

下面的命令为两位艺人各选最多 10 条录音，共发起最多 20 次网易云关键词搜索。每个关键词最多保留 5 个音源，按 `originalId` 去重。

```cmd
python api\scripts\collect_catalog.py --artist "TWICE" --artist "M83" --per-artist 10 --netease 20 --out api\exports\batch01
```

| 参数 | 默认值 | 作用 |
|---|---:|---|
| `--pages`、`--limit` | 1、25 | 每类 MusicBrainz 查询的页数和每页条数，单页最多 100 |
| `--per-artist` | 10 | 按艺人采集或从旧录音补搜时的每位录音上限 |
| `--originals`、`--variants` | 1、0 | 每个基础歌名保留的普通版本和改编版本上限 |
| `--netease`、`--netease-batch` | 0、20 | 本次新增搜索上限、每个网易云 JSON 合并的搜索次数 |
| `--interval`、`--retries` | 5、5 | 请求间隔秒数、MusicBrainz 每页失败后的重试次数 |

**续抓**时重跑原命令，已完成的文件、分页和网易云关键词会复用。达到搜索上限或出现临时网络错误时也可按此方式继续。需要重新采集或更换热度排序时，使用新输出目录。

## 预演与提交

`import_catalog.py` 接受多个文件或目录，只扫描目录第一层的 JSON。默认在事务中预演并回滚。先核对目标库及数量，再加 `--apply` 提交。

```cmd
python api\scripts\import_catalog.py api\exports\batch01 --auto-confirm
python api\scripts\import_catalog.py api\exports\batch01 --auto-confirm --apply
```

- `--limit 5` 在导入时表示每个文件只读前 5 条。旧快照不会覆盖较新的数据。
- `--auto-confirm` 尝试确认唯一且相容的关联，已有确认和拒绝决定会保留。需要全部人工复核时，两条命令都去掉此参数。
- 提交后可在[数据库中核对匹配结果](MUSIC_CATALOG.md#检查与人工复核)。首页为空时，在探索页取消“仅显示可播放歌曲”，检查关联状态和网易云可见性。

## 补搜与指定曲目

已有 MusicBrainz 导出时，`--from-mb` 可以只补搜网易云。可选的 `--prefer-visible` 参考旧导出的可见性和时长排序。下例同时导入原录音和补搜结果。

```cmd
python api\scripts\collect_catalog.py --from-mb api\exports\batch01 --prefer-visible api\exports\batch01 --per-artist 10 --netease 20 --out api\exports\refresh01
python api\scripts\import_catalog.py api\exports\batch01 api\exports\refresh01 --auto-confirm
python api\scripts\import_catalog.py api\exports\batch01 api\exports\refresh01 --auto-confirm --apply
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

**以下命令不可撤销。** 仅在确认数据可丢弃时运行。它会清空本机 5432 端口 `music_agent` 的 14 张曲库业务表，包括审核和歌词缓存，然后递归永久删除 `api\exports` 中的全部 JSON。两步分别执行，不生成备份。账号数据保留，但旧收藏和歌单的歌曲 ID 可能失效。需要全新采集时换用新目录，避免复用旧的 `.partial` 文件。

```cmd
python api\scripts\reset_catalog.py --apply
```
