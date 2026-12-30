import { PlaylistAgent } from './PlaylistAgent'
import { MusicPortraitPanel } from './MusicPortrait'
import { Recommendations } from './Recommendations'
import type { Recommendation } from './recommendationFlow'
import { SongCup } from './SongCup'
import { PlayerBar } from './PlayerBar'
import { DirectoryPage, Entries } from './Directory'
import { TrackInfoButton } from './MusicInfo'
import { PlatformLibrary } from './PlatformLibrary'
import { CachePanel, CloudPanel, MediaContext, SourceDialog, useCloud } from './Cloud'
import { musicTools } from './musicTools'
import { usePlayer } from './usePlayer'
import { sameTrack } from './transport'
import { Access, Avatar } from './Access'
import { useEffect, useContext, useMemo, useState, type ReactNode } from 'react'
import { Album, Bot, Cloud, Compass, Download, Heart, Home, ListEnd, ListMusic, MessageCircle, Play, Plus, Search, Settings, SkipForward, Sparkles, Trophy } from 'lucide-react'
import { coverUrl, musicApi, neteaseTracks, type CloudList, providerNames, type Provider, type EntryRef, type Entry, type Detail, type Login, type Settings as Preferences, type Track } from './api'

const navItems = [
  { label: '首页', icon: Home },
  { label: '探索', icon: Compass },
  { label: '歌单', icon: ListMusic },
  { label: '歌曲世界杯', icon: Trophy },
  { label: '其他平台', icon: Cloud },
]
type View = '云歌单' | '其他平台' | '首页' | '探索' | '个人资料' | '歌单' | '我喜欢' | '最近播放' | '本地音乐' | '设置' | '歌曲世界杯' | 'AI 音乐助手'

const sourceLabels = {
  playable: '可播放',
  pending: '音源待确认',
  candidate: '候选音源暂不可用',
  unavailable: '已匹配，网易云接口暂不可用',
  unmatched: '尚未匹配音源',
  metadata: '仅歌曲资料',
}

function App() {
  return <Access>{(login, logout) => <Workspace key={login.owner} login={login} logout={logout} />}</Access>
}

