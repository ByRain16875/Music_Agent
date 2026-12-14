# Coldplay 曲库对齐复盘 · 2026-12-14

**当前 206 条列表记录中有 0 条已确认跨平台匹配。** 其中 60 条是 MusicBrainz 录音，另有 146 条独立的网易云搜索结果。前端给 4 条网易云记录显示“可尝试播放”，其中 1 条属于 Coldplay。该标记只说明通过了本地判断，没有执行播放验证。

本次只读核对导出文件、PostgreSQL 和 FastAPI 查询结果，按现行规则独立重算候选。没有修改数据库或播放权限，也没有重新搜索。以下数据只代表本批快照。

## 数据如何进入列表

1. [采集程序](../api/scripts/collect_catalog.py) 从 60 条录音生成曲名加艺人关键词。区分大小写时有 46 个不同关键词，本次请求上限为 40。忽略大小写后，实际覆盖 45 个不同曲名中的 39 个。Viva La Vida 和 Viva la vida 占用了两次查询。
2. 每次取搜索前 5 条，不校验返回结果是否属于目标艺人。批内按 originalId 去重，两个批次分别保留 72 和 88 条，其中 14 个 ID 重叠，重复项的可见性没有变化。数据库保留 146 个不同 ID。所有双 ID 格式合格。两批数据只保存了关键词列表，无法从文件证明某条结果对应哪次请求。
3. [导入程序](../api/scripts/import_catalog.py) 优先按 ISRC。60 条录音中 48 条有 ISRC，网易云 146 条均无 ISRC，所以本批只用元数据。标题去首尾空格并忽略大小写，至少一个艺人名匹配标准名、别名或署名。专辑和时长不参与候选筛选。双方有 ISRC 但冲突时不走名称匹配。
4. 75 个网易云 ID 对应 48 条录音，产生 116 对候选，独立重算与库内完全一致。另 71 条网易云结果没有任何候选，其中 50 条含 Coldplay，21 条没有 Coldplay。116 对候选中仅 3 对涉及可见的音源，且共用一个网易云 ID。
5. 导入默认只产生候选。即使使用 `--auto-confirm`，规则也要求同一来源只命中一个录音、visible 为真、加密 ID 格式有效，且双方时长已知时相差不超过 3 秒。ISRC 匹配豁免时长检查。已有确认和拒绝会保留。本批按现行条件运行仍会确认 0 条。不能据此推断上一次导入是否用了该参数。
6. [后端查询](../api/app/catalog.py) 将录音和没有 confirmed 关系的所有来源合并，先按可尝试播放排序。[界面](../app/src/App.tsx) 仅按 playable 布尔值显示文案，无法区分未搜、未匹配、待审核和平台不可见。

## 可见性与播放

[网易云官方 CLI 说明](https://github.com/NetEase/skills/blob/58ff0771d6977feb847d6bfe322280eec4bec004/netease-music-cli/SKILL.md#L79-L84) 将 visible=false 定义为该渠道不可播放。本批 Coldplay 结果全部包含同一平台艺人 ID 89365，只有 1/125 可见。普通 App 中的可播放状态需按具体歌曲 ID 比较，现有数据不能证明账号、版权或区域中哪一项造成差异。

| 网易云来源 | 歌手 | 歌曲 ID | 与 Coldplay 的关系 |
| --- | --- | --- | --- |
| Ik Hou Van Jou | KnowKnow / 马思唯 / Higher Brothers | 1408944791 | 无关联，独立展示 |
| We Never Change（高能节奏) | orange | 3463252326 | 无关联，独立展示 |
| Fix You | Coldplay | 1391258367 | 3 条候选 |
| Trouble in Town | Lorne Balfe / Assassin's Creed | 27580063 | 无关联，独立展示 |

**Fix You** 的 X&Y 版 22447802 与电影原声版 1391258367 时长都是 296.124 秒，分别为不可见和可见。可见版本与三条录音时长差 1.124、3.876、56.076 秒，只有第一条在容差内。现行规则在比较时长之前已把它判为多版本。时长最近的录音仍需核实版本。

**Trouble in Town** 的两条 Coldplay 音源时长均为 278.906 秒，与录音只差 1 毫秒，均不可见。列表顶部 145.840 秒的同名歌曲属于 Lorne Balfe 等艺人。**Yellow** 的三条同名 Coldplay 音源均不可见，时长差 3.120 秒，放宽时长门槛也不能改变可见性。

