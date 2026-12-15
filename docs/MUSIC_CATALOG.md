# 声线音乐目录 · PostgreSQL 18 建表设计

前端的 `track.id` 对应一次录音的站内 UUID。首页、收藏、歌单、播放记录和推荐都引用这个 ID。用户从专辑进入时，可额外传入发行曲目 ID 来保留该版封面、曲序和译名。播放时由后端用录音 ID 查找已确认的来源。

## 快速初始化

在项目根目录的 Windows CMD 运行以下命令。等待 pg_isready 报告接受连接后执行迁移和回滚测试。已执行 001、002 的环境只需补跑 003。迁移均可重复运行。

```cmd
cd /d D:\Pro\Music_Agent
docker compose up -d postgres
docker compose exec -T postgres pg_isready -U music -d music_agent
docker compose exec -T postgres psql -X -U music -d music_agent < api\migrations\001_music_catalog.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\002_accounts.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\003_source_lyrics.sql
docker compose exec -T postgres psql -X -U music -d music_agent < api\migrations\tests\catalog.sql
docker compose exec -T postgres psql -X -U music -d music_agent -c "SELECT count(*) FROM catalog.track_cards"
```

## 关系与字段

数据库沿用 Compose 的 `music_agent`，音乐目录独立放在 `catalog`。共 14 张业务表、1 张迁移记录表、1 个展示视图。实体主键由 PostgreSQL 18 的 `uuidv7()` 生成，外部 MBID 在各实体表内唯一。关系表使用复合主键。

```mermaid
erDiagram
    artists ||--o{ artist_aliases : has
    artists ||--o{ recording_artists : credited
    recordings ||--o{ recording_artists : credits
    recordings ||--o{ recording_isrcs : has
    recordings ||--o{ recording_tags : tagged
    artists ||--o{ release_artists : credited
    releases ||--o{ release_artists : credits
    release_groups o|--o{ releases : groups
    releases ||--o{ media : contains
    media ||--o{ release_tracks : lists
    recordings ||--o{ release_tracks : appears
    recordings ||--o{ source_matches : candidates
    source_tracks ||--o{ source_matches : candidates
```

MusicBrainz 以 `mb_qingtian.json` 的 `raw_response.recordings[]` 为准。顶层 `tracks[]` 用于核对摘要，`release_examples` 只含部分发行版。网易云使用导出的 `tracks[]`。完整类型、索引和约束见 [001_music_catalog.sql](../api/migrations/001_music_catalog.sql)。

| 表                                  | JSON 来源与写入规则                                                                                                                                                   |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| recordings                          | id → mbid，title、length → duration_ms、first-release-date、video、disambiguation，外层 fetched_at。score 只在当次检索有意义                                          |
| artists                             | 录音及发行版 artist-credit[].artist 的 id、name、sort-name，按 MBID 复用                                                                                              |
| artist_aliases                      | artist.aliases[] 的 name、locale、sort-name、type、primary。无 locale 用空串，保留周杰伦、周杰倫、Jay Chou 等检索入口                                                 |
| recording_artists / release_artists | 分别读两级 artist-credit[]，数组顺序从 1 开始，保留署名 name 和 joinphrase。合辑艺人可以与单曲艺人不同                                                                |
| recording_isrcs                     | 每个 isrcs[] 一行，规范化为去连字符的大写值。同一 ISRC 可参与多条录音的匹配                                                                                           |
| recording_tags                      | tags[].name 和 count → votes，保留 pop、r b 等原始标签。标签可能描述风格以外的信息                                                                                    |
| release_groups                      | releases[].release-group 的 id、title、primary-type、secondary-types，用于专辑聚合                                                                                    |
| releases                            | 每个 releases[] 的 id、title、status、country、date、track-count 和 release-events。保留 Pseudo-Release，封面待有合法来源后补齐                                       |
| media                               | 每个发行版的 media[]，存盘号 position、format、track-count 和可选 MBID                                                                                                |
| release_tracks                      | media[].track[] 的 id、number、title、length。排序优先使用明确的 position，否则用 track-offset 加从 1 开始的数组序号，均未知时留空                                    |
| source_tracks                       | provider 与字符串 originalId 联合唯一。保存 encryptedId、title、artist_credits、album、duration_ms、isrc、visible、fetched_at。艺人及专辑对象只保留公开名称和平台标识 |
| source_matches                      | 站内 recording_id 与 source_id 组成主键，method 记录依据，reason 记录复核理由，reviewed_at 记录决定时间                                                               |

日期使用 `partial_date` 保存 YYYY、YYYY-MM、YYYY-MM-DD，校验真实日历日期。样本只有年份的 2008 原样保留。未知值用 SQL NULL。所有时长为毫秒，抓取时间使用带时区时间戳。

## 歌词缓存

[003_source_lyrics.sql](../api/migrations/003_source_lyrics.sql) 创建 `catalog.source_lyrics`。以 `source_id` 为主键，引用 `catalog.source_tracks.id`，删除音源时级联删除缓存。不同版本可保留各自时间轴，同一音源后续确认关联时无需搬迁歌词。