function Workspace({login, logout}: {login: Login; logout: () => void}) {
  const [adding, setAdding] = useState<Track | null>(null)
  const [name, setName] = useState('')
  const [preferences, setPreferences] = useState<Preferences>()
  const fail = (e: Error) => setError(e.message)
  const save = (patch: Partial<Preferences>) => musicApi.saveSettings(patch).then(setPreferences).catch(fail)
  const [activeNav, setActiveNav] = useState<View>('首页')
  const [tracks, setTracks] = useState<Track[]>([])
  const [libraryTracks, setLibraryTracks] = useState<Track[]>([])
  const [page, setPage] = useState(0)
  const [hasNextPage, setHasNextPage] = useState(false)
  const [agentOpen, setAgentOpen] = useState(false)
  const [turns, setTurns] = useState<Recommendation[]>([])
  const [cloudId, setCloudId] = useState('')
  const profileAnalysis = activeNav === '个人资料' && agentOpen
  const cloud = useCloud(login, activeNav === '云歌单' || profileAnalysis ? cloudId : '', setLibraryTracks, agentOpen)
  const cloudList = cloud.lists.find(p => p.id === cloudId)
  const [local, setLocal] = useState<Track[]>([])
  const [matches, setMatches] = useState<Entry[]>([])
  const [trail, setTrail] = useState<EntryRef[]>([])
  const [detail, setDetail] = useState<Detail | null>(null)
  const target = trail[trail.length - 1]
  const visit = (entry: EntryRef) => {
    setTrail(items => [...items, {kind: entry.kind, id: entry.id}])
    setError('')
  }
  const back = () => { setTrail(items => items.slice(0, -1)); setError('') }
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const user = cloud.account
  const uid = user.id
  const [recent, setRecent] = useState<Track[]>([])
  const { current, info, setInfo, sourceFor, playable, status, busy, yieldPlayback,
    playing, mode, setMode, volume, setVolume, position, readPosition, preview, setPreview, duration, dialog, setDialog,
    quality, lyricOffset, analyser, playback, queue, selectTrack: start, seek, skip, editQueue, pause } =
    usePlayer(login.owner, uid, preferences, setError)
  const tools = musicTools({play: start, pause, available: playable})
  const openCloud = (list: CloudList, analyze = false) => {
    if (list.liked_list && !analyze) return changeView('我喜欢')
    setLibraryTracks([])
    changeView('云歌单')
    setCloudId(list.id)
  }
  const openAgent = () => {
    const liked = cloud.lists.find(p => p.liked_list)
    if (activeNav === '我喜欢' && liked) openCloud(liked, true)
    setAgentOpen(true)
  }
  const analyzeFromProfile = (id: string) => {
    setLibraryTracks([])
    setCloudId(id)
    setAgentOpen(true)
  }
  const withLike = (track: Track): Track => ({ ...track, liked: track.netease_id && !cloud.likesError ? cloud.likes?.has(track.netease_id) : undefined })
  const [reload, refresh] = useState(0)

  useEffect(() => {
    let alive = true
    const ids = Object.values(info?.sources ?? {}).map(v => v.track)
    if (!ids.length) { setLocal([]); return }
    musicApi.resolve(ids).then(items => { if (alive) setLocal(items) }).catch(fail)
    return () => { alive = false }
  }, [info])


  useEffect(() => {
    window.scrollTo(0, 0)
    if (!target) return
    let cancelled = false
    setDetail(null)
    musicApi.detail(target).then(result => { if (!cancelled) setDetail(result) })
      .catch(e => { if (!cancelled) fail(e) })
    return () => { cancelled = true }
  }, [target])

  useEffect(() => {
    musicApi.settings().then(setPreferences).catch(fail)
  }, [])

  useEffect(() => {
    if (activeNav !== '首页' && activeNav !== '最近播放') return
    let alive = true
    const timer = window.setTimeout(() => {
      neteaseTracks('recent', uid).then(items => { if (alive) setRecent(items) })
        .catch(e => { if (alive && activeNav === '最近播放') fail(e) })
    }, 0)
    return () => { alive = false; window.clearTimeout(timer) }
  }, [activeNav, uid, reload])

  useEffect(() => {
    if (!['首页', '探索', '我喜欢'].includes(activeNav)) return
    let alive = true
    setLoading(true)
    setHasNextPage(false)
    setMatches([])
    setTracks([])
    const timer = window.setTimeout(async () => {
      try {
        if (activeNav === '我喜欢') {
          if (!cloud.likes) return
          if (page > 0 && page * 50 >= cloud.likes.size) {
            setPage(Math.max(0, Math.ceil(cloud.likes.size / 50) - 1))
            return
          }
          const ids = [...cloud.likes].slice(page * 50, page * 50 + 50)
          const items = ids.length ? await neteaseTracks('songs', uid, ids) : []
          if (alive) {
            setTracks(items)
            setHasNextPage((page + 1) * 50 < cloud.likes.size)
          }
        } else if (query.trim()) {
          const [result, entries] = await Promise.all([tools.search(query.trim(), page * 50),
            musicApi.directory(query.trim()).catch(() => [])])
          if (alive) {
            setTracks(result.tracks)
            setMatches(entries)
            setHasNextPage(result.next != null)
          }
        } else {
          const items = await neteaseTracks('daily', uid)
          if (alive) { setTracks(items); setHasNextPage(false) }
        }
      } catch (e) { if (alive) fail(e as Error) }
      finally { if (alive) setLoading(false) }
    }, query ? 350 : 0)
    return () => { alive = false; window.clearTimeout(timer) }
  }, [activeNav, query, page, uid, reload, activeNav === '我喜欢' ? cloud.likes : null])

  const visibleRecent = useMemo(() => recent.slice(0, 3), [recent])
  const changeView = (view: View) => {
    window.scrollTo(0, 0)
    setTrail([])
    setActiveNav(view)
    setPage(0)
    setQuery('')
    setError('')
  }
  const toggleLike = async (track: Track) => {
    if (!track.netease_id || !cloud.likes || cloud.likesError) return
    const liked = cloud.likes.has(track.netease_id)
    try {
      await cloud.change((liked ? '取消喜欢' : '喜欢') + '《' + track.title + '》',
        { op: liked ? 'unlike' : 'like', song: track.netease_id })
    } catch (e) { fail(e as Error) }
  }
  const displayed = target ? detail?.tracks ?? [] : activeNav === '云歌单' ? libraryTracks :
    activeNav === '最近播放' ? recent : activeNav === '本地音乐' ? local : tracks
  const available = displayed.filter(playable)
  const selectTrack = (track: Track) => start(track, available)
  const changeTrack = async (list: CloudList, track: Track, remove = false) => {
    if (!track.netease_id || !list.editable) return
    try {
      const done = await cloud.change((remove ? '从' : '向') + '「' + list.name + '」' +
        (remove ? '移除' : '添加') + '《' + track.title + '》',
        { op: remove ? 'remove' : 'add', id: list.id, song: track.netease_id })
      if (done) setAdding(null)
    } catch (e) { setAdding(null); fail(e as Error) }
  }
  const rows = (items: Track[], remove?: CloudList) => <TrackList tracks={items.map(withLike)}
    current={current} playing={playing} onSelect={selectTrack} onLike={toggleLike} onAdd={setAdding}
    onRemove={remove?.editable ? track => changeTrack(remove, track, true) : undefined}
    queueBusy={busy} onAppend={track => editQueue(track, 'append')} />
  const pager = (page > 0 || hasNextPage) && <div className="pager">
    <button disabled={!page || loading} onClick={() => setPage(page - 1)}>上一页</button>第 {page + 1} 页
    <button disabled={!hasNextPage || loading} onClick={() => setPage(page + 1)}>下一页</button>
  </div>
  const cards = (lists: CloudList[]) => <div className="playlist-grid">{lists.map(item =>
    <button className="playlist-card" key={item.id} onClick={() => openCloud(item)}>
      <span className="playlist-art"><Cloud size={22} />{item.cover &&
        <img alt="" src={coverUrl(item.cover)} loading="lazy" onError={e => { e.currentTarget.hidden = true }} />}</span>
      <strong>{item.name}</strong><small>{item.liked_list ? '我喜欢' : item.owned ? '自建' : '收藏'} · {item.count ?? '—'} 首</small>
    </button>)}</div>

  const renderHome = () => <>
    <section className="hero"><div className="hero-copy"><span className="eyebrow">网易云音乐 · 每日推荐</span><h1>让音乐，<em>贴近</em>你的每一种情绪。</h1><p>日推、喜欢的音乐和歌单都来自你的网易云账号。</p><button className="primary-button" disabled={busy || !available.length || loading} onClick={() => selectTrack(available[0])}><Play size={16} fill="currentColor" /> {playing && available[0]?.id === current?.id ? '暂停播放' : '开始播放'}</button></div><div className="hero-art"><div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" /><div className="art-disc"><span>WAV<br /><b>DAILY</b></span></div><div className="art-caption">WEB <span>AUDIO</span></div></div></section>
    <section className="section"><div className="section-heading"><h2>每日推荐</h2>
      <button className="text-button" onClick={() => refresh(n => n + 1)}>刷新推荐</button></div>
      {loading ? <div className="empty-state">正在加载网易云推荐…</div> : rows(tracks)}</section>
    {!!cloud.lists.length && <section className="section">
      <div className="section-heading"><h2>我的歌单</h2><button className="text-button" onClick={() => changeView('歌单')}>查看全部</button></div>
      {cards(cloud.lists.slice(0, 3))}</section>}
    <section className="section split-section"><div className="section-heading"><div><span className="eyebrow">继续沉浸</span><h2>最近播放</h2></div><button className="text-button" onClick={() => changeView('最近播放')}>历史记录 <SkipForward size={14} /></button></div><div className="recent-grid">{visibleRecent.map((track) => <button className="recent-card" key={track.id} onClick={() => start(track, recent)}><span className="recent-art" style={{ background: `linear-gradient(135deg, ${track.color}, #20252e)` }}><Play size={22} fill="currentColor" /></span><strong>{track.title}</strong><small>{track.artist}</small></button>)}</div></section>
    <section className="assistant-strip"><div className="assistant-icon"><Bot size={22} /></div><div><span className="eyebrow">声线 AI</span><h3>今天想听点什么？</h3><p>说说心情或听歌需求，让助手为你选歌，也可以分析已有歌单。</p></div><button className="secondary-button" onClick={() => changeView('AI 音乐助手')}><MessageCircle size={16} /> 开始对话</button></section>
  </>

  const renderView = () => {
    if (target) {
      if (!detail || detail.item.id !== target.id) return <>
        <button className="secondary-button" onClick={back}>返回</button>
        {!error && <div className="empty-state">正在加载曲库…</div>}
      </>
      return <DirectoryPage detail={{...detail, tracks: detail.tracks.map(t => ({...t, playable: playable(t)}))}} visit={visit} back={back} disabled={busy}
        play={() => available.length && start(available[0], available, true)}>
        {rows(detail.tracks)}
      </DirectoryPage>
    }
    if (activeNav === '首页') return renderHome()
    if (activeNav === 'AI 音乐助手') return <Recommendations account={uid} turns={turns} update={setTurns}
      likes={cloud.likes} recent={recent} current={current} playing={playing} busy={busy}
      play={start} append={track => editQueue(track, 'append')} add={setAdding}/>
    if (activeNav === '歌曲世界杯') return <SongCup account={uid} owner={login.owner}
      player={{info, busy, playing, volume, yieldPlayback, quality: preferences?.quality}} />
    if (activeNav === '探索') return <PageShell eyebrow="网易云音乐" title="探索" description="在顶部输入歌曲、歌手或专辑名称搜索。">
      {!!matches.length && <><h2 className="directory-heading">歌手与专辑资料</h2><Entries items={matches} visit={visit} /></>}
      <h2 className="directory-heading">{query.trim() ? '网易云搜索结果' : '每日推荐'}</h2>
      {loading ? <div className="empty-state">正在读取…</div> : rows(tracks)}{pager}
    </PageShell>
    if (activeNav === '其他平台') return <PageShell eyebrow="只读浏览" title="其他平台" description="可查看 QQ 音乐和酷狗音乐的歌曲资料。歌单和喜欢的音乐由网易云账号管理。">
      <PlatformLibrary query={query.trim()}>{items => rows(items)}</PlatformLibrary>
    </PageShell>
    if (activeNav === '云歌单') return <PageShell eyebrow="网易云音乐" title={cloudList?.name ?? '歌单不可用'}
      description={cloudList?.editable ? '添加和移除歌曲会同步到网易云。' : '点击加号将歌曲加入自己的网易云歌单。'}>
      <button className="text-button" onClick={() => changeView('歌单')}>返回全部歌单</button>
      {cloudList && <button className="text-button" disabled={cloud.reading || cloud.syncing} onClick={cloud.retry}>刷新曲目</button>}
      {cloudList && <button className="secondary-button" onClick={openAgent}><Sparkles size={14} />分析歌单</button>}
      <p role="status">{cloud.syncing ? cloud.message : cloud.progress}</p>
      {cloudList && !!libraryTracks.length && rows(libraryTracks, cloudList)}
    </PageShell>
    if (activeNav === '歌单') return <PageShell eyebrow="网易云音乐" title="歌单" description="在这里管理自建和收藏的网易云歌单。打开歌单时加载曲目。">
      <CloudPanel cloud={cloud} open={openCloud} />
      {cards(cloud.lists)}
    </PageShell>
    if (activeNav === '个人资料') return <section className="profile-page">
      <span className="eyebrow">网易云音乐</span><h1 className="page-title">个人资料</h1>
      <div className="profile-columns">
      <section className="platform-panel identity">
        <div className="identity-head"><Avatar account={user} />
          <div><h2>{user.name}</h2><p>UID {uid}{user.level != null && '　Lv.' + user.level}</p></div>
        </div>
        <p>{user.bio || '还没有填写个人签名'}</p>
        <div className="identity-stats">{Object.entries({ 关注: user.follows, 粉丝: user.fans, 累计听歌: user.listens,
          喜欢: cloud.likes?.size, 歌单: cloud.lists.length }).map(([label, value]) =>
            <div key={label}><strong>{value ?? '—'}</strong><small>{label}</small></div>)}</div>
        <div className="library-actions">
          <button className="secondary-button" disabled={cloud.syncing} onClick={cloud.refresh}>刷新资料和歌单</button>
          <button className="text-button danger" onClick={logout}>退出登录</button>
        </div>
        {cloud.message && <p role="status">{cloud.message}</p>}
        <p>在线播放自然结束时会向网易云同步听歌记录。试听和本地文件不计入。</p>
      </section>
      <MusicPortraitPanel cloud={cloud} analyzing={agentOpen} analyze={analyzeFromProfile}/>
      </div>
    </section>
    if (activeNav === '设置') return <PageShell eyebrow="偏好设置" title="设置" description="偏好和本地缓存按网易云账号隔离。">
      <div className="library-actions platform-settings">
        <button className="secondary-button" onClick={() => changeView('个人资料')}>网易云个人资料</button>
      </div>
      <CachePanel info={info} update={setInfo} />
      {preferences && <div className="settings-list">
        <label>网易云音质 · 以平台实际授权为准
          <select value={preferences.quality} onChange={e => save({quality: e.target.value as Preferences['quality']})}>
            <option value="standard">标准</option><option value="high">极高</option><option value="lossless">无损</option>
          </select></label>
        <label>本地歌曲交叉淡化 {preferences.crossfade_seconds} 秒 · 设为 0 无缝衔接
          <select value={preferences.crossfade_seconds} onChange={e => save({crossfade_seconds: Number(e.target.value)})}>
            {Array.from({length: 13}, (_, n) => <option value={n} key={n}>{n} 秒</option>)}</select></label>
        <label>主题<select value={preferences.theme} onChange={e => save({theme: e.target.value as Preferences['theme']})}>
          <option value="dark">深色</option><option value="light">浅色</option><option value="system">跟随系统</option></select></label>
      </div>}</PageShell>
    if (activeNav === '我喜欢') return <PageShell eyebrow="网易云音乐" title="我喜欢的音乐" description="点击爱心可喜欢或取消喜欢，修改将同步到网易云。">
      <button className="text-button" disabled={cloud.syncing} onClick={cloud.refresh}>刷新喜欢列表</button>
      {cloud.lists.some(p => p.liked_list) && <button className="secondary-button" onClick={openAgent}><Sparkles size={14} />分析歌单</button>}
      {loading || !cloud.likes ? <div className="empty-state">{cloud.likesError || '正在读取…'}</div> :
        <>{tracks.length ? rows(tracks) : <div className="empty-state">暂无喜欢的歌曲</div>}{pager}</>}
    </PageShell>
    if (activeNav === '最近播放') return <PageShell eyebrow="网易云音乐" title="最近播放" description="网易云在线播放自然结束后会同步实际收听时长，试听除外。">
      <button className="text-button" onClick={() => refresh(n => n + 1)}>刷新播放记录</button>
      {rows(recent)}
    </PageShell>
    return <PageShell eyebrow="音源管理" title="本地音乐" description="这里仅管理已关联网易云歌曲的本机文件和离线副本。">{rows(local)}</PageShell>
  }

  return <MediaContext.Provider value={{info, sourceFor, open: setDialog}}><div className="app-shell">
    {dialog && <SourceDialog track={dialog} route={sourceFor(dialog)} info={info} update={setInfo} cloud={cloud} close={() => setDialog(null)}
      next={available.length ? () => { setDialog(null); void start(available[0], available, true) } : undefined}
      play={() => { setDialog(null); void start(dialog, available, true) }} />}
    <aside className="sidebar"><div className="brand"><img className="brand-mark" src="/ShengXian.png" alt="" /><span>声线</span></div><div className="sidebar-label">工作台</div><nav>{navItems.map(({ label, icon: Icon }) => <button key={label} className={`nav-item ${activeNav === label ? 'active' : ''}`} onClick={() => changeView(label as View)}><Icon size={18} /><span>{label}</span></button>)}</nav><div className="sidebar-label library-label">你的音乐</div><nav><button className={`nav-item ${activeNav === '我喜欢' ? 'active' : ''}`} onClick={() => changeView('我喜欢')}><Heart size={18} /><span>我喜欢的音乐</span></button><button className={`nav-item ${activeNav === '最近播放' ? 'active' : ''}`} onClick={() => changeView('最近播放')}><MessageCircle size={18} /><span>最近播放</span></button><button className={`nav-item ${activeNav === '本地音乐' ? 'active' : ''}`} onClick={() => changeView('本地音乐')}><Download size={18} /><span>本地音乐</span></button></nav><div className="sidebar-spacer" /><button className={`nav-item ${activeNav === '设置' ? 'active' : ''}`} onClick={() => changeView('设置')}><Settings size={18} /><span>设置</span></button><button className="profile" aria-label="个人资料" onClick={() => changeView('个人资料')}>
      <Avatar account={user} /><div><strong>{user.name}</strong><small>网易云音乐 · 个人资料</small></div></button></aside>
    <main className="main-content"><header className="topbar">{activeNav === '歌曲世界杯' ? <div className="cup-crumb"><Trophy size={17} />歌曲世界杯</div> : <div className="search-box"><Search size={18} /><input value={query} onChange={(event) => { setTrail([]); setQuery(event.target.value); setPage(0); if (activeNav !== '其他平台') setActiveNav('探索') }} maxLength={120} placeholder={activeNav === '其他平台' ? '搜索当前平台的歌曲' : '搜索网易云歌曲、歌手、专辑'} aria-label="搜索" /></div>}{activeNav === 'AI 音乐助手' ? <button className="ai-button" onClick={openAgent}><ListMusic size={16}/> 分析歌单</button> :
        <button className="ai-button" onClick={() => changeView('AI 音乐助手')}><Sparkles size={16} /> AI 音乐助手</button>}</header>{(error || cloud.error || cloud.likesError) && <div className="status-banner" role="status">{error || cloud.error || cloud.likesError}</div>}<div className="content-scroll">{renderView()}</div></main>
    {agentOpen && <PlaylistAgent cloud={cloud} selected={activeNav === '云歌单' || profileAnalysis ? cloudList : undefined}
      loaded={libraryTracks.length > 0} choose={list => profileAnalysis ? analyzeFromProfile(list.id) : openCloud(list, true)}
      close={() => setAgentOpen(false)} />}
    {adding && <dialog className="list-dialog" ref={node => { if (node && !node.open) node.showModal() }}
      onCancel={() => setAdding(null)}>
      <h3>将《{adding.title}》加入歌单</h3>
      {!cloud.online && <p>{cloud.syncing ? '正在同步…' : '歌单暂不可用，请在歌单页重新同步。'}</p>}
      {cloud.lists.filter(p => p.editable).map(p => <button className="secondary-button" key={p.id}
        disabled={!cloud.online || cloud.writing || cloud.syncing || (activeNav === '云歌单' && p.id === cloudId && !target)}
        onClick={() => changeTrack(p, adding)}>{p.name}</button>)}
      <form className="create-list" onSubmit={async event => {
        event.preventDefault()
        if (!adding.netease_id || !name.trim()) return
        try {
          if (await cloud.change('创建私密歌单「' + name.trim() + '」并加入《' + adding.title + '》',
            { op: 'create', name: name.trim(), song: adding.netease_id })) {
            setAdding(null); setName('')
          }
        } catch (e) { setAdding(null); fail(e as Error) }
      }}>
        <input aria-label="歌单名称" placeholder="新网易云歌单名称" maxLength={40} value={name} onChange={e => setName(e.target.value)} />
        <button className="secondary-button" disabled={!name.trim() || cloud.writing || !cloud.online}>新建并加入</button>
      </form>
      <button className="text-button" onClick={() => setAdding(null)}>取消</button>
    </dialog>}
    <PlayerBar onVisit={visit} current={current && withLike(current)} playing={playing} status={status} busy={busy}
      cover={<Cover key={current?.id} track={current} mini />}
      position={position} readPosition={readPosition} duration={duration || (current?.duration_ms ?? 0) / 1000}
      preview={preview} onPreview={setPreview} onSeek={seek} onSkip={skip}
      onPlay={() => current && start(current, queue)}
      mode={mode} onMode={setMode} queue={playback.map(withLike)} onEdit={(track, remove) => editQueue(track, remove ? 'remove' : 'next')}
      onLike={toggleLike} onAdd={setAdding} volume={volume ?? 100}
      onVolume={setVolume} ordered={queue.map(withLike)} analyser={analyser} quality={quality} lyricOffset={lyricOffset} />
  </div></MediaContext.Provider>
}

