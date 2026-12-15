# 音乐数据来源与标识

## 接入平台

| 平台 | 项目使用的数据 | 配置与代码 |
|---|---|---|
| [MusicBrainz](https://musicbrainz.org/doc/MusicBrainz_API/Search/RecordingSearch) | 录音 MBID、艺人署名与别名、发行信息、时长、ISRC 和标签 | [录音搜索](../api/scripts/probe_musicbrainz.py)，无需用户登录 |
| [ListenBrainz](https://listenbrainz.readthedocs.io/en/latest/users/api/popularity.html) | 艺人热门录音的独立听众数和收听次数，用于采集排序 | 可选，在[账号设置](https://listenbrainz.org/settings/)获取 `LISTENBRAINZ_TOKEN`。缺少统计时[按元数据排序](../api/scripts/recording_selection.py) |
| [Cover Art Archive](https://coverartarchive.org/) | 发行版及发行组封面，部分请求会跳转至 Internet Archive | [封面缓存](../api/app/covers.py)，可设置 `COVER_CACHE_DIR` |
| [网易云音乐开放平台](https://developer.music.163.com/) | 歌曲搜索结果、平台 ID、可见性、专辑封面、歌词与授权播放 | [官方 CLI](https://www.npmjs.com/package/@music163/ncm-cli) 使用 `NCM_APP_ID`、`NCM_PRIVATE_KEY` 和本机扫码授权 |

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

1. MusicBrainz 导入读取 `raw_response.recordings[]`。录音的 `id` 是 MBID，同名歌曲的不同录音可以有不同 MBID。
2. 网易云搜索返回 `data.records[].originalId` 和 `data.records[].id`。项目导出为 `tracks[].originalId` 和 `tracks[].encryptedId`。导入脚本据此写入 `catalog.source_tracks`，再生成[匹配关联](MUSIC_CATALOG.md#检查与人工复核)。
3. 歌词单独调用 `ncm-cli song lyric --songId <加密歌曲ID>`，以搜索结果的加密 ID 发起请求。响应中的 `songId` 用于核对。`lyric`、`transLyric`、`txtLyric`、`romalrc` 对应四种歌词，其中音译也兼容 `romaLyric`。
4. 首页要求录音关联已确认、`visible=true`、数字原始 ID 和 32 位十六进制加密 ID。可见性来自采集快照，最终播放取决于当前账号和应用授权。网易云 App 可播或已订阅 VIP 不能保证 CLI 可播。重新登录不会更新旧快照，权限变化后可[补搜并重新导入](CATALOG_IMPORT.md#补搜与指定曲目)。

## 数据使用边界

应用通过官方 CLI 发起播放，音频不入库。封面和歌词分别缓存到本机目录和 PostgreSQL。公开分发或商业使用前应核对各平台对元数据、图片、歌词与播放的授权范围。不要将私钥、登录目录或会话令牌提交到仓库。
