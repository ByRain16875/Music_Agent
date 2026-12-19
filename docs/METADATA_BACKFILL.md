# 音乐资料补采与验收

[建表脚本](../api/migrations/005_catalog_enrichment.sql) · [补采入口](../api/scripts/backfill_metadata.py) · [接口适配与字段筛选](../api/scripts/music_metadata.py) · [调研和权限清单](MUSIC_ENRICHMENT_PLAN.md)

## 首次使用

在项目根目录的 Windows CMD 中执行。先按[数据库说明](MUSIC_CATALOG.md)准备已有 001–004 的库并导入曲库。确认 Compose 的目标库和后端 `DATABASE_URL` 相同。只需要升级一次，重复运行 005 不会清空数据。

```cmd
docker compose up -d postgres
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\005_catalog_enrichment.sql
call api\.venv\Scripts\activate.bat
python api\scripts\backfill_metadata.py --source listenbrainz
python api\scripts\backfill_metadata.py --source listenbrainz --kind recording --limit 3 --probe
```

- 不加开关只查询计划。加 `--probe` 发请求并统计有效字段，不写业务库。MusicBrainz 仍会更新本机限速时间戳。加 `--apply` 才保存。
- 默认每层最多 5 条。指定 `--kind` 只处理该层，指定 `--mbid` 只取本地已有实体。范围为全部已导入曲库，含当前不可播录音。网易云按已确认音源的专辑去重。
- 缺省跳过已保存项。热度每天按 UTC 写一份，别名取最新非空本地快照。其他来源用 `--force` 主动刷新。失败批次无写入，已提交批次保留。重跑会从未完成项开始。单批错误可用 `--mbid` 定位。
- `--probe` 不保留结果，紧接着执行 `--apply` 将再次调用。Wikidata 依赖已入库的 MusicBrainz 关系。若没有 QID，跳过该实体。脚本不按名称猜测匹配。

## 分来源执行

以下为写入示例，按需选择。当前目标为小规模验证，可以分次增加 `--limit`。脚本不改动原始录音、音源匹配、账号、歌单和播放历史。

```cmd
python api\scripts\backfill_metadata.py --source mb_snapshot --limit 500 --apply
python api\scripts\backfill_metadata.py --source listenbrainz --limit 500 --apply
python api\scripts\backfill_metadata.py --source popularity --limit 500 --apply
python api\scripts\backfill_metadata.py --source musicbrainz --kind artist --limit 10 --apply
python api\scripts\backfill_metadata.py --source musicbrainz --kind release_group --limit 10 --apply
python api\scripts\backfill_metadata.py --source musicbrainz --kind release --limit 10 --apply
python api\scripts\backfill_metadata.py --source musicbrainz --kind recording --limit 50 --apply
python api\scripts\backfill_metadata.py --source wikidata --limit 10 --apply
```

| 来源         | 采集和对齐方式                                                                                                                                                                                                               |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| mb_snapshot  | 在 `api/exports` 或 `--exports` 指定目录递归读取 `musicbrainz_*.json`，按录音 MBID 补别名。无需清库或回放音源匹配                                                                                                            |
| listenbrainz | 每批最多 25 个 MBID。按录音取歌曲资料、艺人和标签，按发行组另查专辑标签，避免把别的发行版标签写到当前专辑。外部返回的发行版仅供参考                                                                                          |
| popularity   | 每批最多 25 个 MBID，支持 recording、artist、release_group。按 ID 对齐响应，保留空计数。数据来自 ListenBrainz 全站样本                                                                                                       |
| musicbrainz  | 逐实体查询，复用现有跨进程限速和重试。艺人活动时间、地区、成员关系，发行组类型和流派，发行版厂牌、条码、文字语言，录音别名、ISRC、表演者和作品创作关系。发行版文字语言不能直接当演唱语言                                     |
| wikidata     | 从 MusicBrainz 的 Wikidata 关系提取唯一 QID。若有对应反向 MBID，检查 P434、P436、P4404 或 P5813。采集中英日韩名称与简述、别名、站点链接、部分非弃用声明及常见分类的可读名称。P18 只存文件名，使用图片前单查授权              |
| netease      | 只调用官方 `album get --descFlag true`。按平台数字 ID 和加密 ID 双重核验，保存专辑名、语言、公司、可空流派、译名、别名、简介、长介绍、发行毫秒时间、公开艺人署名和封面。过滤 subed、extMap，不读取用户收听、收藏或个性化推荐 |

网易云默认沿用项目的专用授权目录。若已在系统默认 CLI 中验证专辑接口，可显式指定 `--default-cli` 使用该配置，脚本不会自动切换。示例中的 `--album-id` 为数字原始 ID，加密 ID 从已确认音源取得。首次使用任选一种预演。

```cmd
python api\scripts\backfill_metadata.py --source netease --album-id 34780579 --probe
python api\scripts\backfill_metadata.py --source netease --album-id 34780579 --default-cli --probe
python api\scripts\backfill_metadata.py --source netease --default-cli --limit 5 --apply
```

