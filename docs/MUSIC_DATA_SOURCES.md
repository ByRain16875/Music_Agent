# 音乐数据来源与标识

## 接入平台

| 平台 | 项目使用的数据 | 配置与代码 |
|---|---|---|
| [MusicBrainz](https://musicbrainz.org/doc/MusicBrainz_API) | 艺人署名与别名、专辑发行组、发行版、盘号、曲序、录音 MBID、时长、ISRC 和标签 | [专辑采集](../api/scripts/album_selection.py)和[录音搜索](../api/scripts/probe_musicbrainz.py)，无需用户登录 |
| [ListenBrainz](https://listenbrainz.readthedocs.io/en/latest/users/api/popularity.html) | 按发行组 MBID 对齐专辑听众数和收听次数，用于热门与综合排序。录音热度另用于网易云补搜顺序 | 在[账号设置](https://listenbrainz.org/settings/)获取 `LISTENBRAINZ_TOKEN`，默认最新发行模式无需配置 |
| [Cover Art Archive](https://coverartarchive.org/) | 发行版及发行组封面，部分请求会跳转至 Internet Archive | [封面缓存](../api/app/covers.py)，可设置 `COVER_CACHE_DIR` |
| [网易云音乐开放平台](https://developer.music.163.com/) | 歌曲搜索结果、平台 ID、可见性、专辑封面、歌词与授权播放 | [官方 CLI](https://www.npmjs.com/package/@music163/ncm-cli) 使用 `NCM_APP_ID`、`NCM_PRIVATE_KEY` 和本机扫码授权 |
| [Wikidata](https://www.wikidata.org/wiki/Wikidata:Data_access) | 通过 MusicBrainz 标识关联艺人、专辑资料 | [资料补采](METADATA_BACKFILL.md) |
| [腾讯云 TokenHub](https://cloud.tencent.com/document/product/1823/132358) | 结合联网资料和歌词辅助标注录音属性 | [标注说明](SONG_PROFILES.md) |

声线的收藏、收听历史、队列和歌单来自本地账号操作，不会自动同步到网易云。ListenBrainz 的热度数据只代表该平台样本。

## 单曲验证

按[探针说明](../api/scripts/README.md)安装依赖并激活 Python 环境。在项目根目录用 Windows CMD 执行。

```cmd
python api\scripts\probe_musicbrainz.py --artist "M83" --title "Midnight City"
python api\scripts\probe_netease.py --check-login
python api\scripts\probe_netease.py --keyword "Midnight City M83"
```

未登录时加 `--login` 扫码。核对结果版本和可见性后，用 `--play N --seconds 8` 试听本次搜索的第 N 条结果，序号从 1 开始。探针会在 `api\exports` 生成 JSON。[批量采集与导入](CATALOG_IMPORT.md)

## 跨平台对齐

1. MusicBrainz 导入读取 `raw_response.recordings[]`。专辑快照中每行对应一个曲位，录音的 `id` 是 MBID，同名歌曲的不同录音可以有不同 MBID。
2. 网易云搜索返回 `data.records[].originalId` 和 `data.records[].id`。项目导出为 `tracks[].originalId` 和 `tracks[].encryptedId`。导入脚本据此写入 `catalog.source_tracks`，再生成[匹配关联](MUSIC_CATALOG.md#检查与人工复核)。
3. 歌词单独调用 `ncm-cli song lyric --songId <加密歌曲ID>`，以搜索结果的加密 ID 发起请求。响应中的 `songId` 用于核对。`lyric`、`transLyric`、`txtLyric`、`romalrc` 对应四种歌词，其中音译也兼容 `romaLyric`。
4. 首页要求录音关联已确认、`visible=true`、数字原始 ID 和 32 位十六进制加密 ID。可见性来自采集快照，最终播放取决于当前账号和应用授权。网易云 App 可播或已订阅 VIP 不能保证 CLI 可播。重新登录不会更新旧快照，权限变化后可[补搜并重新导入](CATALOG_IMPORT.md#补搜与指定曲目)。

## 数据使用边界

应用通过官方 CLI 发起播放，音频不入库。封面和歌词分别缓存到本机目录和 PostgreSQL。公开分发或商业使用前应核对各平台对元数据、图片、歌词与播放的授权范围。不要将私钥、登录目录或会话令牌提交到仓库。

## 接入其他来源前的检查

每接入一个来源填写一行权限台账。

| 数据源和接口 | 字段或资源 | 读取与批量额度 | 缓存期限和删除 | 展示与署名 | 分析和向量化 | 发给第三方模型 | 训练 | 商用和再分发 | 条款链接、核验日期和结论 |
|---|---|---|---|---|---|---|---|---|---|
| 待填 | 待填 | 待确认 | 待确认 | 待确认 | 待确认 | 待确认 | 待确认 | 待确认 | 待填 |

每项填允许、禁止、待确认或不适用，附适用范围。未知用途先停在已获许可的环节。台账不记录密钥、令牌或账号详情。尤其要单独确认歌词全文缓存、歌词向量化、外部 LLM 处理和音频分析。

- [MusicBrainz 数据许可](https://wiki.musicbrainz.org/MusicBrainz_Database) 核心数据 CC0。标签、流派关联、评分等补充数据适用 [CC BY-NC-SA 3.0](https://wiki.musicbrainz.org/About/Data_License) 记录来源及许可，按要求署名和相同方式共享。商业接入前联系 MetaBrainz 确认数据及服务许可
- [Last.fm API 条款](https://www.last.fm/api/tos) 当前通用条款对本用途要求有效 Pro，限制批量建库且禁止使用 API 数据及派生数据训练或开发 AI、机器学习模型 本轮排除。单独发行的数据集逐份核查许可证

## 存储与验收约定

- 原始证据与计算结果分开。每条证据保留实体类型、实体 ID、原始值、规范值、原始来源、查询渠道、来源 ID、票数、时间、许可标识。推断结果另记方法、输入版本与置信度。票数不直接等于置信度。
- 区分直接标注、发行组参考和艺人参考。展示推荐理由时写明依据，艺人风格不能证明某首歌的节奏、语言或适用场景。
- 以来源、实体、特征和版本控制重复写入。失败保留上次成功值，区分无数据、无权限、限流、超时、错配、人工拒绝。只保留许可允许保存的响应字段。
- 回归检查包括重跑不重复、旧快照补写不覆盖人工复核、同名与现场版不误合并、缺失标签不等于不喜欢、播放失败不算跳过，以及重新导入后历史行为仍能关联。
