# 声线 Music Agent｜核心音乐数据来源与接入决策

这份调研供开发者选择元数据、播放和授权渠道。当前应用使用 MusicBrainz 元数据、可选的 ListenBrainz 听众统计、Cover Art Archive 封面和网易云 CLI 播放。下面的 Windows CMD 命令用于单独验证这两条主要数据渠道，批量操作见[采集与导入](CATALOG_IMPORT.md)。

```cmd
cd /d D:\Pro\Music_Agent
call api\.venv\Scripts\activate.bat
python api\scripts\probe_musicbrainz.py --artist "M83" --title "Midnight City"
python api\scripts\probe_netease.py --check-login
python api\scripts\probe_netease.py --keyword "Midnight City M83"
```

## 原始调研范围

调研日期 2026-12-12 · 面向中国大陆用户、Windows Electron 桌面端 · 先做个人开发验证，同时保留对外发布路径。金额按各站点公开币种列示，未计税费、汇率、存储、流量和通用大模型费用。难度综合考虑凭证、数据清洗、播放技术与授权，低表示可直接用文件验证，中表示需密钥或适配，高表示涉及商务审批、受控播放或多项授权。

**第一笔预算建议留给需要授权的中文内容。** 先用可核验授权的音频和原创歌词做出完全可控的小曲库，外接一个中文平台做发现与播控。若产品必须在自己的窗口内任意点播华语热门歌曲并下载，第一周就要询价和索取样本。公开资料未显示有一家自助服务能同时满足项目的全部要求。

## 1. 调研时的缺口和数据分工

2026 年 12 月 12 日调研时对照了 [项目说明](../AGENTS.md)、[开发计划](../DEVELOPMENT_PLAN.md)、[后端](../api/app/main.py)、[前端类型](../app/src/api.ts) 与 [播放栏](../app/src/App.tsx)。两端各有相同的四条样例。后端把最近播放当作推荐，歌词筛选实际匹配歌名，本地和下载列表为空。前端切换播放状态并发事件，进度写死为 1:24。接口里还没有实际的音频流和歌词内容。

| 目标 | 需要取得或产生的数据 | 首选路径及缺失时的处理 |
|---|---|---|
| 账户与隐私 | 用户、设备、外部授权范围、撤销时间、可见性、导出和删除记录 | 站内建立。按用户隔离绑定账号与事件，解除绑定后停止同步并按协议清理 |
| 首页、拼音检索、新歌、歌手与专辑 | 录音、发行、曲序、合作歌手、别名、语言、发行日期、封面 | 本地标签加 MusicBrainz，中文候选用平台搜索。自建拼音、首字母、简繁别名。缺封面用现有色块，区分首发与再版 |
| 播放、音质、队列、下载 | 版本、时长、编码、码率、文件大小、可用地域、凭证到期、离线权限 | 自有文件走本地播放或有权托管的流。外部平台走指定播放器。无权限时仅展示来源或跳转 |
| 歌词检索、同步、情感分析 | 纯文本、行或字时间戳、版本偏移、语种、展示与分析许可 | 原创 LRC 做全流程，商业歌词申请看见音乐。纯音乐、未找到和无权展示分别处理 |
| 场景、心情、相似音乐、歌单优化 | 多标签、BPM、人声、乐器、能量、情绪、候选来源及相似度 | 人工标签起步，在获准分析的文件上提取特征。生成歌单前过滤不可播项，限制连续同歌手并保留解释依据 |
| 个性化推荐、评估 | 曝光、实际开播、有效收听、完播、跳过、收藏、关注、负反馈 | 站内事件为主。冷启动询问偏好，外部听歌数据独立做离线实验，不能当成本用户的历史 |
| 歌单、评论、好友与分享 | 歌单版本、顺序、协作者、关注、评论、举报、动态、访问策略 | 站内自建。只汇总允许共享的偏好，分享录音引用，接收方重新鉴权，本地私有文件不随歌单传输 |
| 音乐知识问答 | 艺人关系、作品与翻唱、流派、年代、来源、更新时间 | MusicBrainz 加 Wikidata，历史叙述另找可引用资料。无可靠出处时标明不确定 |
| 地区热榜和趋势 | 榜单提供方、地区、榜期、位置、曲目映射、入榜时间 | 外部榜与站内榜分开，在允许保存历史时做同榜跨期比较，样本不足不推断全网热度 |
| 音乐生成、文章或视频配乐 | 输入使用权限、主题、分段时间、目标长度、模型、生成任务和输出许可 | 独立生成服务。文章提取段落情绪，视频提取时间段和节奏，先生成配乐计划，再按允许的方式生成、剪辑和导出 |