按当前应用调研结果每日额度 5000 次，由播放、搜索、歌词等共用。脚本限制本次网易云专辑数量且逐张请求，不统计其他进程或当天已用额度。请按剩余额度控制批次。个人开发之外的用途需复核各来源授权。详见[网易云官方技能仓库](https://github.com/NetEase/skills)、[MusicBrainz 数据许可](https://wiki.musicbrainz.org/MusicBrainz_Database)、[ListenBrainz 元数据](https://listenbrainz.readthedocs.io/en/latest/users/api/metadata.html)、[Wikidata 数据访问](https://www.wikidata.org/wiki/Wikidata:Data_access)。

## SQL 验收

`catalog.entity_metadata` 按实体类型、MBID、来源存最新 JSONB。查询标签时使用视图去重，同源票数不相加。`recording_tag_evidence` 用站内代表发行版和实际署名回溯风格依据，保留层级。专辑和艺人证据不要当作录音直接标注。

```sql
SELECT provider,kind,count(*) FROM catalog.entity_metadata GROUP BY 1,2 ORDER BY 1,2;
SELECT kind,count(DISTINCT recording_id) AS with_genre
FROM catalog.recording_tag_evidence WHERE genre_mbid IS NOT NULL GROUP BY kind;

SELECT r.title,e.kind,e.name,e.votes,e.provider
FROM catalog.recording_tag_evidence e JOIN catalog.recordings r ON r.id=e.recording_id
WHERE r.mbid='1007218e-3e59-40c6-8ad0-5d71e28fe6f8' ORDER BY e.kind,e.votes DESC;

SELECT kind,day,count(*) AS sampled,count(listeners) AS measured
FROM catalog.listenbrainz_popularity GROUP BY kind,day ORDER BY day DESC,kind;
SELECT original_id,name,language,company,genre,length(description) AS chars
FROM catalog.netease_albums WHERE original_id='34780579';
SELECT count(DISTINCT recording_id) FROM catalog.recording_aliases;

SELECT m.kind,m.mbid,m.data->>'id' AS qid,m.data#>>'{labels,zh-hans,value}' AS zh,
       m.data->'claims'->'P136' AS genre_ids,m.data->'claim_labels' AS labels
FROM catalog.entity_metadata m WHERE m.provider='wikidata';
```

`catalog.source_album_details` 通过音源内的两个专辑 ID 动态关联网易云专辑。只有确认了版本关系才可把平台资料展示为某个发行版的描述。补采脚本本身不切换前端数据源。

## 隔离库验证记录

本次从本机曲库复制目录结构和目录数据到 PostgreSQL 18 临时库，未复制账号和歌词缓存。真实调用与预览使用的样本如下，覆盖率会随时间和目录变化。

- ListenBrainz 元数据覆盖 350 条录音和 31 个发行组。350 条录音中 68 条有直接标准流派，计入发行组与全部署名艺人参考后共 264 条。342 条录音、23 位艺人、31 个发行组有非空热度。与仅统计首页候选的口径不同。
- MusicBrainz 抽查陈粒、M83、《小梦大半》的发行组和发行版、《Midnight City》和《LIKEY》的录音。Wikidata 验证陈粒、M83 和《小梦大半》发行组。后者的 P136 指向 Q973150，中文标签为华语流行音乐。
- 《小梦大半》网易云专辑原始 ID 为 34780579，返回国语、上海趣果、960 字符的介绍和空流派，关联 10 个平台音源。旧快照为 48 条录音补充别名。
- 重跑已完成任务会跳过已缓存项。数据库测试读取 `CATALOG_TEST_DATABASE_URL`，仅可指向已完成 005 的隔离库。

## 下一轮音频研究

1. **先验证版本匹配和覆盖。** AcousticBrainz 在线高低层接口本次超时。[官方 2022 归档](https://data.metabrainz.org/pub/musicbrainz/acousticbrainz/dumps/)仍提供 [rhythm 和 tonal 特征包](https://data.metabrainz.org/pub/musicbrainz/acousticbrainz/dumps/acousticbrainz-lowlevel-features-20220623/)及 [高层 JSON 样本](https://data.metabrainz.org/pub/musicbrainz/acousticbrainz/dumps/acousticbrainz-sample-json-20220623/)。先确认许可与文件结构，再按 recording MBID 做交集。按年份和语种分组统计，重复提交比较时长与节奏差异。归档无法反映后续发行，未验证本库实际命中率。
2. **BPM 与调性分开验证。** 用有权进行分析的本地音频测试 Essentia 或 librosa，记录音频版本、分析区间、算法和置信度。选含慢歌、快歌、变速和现场版的样本，人工打拍核验，分别报告原始误差与半速或倍速误差。调性记录主音和大小调，不能用小调直接推断悲伤。
3. **情绪使用独立标注。** 每首分别标注听感的愉悦度、唤醒度和歌词情绪，允许未知。先用两人独立标注的小样本评估一致性，再对照有明确授权的预训练模型。模型版本、分值范围与使用许可均明确后再固定表结构。网易云 CLI 播放权限不能直接推导出音频分析权限。