function Cover({ track, mini = false }: { track: Track | null; mini?: boolean }) {
  const [failed, setFailed] = useState<string[]>([])
  const url = [track?.cover_url, track?.cover_fallback].find(src => src && !failed.includes(src))
  return <span className={mini ? 'mini-cover' : 'track-cover'} style={{ background: track?.color }}>
    {url ? <img src={coverUrl(url)} alt="" loading="lazy" referrerPolicy="no-referrer"
      onError={() => setFailed(prev => [...prev, url])} /> : <Album size={18} />}
  </span>
}

function TrackList({ tracks, current, playing, onSelect, onLike, onAdd, onRemove, onAppend, queueBusy }: {
  onAppend?: (track: Track) => void; queueBusy?: boolean
  onAdd: (track: Track) => void; onRemove?: (track: Track) => void
  tracks: Track[]; current: Track | null; playing: boolean
  onSelect: (track: Track) => void; onLike: (track: Track) => void
}) {
  const {info, open, sourceFor} = useContext(MediaContext)
  if (!tracks.length) return <div className="empty-state">没有找到匹配的歌曲</div>
  const label = (t: Track) => {
    if (!t.netease_id) return sourceLabels[t.availability]
    const source = info?.sources[t.netease_id]
    if (sourceFor(t) === 'netease') return '网易云在线 · 播放时验证'
    return sourceFor(t) === 'local' && source ? (source.cached ? '离线 · ' : '本地 · ') + source.format.toUpperCase() : '打开网易云 / 关联音频'
  }
  const multi = tracks.some(t => (t.disc ?? 1) > 1)
  return <div className="track-list">{tracks.map((track, index) =>
    <div className={`track-row ${sameTrack(current, track) ? 'selected' : ''}`} key={track.slot_id ?? track.id}>
      <button className="track-select" onClick={() => onSelect(track)}>
        <span className="track-index">{sameTrack(current, track) && playing
          ? <span className="playing-bars"><i /><i /><i /></span> : (multi && track.disc ? track.disc + '·' : '') + String(track.position ?? index + 1).padStart(2, '0')}</span>
        <Cover track={track} />
        <span className="track-meta"><strong>{track.title}</strong>
          <small>{track.artist} · {providerNames[track.provider as Provider] ?? 'MusicBrainz'} · {label(track)}</small>
        </span>
        <span className="track-album">{track.album}</span>
      </button>
      <div className="track-actions">
        {track.netease_id && <button className="text-button" title="音源与网易云歌单" aria-label={'管理音源 ' + track.title}
          onClick={() => open(track)}><Cloud size={17} /></button>}
        <TrackInfoButton track={track} />
        {onAppend && <button className="text-button" title={!track.netease_id ? label(track)
          : sameTrack(current, track) ? '当前歌曲' : '加入播放队列末尾'}
          aria-label={`加入播放队列末尾 ${track.title}`} disabled={queueBusy || !track.netease_id || sameTrack(current, track)}
          onClick={() => onAppend(track)}><ListEnd size={17} /></button>}
        <button className="text-button" disabled={!track.netease_id} title="加入网易云歌单" aria-label={`加入歌单 ${track.title}`} onClick={() => onAdd(track)}><Plus size={16} /></button>
        {onRemove && <button className="text-button" onClick={() => onRemove(track)}>移除</button>}
      </div>
      <button className="row-heart" disabled={track.liked == null} aria-label={`${track.liked ? '取消喜欢' : '喜欢'} ${track.title}`}
        aria-pressed={!!track.liked} onClick={() => onLike(track)}>
        <Heart size={17} fill={track.liked ? 'currentColor' : 'none'} />
      </button>
      <span className="track-duration">{track.duration}</span>
    </div>
  )}</div>
}

function PageShell({ eyebrow, title, description, children }: { eyebrow: string; title: string; description: string; children: ReactNode }) {
  return <section className="page-shell"><span className="eyebrow">{eyebrow}</span><h1 className="page-title">{title}</h1><p className="page-description">{description}</p><div className="page-content">{children}</div></section>
}

export default App
