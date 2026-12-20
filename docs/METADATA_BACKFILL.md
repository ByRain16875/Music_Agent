# 音乐资料补采与验收

[建表脚本](../api/sql/005_catalog_enrichment.sql) · [补采入口](../api/scripts/backfill_metadata.py) · [接口适配与字段筛选](../api/scripts/music_metadata.py) · [调研和权限清单](MUSIC_DATA_SOURCES.md)

## 首次使用

在项目根目录的 Windows CMD 中执行。先按[数据库说明](MUSIC_CATALOG.md)建表并导入基础曲库。已有[迁移包](MIGRATION.md)可跳过补采。

```cmd
docker compose up -d postgres
api\.venv\Scripts\python.exe api\migration\init_db.py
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
| wikidata     | 从 MusicBrainz 取得候选 QID，核对反向 MBID。采集中英日韩名称与简述、别名、站点链接、部分非弃用声明及常见分类的可读名称。P18 只存文件名，使用图片前单查授权 |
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

## Wikidata 身份校验

艺人、发行组、录音、发行版依次核对 P434、P436、P4404、P5813。单个直接链接允许缺少反向属性，反向 ID 矛盾时不写入。有重定向时校验 API 返回的来源和目标，并要求反向 MBID 一致。多个链接只接受唯一反向匹配的实体。缺失或冲突项单独列出，其他有效项仍能提交。返回非零状态时查看输出的 MBID 和候选 QID，核对后按 `--kind` 和 `--mbid` 重试。

例如 JIHYO 的 Q23012146 重定向到 Q22774055，保存的 `data.source_qids` 保留原始候选，`data.id` 保存实际实体。发行组 twicetagram 的两个候选中只有 Q42129371 反向指向本组，Q44501916 对应另一发行组。缓存按原始候选集合判断，复核上游变更时可加 `--force`。

## 客户端展示

歌手和专辑详情读取本地简介、流派、听众和累计收听次数。专辑统计采用发行组口径。网易云专辑仅从已确认的音源匹配中选取，优先使用唯一的 MusicBrainz 发行版直链。缺少直链时仅接受同名且命中至少两条不同录音、超过该发行版录音半数的唯一候选。此回退属于推断，不能证明版次完全相同。来源不明时回退到 Wikidata 或原目录说明。

歌曲列表和歌词页的“歌曲资料”按钮按需读取录音别名、首次发行、创作署名、直接流派及 ListenBrainz 最近一次有数据的统计。艺人或发行组风格不会作为单曲事实展示。缺失字段隐藏。展示无需联网抓取。

## AcousticBrainz 只读探测

激活后端虚拟环境后，在项目根目录的 CMD 中执行，将示例路径替换为解压位置。

```cmd
python api\scripts\probe_acousticbrainz.py "D:\archive\highlevel\00\0\00000baf-9215-483a-8900-93756eaf1cfc-0.json"
python api\scripts\probe_acousticbrainz.py "D:\archive\highlevel"
```

### 两份归档样本的筛选依据

两份样本都指向 In Extremo 的《Como Poden》，录音 MBID 为 `00000baf-9215-483a-8900-93756eaf1cfc`，提交编号 0，音频校验值一致，时长约 201.85 秒。以下是这对文件的字段分类，其他版本或提交可能缺项。样本用于确定哪些维度值得保留，生成脚本无需加载归档。

| 分组 | 样本里包含的信息 | 取舍 |
|---|---|---|
| highlevel 情绪 | `mood_happy/sad/relaxed/aggressive/party`、`moods_mirex` 聚类 | 参考独立情绪分数，派对归入场景。聚类编号缺少直观释义，不直接展示 |
| highlevel 节奏与人声 | `danceability`、`ismir04_rhythm`、`voice_instrumental`、`gender` | 保留律动感与人声突出度。舞种分类覆盖有限，声音性别分类不用于推断艺人身份 |
| highlevel 音色与调性 | `mood_acoustic`、`mood_electronic`、`timbre` 明暗、`tonal_atonal` | 可用于后续音色相似检索。原声与电子可以并存，先不让文本模型标注 |
| highlevel 流派 | `genre_dortmund/electronic/rosamerica/tzanetakis` 四套分类体系 | 口径不一致，沿用库内有来源的流派证据 |
| rhythm 共 13 项 | BPM、两个速度峰及权重和离散度、节拍数量与位置、节拍响度与频带比例、起音率、可舞性 | 先标感知速度和律动。跑步配速、卡点或混音需要真实节拍分析 |
| tonal 共 16 项 | 主音、大小调、调性强度、和弦分布与变化率、HPCP 音级特征、调音频率与偏差 | 保留给未来的和声检索与转场。小调无法单独决定悲伤程度 |
| lowlevel 共 47 项 | 响度、动态复杂度、静音率、粗糙度与音高显著性、频谱能量和形态、过零率、Bark/ERB/Mel 频带、MFCC/GFCC 等统计量和向量 | 有匹配音频时可做相似检索。文本模型不生成这些数值，感知能量也不能代替响度 |
| metadata | 音频属性、文件标签、分析工具和模型版本 | 用于核对录音、时长与分析来源，避免重复建档 |

**读数示例**

- 高层共 18 个分类器。放松、快乐、悲伤、激烈、派对的正类得分分别约为 0.809、0.457、0.066、0、0.007。取 `highlevel.mood_sad.all.sad`，获胜类别 `not_sad` 的 `probability` 为 0.934。各模型独立，不能将这些分数当作互斥分布或直接相减换算愉悦度。
- 高层 `danceable` 约 0.9999，但派对分很低。纯器乐得分约 0.509，接近二分类边界，强行贴纯音乐标签容易误导。电子、原声、明亮分约 0.680、0、0.383。
- 低层约 97 BPM，起音率约每秒 3.73 次，`rhythm.danceability` 约 1.348，和高层可舞分类分数量纲不同。估计为 A 小调，强度约 0.742。动态复杂度约 2.21，`average_loudness` 约 0.955，不能按 LUFS 解读。

[2022 年样本](https://data.metabrainz.org/pub/musicbrainz/acousticbrainz/dumps/acousticbrainz-sample-json-20220623/)在本机的高低层目录各有 100,000 份 JSON、88,816 个不同录音 MBID。分别按文件名与当前 350 条录音求交集，均命中 0 条。这个数字只反映样本。全量归档仍可能覆盖部分旧歌，后续可按发行年代和地区抽查，避免把历史样本当作新歌覆盖率。

[归档检查脚本](../api/scripts/probe_acousticbrainz.py)接受单个高层或低层 JSON，离线读取关键字段。传入解压后的目录则连接曲库，按文件名求交集，仅解析命中的 JSON。

当前项目采用[九项文本标注](SONG_PROFILES.md)。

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