**Ik Hou Van Jou** 的歌手是 KnowKnow、马思唯、Higher Brothers。批次中有 `Interlude / Ik hou van jou Coldplay`，很可能由这次搜索带入。它从未绑定到 Coldplay。**Hymn for the Weekend** 对应 Love in Tokyo 现场版，本轮没有直接搜到该关键词。

## 建议处理顺序

1. 曲库默认显示 MusicBrainz 录音和明确加入的独立歌曲。将原始搜索结果留在候选区，按条保留请求关键词、返回顺序和来源录音 MBID。用平台艺人 ID 复核，不误删合作歌曲。
2. 先对关键词做大小写归一化，再补搜未覆盖的 6 个曲名。分别展示“未搜索”“未匹配”“待核对版本”“平台不可播放”。补搜前建议记录 App 实际可播 ID，与开放平台同 ID 的 visible 逐条对照。
3. 区分版本身份与播放权限。对多个候选先比较时长与现场、混音等标记，再判断是否唯一。保留人工决定，不将不可见结果当作可播放。对 142 条不可见结果，单独放宽匹配无法增加可播放数量。

## 逐条检查 60 条 MusicBrainz 录音

同名录音可能共用同一条网易云结果，各行的候选数不能直接相加当作歌曲数。下表按原始 JSON 顺序排列。专辑为当前展示视图所选版本。最近时差以秒为单位。