项目说明中的音乐生成、流派历史问答、歌词情感分析和跨期趋势，在开发计划第五部分尚缺独立验收项。建议单列，避免仅凭对话接口可用就认为已完成。

## 2. 能由项目控制的音乐文件

| 渠道 | 获取方式和可用内容 | 费用与限制 | 难度 |
|---|---|---|---|
| 自创、直接签约及用户本地音乐 | Electron 选目录，读取 MP3、FLAC、M4A 等标签、内嵌封面和同名 LRC。[Mutagen](https://mutagen.readthedocs.io/en/latest/index.html) 可用于 Python 本地导入任务 | 自有测试文件无新增订阅。用户文件默认仅本人本机播放。若 FastAPI 在远端，由桌面端扫描，避免上传原文件和绝对路径 | 低 |
| [Incompetech](https://incompetech.com/music/royalty-free/music.html) | 从作者单曲页核对标题、ISRC、时长、乐器、情绪、许可和下载入口 | 下列样本为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.zh-hans)，按许可署名、链接来源与许可并标明修改，无订阅费 | 低 |
| [Free Music Archive](https://freemusicarchive.org/FAQ) 与 [FMA 数据集](https://github.com/mdeff/fma) | 网站逐曲筛选。数据集先取元数据 CSV，再按需要取音频。small 版 8,000 条、每条 30 秒、7.2 GiB；full 版 106,574 条未截短音频、879 GiB | 数据集元数据为 CC BY 4.0，音频按作者所选许可逐曲审核。small 版适合测搜索和片段特征，不能代表整曲完播 | 中 |
| [Jamendo API](https://developer.jamendo.com/v3.0/tracks) | [注册应用](https://devportal.jamendo.com/)取得 client_id，调用 /v3.0/tracks/，按需包含 musicinfo、licenses、lyrics。audio 是流地址，audiodownload_allowed 单独判断下载按钮 | [开发者页](https://developer.jamendo.com/)列非商业每月最多 35,000 次 API 请求，非播放次数。[条款](https://devportal.jamendo.com/api_terms_of_use)要求署名和逐曲回链，限制离线、缓存和复制服务体验。商用询价 licensing@jamendo.com | 中 |
| [MTG-Jamendo](https://github.com/MTG/mtg-jamendo-dataset) | 仓库提供标签 TSV、下载脚本、预计算特征和划分。逾 5.5 万首完整音频，195 个流派、乐器、情绪或主题标签 | 仓库明确限定非商业研究和学术用途，其他用途要书面授权。元数据 CC BY-NC-SA 4.0，音频另有逐曲许可。与在线 API 分开管理 | 中 |

### 可直接核对的四首种子曲目

四首均为 Kevin MacLeod 的作品。下列场景映射由本项目建议，时长取自作者页。每首保留原页面、作者和许可，播放器提供署名入口。下载后再读取真实文件时长。此表没有附带音频。

| 现有 mood | 曲目和授权出处 | ISRC | 时长 | 验证场景 |
|---|---|---|---|---|
| focus | [Meditation Impromptu 02](https://incompetech.com/music/royalty-free/index.html?Search=Search&isrc=USUAN1100162) | USUAN1100162 | 4:09 | 钢琴、低刺激，BPM 缺失 |
| evening | [Night on the Docks - Piano](https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1100135) | USUAN1100135 | 2:54 | 夜间爵士，来源的 0 BPM 转为空值 |
| energy | [Unity](https://incompetech.com/music/royalty-free/index.html?Search=Search&isrc=USUAN1400014) | USUAN1400014 | 4:24 | 140 BPM，缺少正式专辑时仍能播放 |
| chill | [BossaBossa](https://incompetech.com/music/royalty-free/index.html?Search=Search&isrc=USUAN1600055) | USUAN1600055 | 2:47 | 77 BPM，轻松律动 |

四首都偏器乐，不能验证歌手多样性和中文歌词。另准备两位以上创作者的授权人声录音，至少一首自写中文词配手工时间轴，一首同名不同版本。若只有自己的录音，也可先用两版不同速度的原创短曲检验错配。

## 3. 中文热门曲库与订阅播放

个人订阅、开发者资格、平台曲库授权应分别核算。按中国大陆场景，[《著作权法》第四十四条](https://www.nsfc.gov.cn/p1/2871/2872/69475.html)涉及录音制作者、著作权人和表演者的相关权利。面向公众提供点播前，要落实相应许可。下表列的是公开接入依据，尚未用开发者账号或签约曲库实测。

| 渠道和入口 | 接入范围与实现方式 | 公开价格及判断 | 难度 |
|---|---|---|---|
| 网易云音乐 [官方仓库](https://github.com/NetEase/skills) · [个人入驻](https://developer.music.163.com/st/developer/apply/account?type=INDIVIDUAL) | 申请 appId、privateKey，配置 @music163/ncm-cli 并登录。支持搜索、红心偏好、每日推荐、建单、队列和播放控制。[操作文档](https://raw.githubusercontent.com/NetEase/skills/master/netease-music-cli/SKILL.md)区分 API ID、唤起 ID 和 visible，部分模式依赖 mpv | [大陆 App Store](https://apps.apple.com/cn/app/id590338362) 黑胶 VIP 连续包月 ¥15。开发者配额和桌面分发授权未见统一公开报价。最适合先验证个人听歌助手 | 中，公开运营高 |
| QQ 音乐 [官方仓库](https://github.com/tencentmusic/qqmusic-skills) · [申请 Key](https://y.qq.com/n/ryqq_v2/qqmusic_skills) | Agent Gateway 可搜歌、查榜、取每日推荐和歌单、查看听歌报告。没看到面向该场景的自定义整曲音频流承诺 | [大陆 App Store](https://apps.apple.com/cn/app/id414603431) 豪华绿钻连续包月 ¥15。第三方平台点播费用待询。优先补中文搜索与榜单 | 中，公开运营高 |
| [看见音乐 STARLINK](https://open.kanjian.com/) · [接口说明](https://developer.kanjian.com/doc-3489123) | 支持内容 API、标签、通知和多类授权。申请样本时明确“独立桌面音乐播放器，用户自选整曲”，单独核验其[试听接口](https://developer.kanjian.com/api-135286823)与正式交付的差异 | 商务报价，支持多种结算方式。要求同时给出可播清单、词曲和录音授权范围、缓存、离线、歌词和 AI 处理报价 | 高 |
| [酷狗曲库开放组件](https://open.kugou.com/docs/open-player/) | 公开说明是 Android/iOS 播放组件，仅在线，需注明技术支持。先问 Windows/Web 是否可用以及是否接受独立播放器 | 按千次有效播放收费，未查到公开数值。不能据移动端方案承诺 Electron 离线 | 高 |
| [咪咕音乐开放合作](https://open.migu.cn/portal/) | 注册、审核公司资料、选方案、测试、签约。公开案例偏智能终端，先询问桌面软件准入 | 未见通用桌面点播刊例价，需询价 | 高 |
| [Apple Music / MusicKit](https://developer.apple.com/musickit/) | [创建媒体标识和私钥](https://developer.apple.com/help/account/capabilities/create-a-media-identifier-and-private-key)，开发者令牌由服务端签发，用户授权后通过 MusicKit 播放。可查目录、榜单、歌单、近期播放 | [大陆订阅](https://www.apple.com.cn/apple-music/) 学生 ¥7、个人 ¥12、家庭 ¥20，每月。[开发者计划](https://developer.apple.com/cn/help/account/membership/enrolling-in-the-app/)按 ¥688/年估算。新加入开发者加一个全年个人订阅约 ¥832，已有资格则扣除相应费用 | 中高 |
| [Spotify Web Playback SDK](https://developer.spotify.com/personal/documentation/web-playback-sdk/tutorials/getting-started) | 通过令牌和 Premium 账户播放。[Personal](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers) 仅适合小范围名单测试，Business 需企业验证和审批。[地区列表](https://support.spotify.com/uk/article/where-spotify-is-available/)未列中国大陆 | [美国月费](https://www.spotify.com/us/premium/)个人 US$12.99、学生 US$6.99、双人 US$18.99、家庭 US$21.99。不得据此推算国内报价，暂不选作主源 | 高 |

**两项直接影响技术选型的限制**

- [Apple 协议的 MusicKit 条款](https://developer.apple.com/support/downloads/terms/apple-developer-program/Apple-Developer-Program-License-Agreement-English.pdf)要求通过指定机制呈现，用户发起播放。一般不得下载、修改、另行同步内容或为访问服务变相收费。不要将其封面与文本独立做成公共目录。先用正式打包的 Electron 验证授权回调、整曲、切歌和重新登录。网页可播不能证明 Electron 可用。
- [Spotify 开发者政策](https://developer.spotify.com/personal/documentation/policy)限制跨内容混播、分析、画像及向 AI 模型输入平台内容。SDK 也限制商业流媒体集成。不要将 Spotify 歌曲、歌词、返回内容或用户画像直接作为 LangGraph 上下文、训练语料或跨库推荐特征。

**容易误算的收费项**

[腾讯云音速达](https://cloud.tencent.com/document/product/1592/76299)是直播音乐产品。页面列 10 万次 ¥7,000/月、50 万次 ¥15,000/月、100 万次 ¥28,000/月，超过 1 秒算一次，版权费另付。这些价格无法作为本项目点播报价。[腾讯连连的 QQ 音乐接口](https://cloud.tencent.com/document/product/1081/67456)针对物联网面板，不能据此推定桌面应用可直接取流。旧版 [Binaryify 项目](https://github.com/Binaryify/NeteaseCloudMusicApi)已归档，接口的可访问性也无法证明有权复制或分发内容。

## 4. 补足主数据、歌词、推荐和趋势

| 来源 | 获取手段与用途 | 成本、限制和难度 |
|---|---|---|
| [MusicBrainz](https://musicbrainz.org/doc/MusicBrainz_API) | 小样按艺人、标题、录音或 ISRC 查找，保存 MBID、发行、曲序、合作关系与别名。批量用[分实体 JSON](https://musicbrainz.org/doc/Development/JSON_Data_Dumps)或 [PostgreSQL 转储](https://musicbrainz.org/doc/MusicBrainz_Database/Download) | 核心数据 CC0，补充数据 [CC BY-NC-SA 3.0](https://musicbrainz.org/doc/About/Data_License)。公共 API 标明 User-Agent，所有任务合计每秒至多一次。[商业服务](https://metabrainz.org/supporters/account-type)另核。中 |
| [Cover Art Archive](https://musicbrainz.org/doc/Cover_Art_Archive/API) | 用发行版 MBID 查封面，区分专辑不同版本 | 查询门槛低，图片的使用权限要单独核对。缺图用占位图，避免自动镜像 |
| [Wikidata](https://www.wikidata.org/wiki/Wikidata:Data_access) | 按实体 ID 或 SPARQL 查询艺人别名、乐队成员、流派关系，保留声明出处和有效年代 | [结构化数据 CC0](https://www.wikidata.org/wiki/Wikidata:Licensing)，关联文章、图像各自核权。中 |
| [LRCLIB](https://lrclib.net/docs) | /api/get 以曲名、艺人、专辑和秒数匹配，读取 plainLyrics、syncedLyrics、instrumental。无匹配时展示空状态，候选错版可手动校准 | 可匿名限流访问。开放 API 未证明有权批量复制、索引或提交模型。技术低，公开运营授权高 |
| [看见音乐歌词显示授权](https://open.kanjian.com/lyric-api) | 可申请测试，支持正文、逐行、逐字、多语言和搜索匹配。拿样本实测中文翻唱、歌词片段反查、无歌词和地区限制 | 按终端、地区、使用方式谈价。歌词显示、片段检索、自建索引、翻译、模型推理、训练分别书面确认。高 |
| [ListenBrainz](https://listenbrainz.readthedocs.io/en/latest/users/listenbrainz-dumps.html) | 取 listens 与 mapping 转储，在[存在可用映射时](https://listenbrainz.readthedocs.io/en/latest/users/json.html)关联 MBID，按时间切分做召回评估 | 公开转储，需清洗并检查映射覆盖、来源偏差和商用条件。无法推断本站用户偏好。中高 |
| [Last.fm](https://www.last.fm/api) | 申请 API Key，用 [geo.getTopTracks](https://www.last.fm/api/show/geo.getTopTracks) 补地区榜，标签或相似艺人仅在许可范围内使用 | [标准条款](https://www.last.fm/api/tos)限非商业，官方要求商用和学术研究先联系。该榜代表其用户。中 |

**用站内数据把上述来源串起来。** 先记录曝光、实际播放时长、跳过和收藏。为每次推荐保留候选来源、命中标签、排序理由和算法版本，避免把“拖到最后”误算成听完全曲。地区榜按当地榜期比对，站内趋势可用本周与上周有效听众数变化，设置最小样本量。所有统计都受隐私设置与来源协议约束。

## 5. 生成音乐与文章、视频配乐

| 供给方 | 价格和单位 | 适用判断 |
|---|---|---|
| [火山引擎豆包音乐生成](https://docs.volcengine.com/docs/87254/2075755?lang=zh) | 公开资源包示例 ¥15,000 / 10,000 首，全部用完折合 ¥1.50/首，成功生成一首扣一个额度 | 可用于人声或纯音乐。先确认在售规格、有效期、最小购买量、试用和输出用途。不能按单首均摊价预期只付 ¥1.50 |
| [Google Lyria 3.5](https://ai.google.dev/gemini-api/docs/pricing) | 完整歌曲 US$0.08/首，100 首约 US$8 | [地区可用性](https://ai.google.dev/gemini-api/docs/available-regions)需先核对，中国大陆项目不作为默认依赖 |
| [Mubert API](https://mubert.com/api/plans) | 月费页并列两档显示金额，Trial US$49 / 99、Startup US$199 / 249、Startup+ US$499 / 999。对应每月 100、5,000、30,000 次生成，另含同数值流媒体分钟。以结算页为准 | 适合生成与背景音乐。Trial 不得变现，Startup 不含转授权，Startup+ 列转授权，三档均列不得分发。用户导出及独立音乐平台用途先书面核实 |

生成任务存储输入授权、模型版本、时长、费用、状态、结果文件及许可范围。用户可播放的商业曲目不能自动当作配乐素材、模型参考音频或训练集。无需先收集全量音频训练生成模型。

## 6. 适配现有接口的最小方案

1. **先分开录音和来源。** 保留前端 track.id，映射到站内录音 ID。艺人、发行版和曲序另表，允许多位艺人、一录音多发行。来源表记录 provider、外部 ID、文件引用、质量、地区、有效期和许可证明。按来源与外部 ID 幂等导入，允许同一录音绑定多个来源。
2. **再做版本匹配。** 优先核对[录音 MBID](https://musicbrainz.org/doc/Recording)和 [ISRC](https://musicbrainz.org/doc/ISRC)，再结合署名、规范化标题、时长和版本标签。保留 Live、Remix、伴奏、重录和翻唱差异。时长接近只用于筛选候选，疑似冲突不自动合并。后端统一存毫秒，界面派生分秒。
3. **对每次操作判断权限。** 保存可否展示、整曲、试听、离线、导出、分析音频、索引歌词、模型推理和训练。请求时叠加用户、设备、区域、时间和订阅状态。未知能力默认关闭。不要把短期 URL 或令牌当永久主数据。
4. **让播放器按来源工作。** /api/tracks/{id}/stream 可返回播放方式、本次可用音质、到期时间和不可用原因。本地文件走桌面端引用，自有远程文件支持 Range 和拖动，受控来源交给 SDK 或 CLI，其余返回跳转或不可用。/api/downloads 只接受有离线许可的来源。试听结束单独上报，不能记为整曲完播。
5. **把元数据和行为变成可解释推荐。** 保留现有 mood 为兼容字段，增加多标签、权重、证据和来源。可用 [librosa](https://librosa.org/doc/main/generated/librosa.beat.beat_track.html) 在授权文件上估算 BPM，人工检查误差。登录后按事件和收藏调整权重，LangGraph 只接收获准使用的候选字段，写入歌单前再次检查可播性并要求确认。

## 7. 第一轮验证与采购清单

以下规模是建议的试验设计，并非已测结果或供应商承诺。

| 顺序 | 工作 | 用什么判断是否值得继续 |
|---|---|---|
| 1 | 用上述四首及自有中文样本做本机播放，同时发起授权渠道评估 | 实际出声、进度可拖动、断网可播、无歌词有提示、不同版本不会串词。未授权音源不出现下载按钮 |
| 2 | 扩到 30–50 首多歌手样本，导入开放元数据，记录两位测试用户的播放、跳过、收藏和关注 | 重复导入不重复建歌，搜索支持拼音加标签组合，两位用户的私人歌单和推荐理由相互隔离 |
| 3 | 用同一份 100 首目标清单测试官方连接与供应商样本 | 40 首华语热门、20 首新歌、20 首独立音乐、10 首现场或翻唱、10 首外语。以正确版本为准，分别统计可搜、整曲、应用内整曲、离线、同步歌词、可分析歌词的数量和占比 |
| 4 | 分别验证公开分享、地区榜、知识问答与短配乐生成 | 分享者与接收者权限不同仍能正确降级，榜单可追溯榜期，回答附来源，生成记录能核对费用和输出权限 |

### 给供应商的询价提纲

> 我们在评估面向中国大陆个人用户的 Windows Electron 在线音乐播放器。用户可自主选择完整歌曲，使用推荐、协作歌单、同步歌词、离线播放和 AI 助手。请确认是否接受独立音乐播放器及个人开发者，是否提供 Windows/Web SDK 或可由自有播放器使用的授权音频流、样本曲目和测试密钥。请按月活 100、1,000、10,000 人分别提供报价，假设每人每月活跃 20 天、每日有效播放 10 首，对应 2 万、20 万、200 万次/月。请说明一次性接入费、最低保底、按次或按用户费用、分成、超量、带宽及税费，特别标明保底能否抵扣。
>
> 请列出授权地区、曲库覆盖、作品与录音及表演相关许可、可用音质、试听和有效播放口径、设备限制、缓存和离线期限、下架通知与清除要求。请分别确认封面、歌词展示、片段反查、全文索引、情感分析、第三方模型推理、训练、生成配乐及用户导出的权利与附加费用。请提供无法命中目标曲目时的替代和退出条款。

**决策规则**

独立播放器优先看“在目标客户端能合法播放正确版本的曲目占比”。若离线和 AI 歌词分析均为必选项，再算三种权限的交集。各项分别覆盖 80% 并不能证明同一批歌具备全部能力。未获报价的项目保持待定，不能记成零成本。
