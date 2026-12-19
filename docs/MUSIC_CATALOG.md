# PostgreSQL 建库与复核

## 快速初始化

在项目根目录用 Windows CMD 执行。Compose 默认连接本机 `5432` 端口的 `music_agent`，数据库用户为 `music`。等待 `pg_isready` 返回 `accepting connections`。

```cmd
docker compose up -d postgres
docker compose exec -T postgres pg_isready -U music -d music_agent
```

按顺序执行迁移，已有数据库可补跑缺失版本。最后一条是自动回滚的曲库约束测试。

```cmd
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\001_music_catalog.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\002_accounts.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\003_source_lyrics.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\004_catalog_directory.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U music -d music_agent < api\migrations\005_catalog_enrichment.sql
docker compose exec -T postgres psql -X -U music -d music_agent < api\migrations\tests\catalog.sql
```

## 数据结构

| 迁移 | 用途 |
|---|---|
| [001 音乐目录](../api/migrations/001_music_catalog.sql) | `catalog` 保存艺人、别名、录音、署名、ISRC、标签、发行组、发行版、盘与曲目。`track_cards` 视图按录音展示，`source_tracks` 保存平台音源，`source_matches` 保存录音与音源的匹配决定 |
| [002 账号](../api/migrations/002_accounts.sql) | `accounts` 保存用户、会话、收藏、播放事件和歌单。用户资料、偏好、队列存于 `users` |
| [003 歌词](../api/migrations/003_source_lyrics.sql) | `catalog.source_lyrics` 以音源 UUID 为主键，删除音源时级联删除缓存 |
| [004 歌手和专辑](../api/migrations/004_catalog_directory.sql) | 保存艺人类型、国家或地区、首发日期及说明。`catalog.artist_tracks` 汇总歌曲和发行署名，`catalog.directory` 提供歌手、专辑目录 |
| [005 音乐资料补采](../api/migrations/005_catalog_enrichment.sql) | 分来源实体资料、热度日快照、网易云专辑表和标签证据、别名、音源专辑关联视图。见[补采与验收](METADATA_BACKFILL.md) |

升级后可对旧 MusicBrainz 快照重新执行[导入](CATALOG_IMPORT.md#预演与提交)，补齐缺失的说明字段。无需清库或重新采集。

曲库使用站内 UUID。MusicBrainz 实体通过 MBID 去重，平台音源通过 `(provider, original_id)` 去重。录音可对应多个音源，一个音源最多确认给一条录音。时长单位为毫秒，抓取时间包含时区。

## 检查与人工复核

进入 psql，在同一会话执行后续 SQL。输入 `\q` 退出。

```cmd
docker compose exec postgres psql -X -U music -d music_agent
```

```sql
SELECT 'catalog' AS schema_name, version FROM catalog.schema_migrations
UNION ALL SELECT 'accounts', version FROM accounts.schema_migrations ORDER BY version;

SELECT count(*) AS recordings FROM catalog.track_cards;
SELECT visible, count(*) FROM catalog.source_tracks GROUP BY visible;
SELECT status, count(*) FROM catalog.source_matches GROUP BY status;
```

按 ISRC 优先匹配，缺少可比编码时结合歌名、艺人和别名。按名称自动确认时会排除已识别的高风险版本，以及已知时长相差超过 3 秒的录音。缺少时长或存在多个版本时建议人工核对。

```sql
SELECT r.mbid, c.title, c.artist, c.album, r.duration_ms AS mb_ms,
       s.original_id, s.title AS source_title, s.artist_credits,
       s.duration_ms AS source_ms, s.visible, m.method, m.status
FROM catalog.source_matches m
JOIN catalog.recordings r ON r.id = m.recording_id
JOIN catalog.track_cards c ON c.id = r.id
JOIN catalog.source_tracks s ON s.id = m.source_id
ORDER BY m.status, r.mbid, s.original_id;
```

确认版本后，将下面的占位符替换为上一步查到的值。拒绝错误关联时将 `confirmed` 换成 `rejected`，并修改理由。预期只更新一行。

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

若返回零行，检查 ID 和当前状态。唯一约束报错表示该音源已确认给其他录音。修改关联不会改变平台权限。

## 歌词缓存

[批量抓取命令](CATALOG_IMPORT.md#歌词批量缓存)和播放时的按需取词共用同一张表。`lyric`、`trans_lyric`、`txt_lyric`、`roma_lyric` 分别保存原词、译文、纯文本和音译。播放器按毫秒对齐。普通缓存有效期 30 天，明确无歌词或纯音乐为 1 天。刷新失败时可继续读取旧缓存。

```sql
SELECT s.original_id, s.title, length(l.lyric) AS original_chars,
       length(l.trans_lyric) AS translated_chars, length(l.txt_lyric) AS text_chars,
       length(l.roma_lyric) AS romanized_chars, l.no_lyric, l.pure_music, l.fetched_at
FROM catalog.source_lyrics l JOIN catalog.source_tracks s ON s.id=l.source_id
ORDER BY l.fetched_at DESC LIMIT 20;
```