| 序号 | 歌名 | 专辑 | 录音时长 | 候选数 | 最近时差 | 结果 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Up in Flames | Mylo Xyloto | 193.240 | 1 | 0.000 | 候选均不可见 |
| 2 | A Hopeful Transmission | Mylo Xyloto | 33.120 | 1 | 0.120 | 候选均不可见 |
| 3 | Humankind | Music of the Spheres | 266.693 | 1 | 0.011 | 候选均不可见 |
| 4 | ✨ | Music of the Spheres | 53.033 | 1 | 0.000 | 候选均不可见 |
| 5 | ∞ | Music of the Spheres | 226.133 | 0 | — | 未命中 |
| 6 | One I Love | Juillet/août 2002 | 275.266 | 3 | 0.000 | 候选均不可见 |
| 7 | The Karate Kid | Moon Music | 175.000 | 1 | 0.466 | 候选均不可见 |
| 8 | In My Place | Live 2012 | 234.000 | 3 | 5.067 | 候选均不可见 |
| 9 | Every Teardrop Is a Waterfall | Live 2012 | 325.000 | 2 | 82.538 | 候选均不可见 |
| 10 | Charlie Brown | Live 2012 | 300.000 | 3 | 14.841 | 候选均不可见 |
| 11 | Fix You | Live 2012 | 300.000 | 2 | 3.876 | 可见但版本待核对 |
| 12 | Paradise | Live 2012 | 332.000 | 3 | 53.222 | 候选均不可见 |
| 13 | Us Against the World | Live 2012 | 232.000 | 1 | 7.767 | 候选均不可见 |
| 14 | Major Minus | Live 2012 | 219.000 | 2 | 8.676 | 候选均不可见 |
| 15 | God Put a Smile Upon Your Face | Live 2012 | 321.000 | 3 | 23.694 | 候选均不可见 |
| 16 | Moon Music (Elodie) | Moon Music | 166.000 | 1 | 0.184 | 候选均不可见 |
| 17 | feelslikeimfallinginlive | Moon Music | 276.000 | 1 | 0.080 | 候选均不可见 |
| 18 | Twisted Logic | X&Y | 273.600 | 2 | 1.740 | 候选均不可见 |
| 19 | Trouble in Town | Everyday Life | 278.907 | 2 | 0.001 | 候选均不可见 |
| 20 | Viva La Vida | BBC Radio 2: The Piano Room | 215.680 | 3 | 26.693 | 候选均不可见 |
| 21 | Adventure of a Lifetime | BBC Radio 1’s Live Lounge 2016 | 212.893 | 4 | 10.160 | 候选均不可见 |
| 22 | Yellow | Festival Anthems | 269.893 | 3 | 3.120 | 候选均不可见 |
| 23 | The Scientist | Sessions@AOL | 301.400 | 5 | 8.200 | 候选均不可见 |
| 24 | Hurts Like Heaven | Life Is Music 2012.2 | 239.000 | 2 | 3.253 | 候选均不可见 |
| 25 | A Sky Full of Stars | Creamfields 2014 | 268.521 | 4 | 0.586 | 候选均不可见 |
| 26 | Everglow | Chill Lounge | 227.506 | 3 | 0.000 | 候选均不可见 |
| 27 | Help Is Round the Corner | Yellow | 156.160 | 2 | 0.000 | 候选均不可见 |
| 28 | I Ran Away | The Scientist | 298.133 | 4 | 31.197 | 候选均不可见 |
| 29 | Every Teardrop | 200% Hits 2011, Volume 2 | 241.253 | 0 | — | 未命中 |
| 30 | Clocks | Rock Festival 2006 | 309.026 | 3 | 1.013 | 候选均不可见 |
| 31 | Harmless | Without Parachutes | 168.000 | 0 | — | 未命中 |
| 32 | Interlude / Ik hou van jou | Crossing Borders, Volume 3 | — | 0 | — | 未命中 |
| 33 | Animals | A Rush of Blood to the Head | 328.600 | 2 | 4.666 | 候选均不可见 |
| 34 | Extra | 2002-07-15: EinsLive, Cologne, Germany | 29.933 | 0 | — | 未命中 |
| 35 | We Never Change | Crossing Borders, Volume 3 | — | 1 | — | 候选均不可见 |
| 36 | Your Love Means Everything, Part 2 | Songs for the One I Love | 241.320 | 0 | — | 未命中 |
| 37 | Up in Flames | Live 2012 | 197.000 | 1 | 3.760 | 候选均不可见 |
| 38 | Fix You | Knuffelrock 2012 – Jubileum‐Editie | 295.000 | 2 | 1.124 | 可见但版本待核对 |
| 39 | Every Teardrop Is a Waterfall | RTL Sommerhits 2012 | 242.000 | 2 | 0.462 | 候选均不可见 |
| 40 | Viva la vida | Music of the Millenium | 114.000 | 3 | 128.373 | 候选均不可见 |
| 41 | Animals | Crossing Borders, Volume 3 | — | 2 | — | 候选均不可见 |
| 42 | The Scientist | — | 356.840 | 5 | 45.414 | 候选均不可见 |
| 43 | A Rush of Blood to the Head | Live 2003 | 411.793 | 2 | 60.393 | 候选均不可见 |
| 44 | Politik | Live 2003 | 397.493 | 2 | 78.867 | 候选均不可见 |
| 45 | In My Place | Live 2003 | 254.133 | 3 | 25.200 | 候选均不可见 |
| 46 | Magic | Live in Buenos Aires | 285.000 | 2 | 0.014 | 候选均不可见 |
| 47 | The Scientist | Live in Buenos Aires | 388.000 | 5 | 76.574 | 候选均不可见 |
| 48 | Amor Argentina | Live in Buenos Aires | 316.000 | 0 | — | 未直接搜索 |
| 49 | Always in My Head | Live in Buenos Aires | 221.000 | 0 | — | 未直接搜索 |
| 50 | Clocks | Live in Buenos Aires | 260.000 | 3 | 47.879 | 候选均不可见 |
| 51 | Every Teardrop Is a Waterfall | Live in Buenos Aires | 244.000 | 2 | 1.538 | 候选均不可见 |
| 52 | Paradise | Live in Buenos Aires | 419.000 | 3 | 140.222 | 候选均不可见 |
| 53 | Don’t Panic | The Blue Room E.P. | 158.426 | 0 | — | 未直接搜索 |
| 54 | Jupiter (single version) | Moon Music | 173.000 | 0 | — | 未直接搜索 |
| 55 | A Sky Full of Stars | Love in Tokyo | 293.653 | 4 | 25.718 | 候选均不可见 |
| 56 | Life in Technicolor ii | Life in Technicolor ii | 216.000 | 0 | — | 未直接搜索 |
| 57 | Fix You | Love in Tokyo | 352.200 | 2 | 56.076 | 可见但版本待核对 |
| 58 | Viva La Vida | Love in Tokyo | 252.347 | 3 | 9.974 | 候选均不可见 |
| 59 | Hymn for the Weekend | Love in Tokyo | 222.147 | 0 | — | 未直接搜索 |
| 60 | Us Against the World | Love in Tokyo | 381.600 | 1 | 141.833 | 候选均不可见 |

## 快照依据

| 文件 | 条数 | 采集时间 UTC |
| --- | --- | --- |
| musicbrainz_1b6585735d8f132f218e5f98.json | 60 | 2026-12-13T16:00:28.168863+00:00 |
| netease_ce9804d18ff02c1359e27ac9.json | 88 | 2026-12-13T16:10:55.669738+00:00 |
| netease_f3f9eb4b6a146f429741dc94.json | 72 | 2026-12-13T16:08:50.361479+00:00 |

导出目录由 Git 忽略，以上文件仅在本机可用。
