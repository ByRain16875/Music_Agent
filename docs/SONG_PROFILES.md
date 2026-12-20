# 用 TokenHub 补全录音属性

已有同学导出的曲库时，直接按[离线迁移说明](MIGRATION.md)导入，无需再次调用模型。要为新歌生成标签，先导入曲库和[补采资料](METADATA_BACKFILL.md)，再执行下列步骤。

## 快速开始

在项目根目录运行。`.env` 保留 `DATABASE_URL`，增加以下配置。密钥填在本机，使用广州地域，在腾讯云控制台开通[联网搜索](https://cloud.tencent.com/document/product/1823/132358)。此流程不需要独立的网页搜索或网页抓取插件。

```dotenv
TOKENHUB_API_KEY=
TOKENHUB_REGION=guangzhou
TOKENHUB_SEARCH_MODEL=deepseek-v4.1-flash-1017
TOKENHUB_MODEL=deepseek-v4.1-flash-1017
```

1. **先预览**。不发送请求。检查歌曲、版本、歌词和专辑介绍字数。

```powershell
.\api\.venv\Scripts\python.exe api\scripts\enrich_song_profiles.py --db-context --web-search lite --limit 1
```

2. **实测一首**。`--apply` 会消耗模型及联网搜索额度。`--require-web` 要求至少一个属性引用网页，无摘要时停止。默认不自动重试。下例指定 M83《Midnight City》，已命中缓存会跳过。

```powershell
.\api\.venv\Scripts\python.exe api\scripts\enrich_song_profiles.py --db-context --web-search lite --mbid e83bc6ba-eff9-412c-8c11-5153672f25e7 --require-web --retries 0 --apply
```

3. **小批量补全**。`--limit 5` 会取接下来的 5 首未缓存录音。下例累计达到 5 次搜索或 30,000 token 后不再开始下一首。不带 `--require-web` 时，无网页摘要也会用本地资料标注。只重测某首时用 `--mbid` 指定，已有缓存时加 `--force` 会重复计费。

```powershell
.\api\.venv\Scripts\python.exe api\scripts\enrich_song_profiles.py --db-context --web-search lite --limit 5 --search-budget 5 --token-budget 30000 --apply
```

4. **离线入库**。在已有曲库上补齐 SQL 版本，导入当前配置匹配的结果。此步骤不调用模型。

```powershell
.\api\.venv\Scripts\python.exe api\migration\init_db.py
.\api\.venv\Scripts\python.exe api\scripts\enrich_song_profiles.py --db-context --web-search lite --import-db
```

缓存位于 `api/exports/generated/song_profiles/scene-v2/<录音 MBID>/<输入摘要>.json`。生成和入库保持相同的模型、搜索模式、资料和路径。改模型、提示词或输入通常会产生新缓存。本机 `prior-inputs.json` 可复用本次精简前已核对的结果，需保留索引和原文件。跨环境可通过[整包迁移](MIGRATION.md)直接导入已有标注。

## 控制用量

- 搜索和标注分别发送请求，可以使用同一个模型。搜索只给歌手、曲名和版本或专辑，要求一次查询并附引用，最多输出 320 token。腾讯云当前的 Chat Completions 接口由服务决定内部搜索次数和载入的网页量，提示词无法强制只搜一次。
- 标注保留录音标签和署名，歌词去重后取首尾共最多 360 字符，专辑介绍只取曲名附近最多 220 字符。网页去重后优先选曲名及音乐属性相关的 3 条，每条标题最多 80 字符、摘要最多 360 字符。标注最多输出 640 token。摘要裁剪只减少第二次请求的输入。
- `--search-budget` 和 `--token-budget` 可单独使用，默认不设阈值。两者都在下一首开始前检查，当前歌曲仍可能超额。若服务未报告相应数字，设置该阈值后也会停止续跑。日志按阶段统计输入和输出，包括校验失败响应已报告的用量，实际费用以腾讯云账单为准。
- 只需要歌词情绪和主题时可省略 `--web-search lite` 和 `--search-budget`，每首只调用标注模型。可用 `--web-results 文件路径` 代替联网，提供已核对的单曲资料，格式为 `{"recording_mbid":"…","search_results":[{"url":"https://…","name":"标题","snippet":"摘要"}]}`。

## 最终保留的 9 项属性

以 recording MBID 对齐。下表最后一列来自精简前《Midnight City》的真实联网结果，代表文本估计。缺失单值为 `null`，多值为 `[]`，推荐排序跳过缺失维度。

| 字段 | 用途与取值 | 实测 |
|---|---|---|
| `valence` | 愉悦度，1 低落到 5 愉悦 | 3 |
| `energy` | 感知能量，1 安静到 5 强烈 | 4 |
| `tempo_band` | 速度档，slow、medium、fast | medium |
| `groove` | 律动感，weak、moderate、strong | strong |
| `vocal_presence` | 人声突出度，instrumental、light、prominent | prominent |
| `moods` | 音乐听感情绪，最多 3 项 | dreamy、nostalgic、uplifting |
| `lyrical_moods` | 歌词表达的情绪，最多 3 项 | dreamy、melancholic、nostalgic |
| `themes` | 歌曲主题，最多 3 项 | freedom、life |
| `scenes` | 适合的场景，最多 3 项 | evening、driving、chill |

完整词表和校验规则见[模型接口](../api/scripts/tokenhub_profiles.py)。歌词情绪和音乐听感独立判断。模型没有分析音频，不输出精确 BPM、调性或响度。`lead vocals` 是主唱署名，可作为人声标签的间接依据。音频特征的取舍见[归档分析](METADATA_BACKFILL.md#acousticbrainz-只读探测)。

## 如何确认联网结果有效

[脚本](../api/scripts/enrich_song_profiles.py)只使用服务返回的 `search_results` 中带网址的摘要作为网页依据，不采信搜索模型自由撰写的回答。不会发送账号、个人听歌记录、音频或原始快照。

- `search.usage.web_search_call` 是服务报告的搜索次数，`search.references` 保存候选网址和标题，`search.used_fields` 给出实际引用网页的字段。`profile.evidence` 中 `w1` 等对应网页，`track` 对应单曲资料，`lyrics` 和 `album` 对应歌词和专辑介绍。
- `basis=documented` 表示至少有一项通过校验。`unknown` 表示全部未知。`excluded` 列出因取值无效或依据不足被过滤的字段。单项错误不会抹掉其他合格标签。检索命中不代表内容准确，尤其需要核对翻唱、混音、重制、现场等版本。
- 精简前的 3 份 1017 成功结果合计 60,802 token，其中搜索 47,510。精简版试跑《叫べ》报告 1 次搜索、搜索 6,285 token、标注 831 token。因无可用网页摘要，仅保留歌词情绪和主题。此后搜索提示已调整为简述特征并附引用，仍需验证网页覆盖率。