| 数据库字段           | 网易云 data 字段                   |
| -------------------- | ---------------------------------- |
| lyric                | lyric，保留原始 LRC 时间戳         |
| trans_lyric          | transLyric，带时间戳的译文         |
| txt_lyric            | txtLyric，保留换行的纯文本         |
| roma_lyric           | romalrc，兼容 romaLyric 和 romaLrc |
| no_lyric、pure_music | noLyric、pureMusic                 |
| fetched_at           | 本次成功入库时间                   |

时间戳按毫秒对齐，空译文和音译不挤占下一行。接口失败、标识不符、没有正文且未明确标为无歌词的响应不会写入或覆盖缓存。操作见[歌词批量缓存](CATALOG_IMPORT.md#歌词批量缓存)。

## 导入和匹配

1. 每批数据用事务写入。先按 MBID 插入或更新艺人、录音、发行组、发行版，再根据返回的站内 ID 写入署名、盘和曲目。重复导入用 `ON CONFLICT ... DO UPDATE`，稳定保留站内 ID。缺项不覆盖已有完整字段，搜索结果缺少某个关联时保留旧关联。
2. 网易云单独按 `(provider, original_id)` 更新，较旧快照不能覆盖更新的 fetched_at。允许先有来源再补录音。凭证、扫码数据、临时播放 URL 和用户 VIP 状态均不进入目录。
3. 优先按 ISRC 查候选。缺失时按曲名与歌手或别名筛选，保留现场、翻唱、混音等版本特征。默认写入 candidate。可选的自动确认先检查时长和版本，再检查唯一性，详见[匹配规则](CATALOG_IMPORT.md)。
4. 一个音源最多确认给一条录音，一条录音可有多个音源。改绑时在同一事务中先撤销旧确认，再确认新关联。visible 只反映抓取时的结果。播放时校验已存标识并由 CLI 处理账号授权，沿用探测脚本对两个 ID 的检查，禁止使用不可见结果直接播放。

## 查询与前端衔接

`catalog.track_cards` 每条录音一行，默认优先正式发行、Album、较早发行日期，最后按发行 MBID 排序。专辑名优先取发行组标题。缺少发行版仍可展示。以下示例按曲名和艺人别名筛选，翻页时追加 `c.id > 上页末条 UUID` 条件。

```sql
SELECT c.*
FROM catalog.track_cards c
WHERE lower(c.title) = lower('晴天')
  AND EXISTS (
    SELECT 1 FROM catalog.recording_artists ra
    JOIN catalog.artists a ON a.id = ra.artist_id
    WHERE ra.recording_id = c.id AND (
      lower(a.name) = lower('周杰伦') OR EXISTS (
        SELECT 1 FROM catalog.artist_aliases aa
        WHERE aa.artist_id = a.id AND lower(aa.name) = lower('周杰伦')
      )
    )
  )
ORDER BY c.id LIMIT 20;
```

后端按录音 UUID 解析来源的参数化查询如下。仅供服务端选择待复验的音源。

```sql
SELECT s.original_id, s.encrypted_id, s.visible, s.fetched_at
FROM catalog.source_matches m
JOIN catalog.source_tracks s ON s.id = m.source_id
WHERE m.recording_id = $1 AND m.status = 'confirmed' AND s.provider = 'netease'
ORDER BY s.visible DESC NULLS LAST, s.fetched_at DESC, s.id;
```

FastAPI 将 UUID 转为字符串并格式化时长。mood 可以为空。目录只列出 MusicBrainz 录音，首页推荐只包含已确认且有可用音源的录音。封面字段由后端转换成本机缓存地址。has_matched_source 仅说明已有关联，播放时还需确认平台权限。

## 部署和验收

按 [API README](../api/README.md#postgresql-18-music-catalog) 执行。Compose 在首次初始化空数据卷时创建数据库。已有数据卷先确认库名与用户，保留原卷。迁移通过 psql 执行，事务锁串行化并发运行，成功后登记版本。再次运行跳过已应用版本。后续结构变更追加新迁移。失败自动回滚，已提交的变更通过后续迁移修正。

[回滚测试](../api/migrations/tests/catalog.sql) 覆盖日期、无发行录音、多发行展示、候选隔离及重复确认。只导入最初《晴天》和《深海》样本时应得到 3 条录音、3 个发行组、12 个发行版、12 条发行曲目和 3 条独立音源。首次播放联调建议补查刘森《深海》的 MusicBrainz 录音，若无收录则选择两端均有的同一版本。

下一阶段先接入 users 和用户权限，再建收藏、歌单与播放事件。歌单项独立保存顺序，播放事件引用 recording_id 并可附加 source_id。歌词按录音、语言和授权来源管理，流派建立规范词表并映射原始标签。推荐、社交、生成音乐和本地文件可在对应功能接入时扩展，非 MusicBrainz 录音届时需要放宽 recordings.mbid 的非空约束并增加来源去重规则。
