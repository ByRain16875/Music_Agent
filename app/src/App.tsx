import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Album, Bot, Compass, Download, Heart, Home, Library, ListMusic, MessageCircle, MoreHorizontal, Play, Plus, Search, Settings, SkipBack, SkipForward, Sparkles, Square } from 'lucide-react'
import { coverUrl, musicApi, type Playlist, type Track } from './api'

const clock = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`

const navItems = [
  { label: '首页', icon: Home },
  { label: '探索', icon: Compass },
  { label: '音乐库', icon: Library },
  { label: '歌单', icon: ListMusic },
]
type View = '首页' | '探索' | '音乐库' | '歌单' | '我喜欢' | '最近播放' | '本地音乐' | '设置'

const sourceLabels = {
  playable: '可播放',
  pending: '音源待确认',
  candidate: '候选音源暂不可用',
  unavailable: '已匹配，网易云接口暂不可用',
  unmatched: '尚未匹配音源',
}

function App() {
  const [playableOnly, setPlayableOnly] = useState(true)
  const [activeNav, setActiveNav] = useState<View>('首页')
  const [tracks, setTracks] = useState<Track[]>([])
  const [recent, setRecent] = useState<Track[]>([])
  const [libraryTracks, setLibraryTracks] = useState<Track[]>([])
  const [playlists, setPlaylists] = useState<Playlist[]>([])
  const [current, setCurrent] = useState<Track | null>(null)
  const [status, setStatus] = useState('stopped')
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<number | null>(null)
  const [position, setPosition] = useState(0)
  const [page, setPage] = useState(0)
  const playing = status !== 'stopped' && status !== 'paused'
  const [query, setQuery] = useState('')
  const liked = current?.liked
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    if (activeNav !== '首页' && activeNav !== '探索') return
    let cancelled = false
    setLoading(true)
    const timer = window.setTimeout(async () => {
      try {
        const home = activeNav === '首页' && !query.trim() ? await musicApi.home() : null
        const items = home ? home.recommendations : await musicApi.search(query, page * 50, playableOnly)
        if (cancelled) return
        if (home) setRecent(home.recent)
        setTracks(items)
        setCurrent(previous => previous || items.find(t => t.playable) || items[0] || null)
        setError('')
      } catch (err) {
        if (!cancelled) {
          setTracks([])
          setError(err instanceof Error ? err.message : '无法加载音乐库')
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }, query ? 220 : 0)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [activeNav, query, page, playableOnly])

  useEffect(() => {
    if (!current || status === 'stopped' || busy || preview !== null) return
    let cancelled = false
    let timer: number
    const poll = async () => {
      try {
        const state = await musicApi.control(current.id, 'state')
        if (cancelled) return
        setStatus(state.status)
        setPosition(state.position)
        if (state.status !== 'stopped') timer = window.setTimeout(poll, 1800)
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : '无法读取播放状态')
        }
      }
    }
    timer = window.setTimeout(poll, 1500)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [current, status, busy, preview])

  useEffect(() => {
    if (activeNav === '我喜欢') musicApi.likes().then(setLibraryTracks).catch(() => setLibraryTracks([]))
    if (activeNav === '最近播放') musicApi.recent().then(setLibraryTracks).catch(() => setLibraryTracks(recent))
    if (activeNav === '本地音乐') musicApi.local().then(setLibraryTracks).catch(() => setLibraryTracks([]))
    if (activeNav === '歌单') musicApi.playlists().then(setPlaylists).catch(() => setPlaylists([]))
  }, [activeNav, recent])

  const visibleRecent = useMemo(() => recent.slice(0, 3), [recent])
  const selectTrack = async (track: Track, stop = false) => {
    if (busy) return
    if (!track.playable) {
      setError(`《${track.title}》${sourceLabels[track.availability]}`)
      return
    }
    const action = stop ? 'stop' : current?.id !== track.id || status === 'stopped'
      ? 'play' : playing ? 'pause' : 'resume'
    setBusy(true)
    setPreview(null)
    setError('')
    try {
      const state = await musicApi.control(track.id, action)
      setCurrent(track)
      setStatus(state.status)
      setPosition(state.position)
      if (action === 'play') setRecent(items => [track, ...items.filter(t => t.id !== track.id)].slice(0, 20))
    } catch (err) {
      setError(err instanceof Error ? err.message : '播放失败')
    } finally {
      setBusy(false)
    }
  }
  const changeView = (view: View) => {
    setActiveNav(view)
    setPage(0)
    setQuery('')
    setError('')
  }
  const seek = async (seconds: number) => {
    setPreview(null)
    if (!current || busy || status === 'stopped') return
    setBusy(true)
    setError('')
    try {
      const state = await musicApi.control(current.id, 'seek', seconds)
      setPosition(state.position)
      setStatus(state.status)
    } catch (err) {
      setError(err instanceof Error ? err.message : '跳转失败')
    } finally {
      setBusy(false)
    }
  }
  const toggleLike = async (track: Track) => {
    try {
      const updated = await musicApi.like(track.id, !track.liked)
      setCurrent(item => item?.id === updated.id ? updated : item)
      const replace = (items: Track[]) => items.map(t => t.id === updated.id ? updated : t)
      setTracks(replace)
      setRecent(replace)
      setLibraryTracks(items => activeNav === '我喜欢' && !updated.liked
        ? items.filter(t => t.id !== updated.id) : replace(items))
    } catch { setError('收藏更新失败') }
  }
  const available = (['我喜欢', '最近播放', '本地音乐'].includes(activeNav) ? libraryTracks : tracks)
    .filter(t => t.playable)
  const skip = (direction: number) => {
    const i = available.findIndex(t => t.id === current?.id)
    const next = available[i < 0 ? 0 : (i + direction + available.length) % available.length]
    if (next && next.id !== current?.id) selectTrack(next)
  }
  const createPlaylist = () => {
    const name = window.prompt('歌单名称', '我的新歌单')?.trim()
    if (!name) return
    musicApi.createPlaylist({ name, description: '', is_public: false }).then((playlist) => setPlaylists((items) => [...items, playlist])).catch(() => setError('歌单创建失败'))
  }

  const renderHome = () => <>
    <section className="hero"><div className="hero-copy"><span className="eyebrow">音乐目录</span><h1>让音乐，<em>贴近</em>你的每一种情绪。</h1><p>首页只展示有可用音源的歌曲，完整曲库可在探索中查看。</p><button className="primary-button" disabled={busy || !available.length || loading} onClick={() => selectTrack(available[0])}><Play size={16} fill="currentColor" /> {playing && available[0]?.id === current?.id ? '暂停播放' : '开始播放'}</button></div><div className="hero-art"><div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" /><div className="art-disc"><span>WAV<br /><b>DAILY</b></span></div><div className="art-caption">CATALOG <span>MPV</span></div></div></section>
    <section className="section"><div className="section-heading"><div><span className="eyebrow">曲库</span><h2>{query ? `搜索结果：${query}` : '最新可播放'}</h2></div><button className="text-button" onClick={() => changeView('探索')}>探索曲库 <SkipForward size={14} /></button></div>{loading ? <div className="empty-state">正在加载曲库…</div> : !tracks.length ? <div className="empty-state">暂无已确认的可播放歌曲，可在探索中取消“仅显示可播放歌曲”查看匹配状态。</div> : <TrackList tracks={tracks} current={current} playing={playing} onSelect={selectTrack} onLike={toggleLike} />}</section>
    <section className="section split-section"><div className="section-heading"><div><span className="eyebrow">继续沉浸</span><h2>最近播放</h2></div><button className="text-button" onClick={() => changeView('最近播放')}>历史记录 <SkipForward size={14} /></button></div><div className="recent-grid">{visibleRecent.map((track) => <button className="recent-card" key={track.id} onClick={() => selectTrack(track)}><span className="recent-art" style={{ background: `linear-gradient(135deg, ${track.color}, #20252e)` }}><Play size={22} fill="currentColor" /></span><strong>{track.title}</strong><small>{track.artist}</small></button>)}</div></section>
    <section className="assistant-strip"><div className="assistant-icon"><Bot size={22} /></div><div><span className="eyebrow">声线 AI</span><h3>不知道现在该听什么？</h3><p>告诉我你此刻的心情，我来帮你找到合适的歌。</p></div><button className="secondary-button"><MessageCircle size={16} /> 开始对话</button></section>
  </>

  const renderView = () => {
    if (activeNav === '首页') return renderHome()
    if (activeNav === '探索') return <PageShell eyebrow="发现新声音" title="探索" description="按关键词搜索歌曲、歌手、专辑，找到下一首喜欢的歌。">
      <label className="availability-filter"><input type="checkbox" checked={playableOnly}
        onChange={event => { setPlayableOnly(event.target.checked); setPage(0) }} />仅显示可播放歌曲</label>
      {loading ? <div className="empty-state">正在加载曲库…</div> : !tracks.length && playableOnly ?
        <div className="empty-state">没有可播放的结果，可取消勾选查看全部录音。</div> : <TrackList tracks={tracks} current={current} playing={playing} onSelect={selectTrack} onLike={toggleLike} />}
      <div className="pager">
        <button disabled={!page || loading} onClick={() => setPage(page - 1)}>上一页</button>
        第 {page + 1} 页
        <button disabled={tracks.length < 50 || loading} onClick={() => setPage(page + 1)}>下一页</button>
      </div></PageShell>
    if (activeNav === '音乐库') return <PageShell eyebrow="你的收藏" title="音乐库" description="收藏、最近播放和下载内容都在这里。"><div className="library-actions"><button className="secondary-button" onClick={() => changeView('我喜欢')}><Heart size={16} /> 我喜欢</button><button className="secondary-button" onClick={() => changeView('最近播放')}><MessageCircle size={16} /> 最近播放</button><button className="secondary-button" onClick={() => changeView('本地音乐')}><Download size={16} /> 本地音乐</button></div></PageShell>
    if (activeNav === '歌单') return <PageShell eyebrow="整理你的音乐" title="歌单" description="创建主题歌单，按你的方式组织音乐。"><div className="playlist-grid"><button className="playlist-create" onClick={createPlaylist}><Plus size={22} /><strong>新建歌单</strong><small>从零开始整理收藏</small></button>{playlists.map((playlist) => <div className="playlist-card" key={playlist.id}><span className="playlist-art"><ListMusic size={22} /></span><strong>{playlist.name}</strong><small>{playlist.track_ids.length} 首歌曲</small></div>)}</div></PageShell>
    if (activeNav === '设置') return <PageShell eyebrow="偏好设置" title="设置" description="调整播放、音质和隐私偏好。"><div className="settings-list"><label><span>音质</span><select defaultValue="high"><option value="standard">标准</option><option value="high">高品质</option><option value="lossless">无损</option></select></label><label><span>自动播放</span><input type="checkbox" defaultChecked /></label><label><span>主题</span><select defaultValue="dark"><option value="dark">深色</option><option value="light">浅色</option><option value="system">跟随系统</option></select></label></div></PageShell>
    const titles: Record<string, [string, string]> = { '我喜欢': ['我喜欢的音乐', '收藏过的歌曲会显示在这里。'], '最近播放': ['最近播放', '继续收听你最近播放过的音乐。'], '本地音乐': ['本地音乐', '扫描后的本地文件会显示在这里。'] }
    const [title, description] = titles[activeNav]
    return <PageShell eyebrow="你的音乐" title={title} description={description}>{libraryTracks.length ? <TrackList tracks={libraryTracks} current={current} playing={playing} onSelect={selectTrack} onLike={toggleLike} /> : <div className="empty-state">这里还没有歌曲</div>}</PageShell>
  }

  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><span className="brand-mark">声</span><span>声线</span></div><div className="sidebar-label">工作台</div><nav>{navItems.map(({ label, icon: Icon }) => <button key={label} className={`nav-item ${activeNav === label ? 'active' : ''}`} onClick={() => changeView(label as View)}><Icon size={18} /><span>{label}</span></button>)}</nav><div className="sidebar-label library-label">你的音乐</div><nav><button className={`nav-item ${activeNav === '我喜欢' ? 'active' : ''}`} onClick={() => changeView('我喜欢')}><Heart size={18} /><span>我喜欢的音乐</span></button><button className={`nav-item ${activeNav === '最近播放' ? 'active' : ''}`} onClick={() => changeView('最近播放')}><MessageCircle size={18} /><span>最近播放</span></button><button className={`nav-item ${activeNav === '本地音乐' ? 'active' : ''}`} onClick={() => changeView('本地音乐')}><Download size={18} /><span>本地音乐</span></button></nav><div className="sidebar-spacer" /><button className={`nav-item ${activeNav === '设置' ? 'active' : ''}`} onClick={() => changeView('设置')}><Settings size={18} /><span>设置</span></button><div className="profile"><div className="avatar">林</div><div><strong>林默</strong><small>个人空间</small></div><MoreHorizontal size={18} /></div></aside>
    <main className="main-content"><header className="topbar"><div className="search-box"><Search size={18} /><input value={query} onChange={(event) => { setQuery(event.target.value); setPage(0); setActiveNav('探索') }} placeholder="搜索歌曲、歌手、专辑" aria-label="搜索" /></div><button className="ai-button"><Sparkles size={16} /> AI 音乐助手</button></header>{error && <div className="status-banner" role="status">{error}</div>}<div className="content-scroll">{renderView()}</div></main>
    <footer className="player-bar">
      <div className="now-playing">
        <Cover key={current?.id} track={current} mini />
        <div><strong>{current?.title ?? '暂无歌曲'}</strong><small>{current?.artist ?? '等待加载'}</small></div>
        <button disabled={!current} className={liked ? 'liked' : ''} onClick={() => current && toggleLike(current)} aria-pressed={!!liked} aria-label="喜欢"><Heart size={17} fill={liked ? 'currentColor' : 'none'} /></button>
      </div>
      <div className="player-controls">
        <div className="control-buttons">
          <button disabled={busy || available.length < 2} onClick={() => skip(-1)} aria-label="上一首"><SkipBack size={18} fill="currentColor" /></button>
          <button className="play-button" disabled={busy || !current?.playable} onClick={() => current && selectTrack(current)} aria-label={playing ? '暂停' : '播放'}>{playing ? <span className="pause-icon"><i /><i /></span> : <Play size={18} fill="currentColor" />}</button>
          <button disabled={busy || available.length < 2} onClick={() => skip(1)} aria-label="下一首"><SkipForward size={18} fill="currentColor" /></button>
        </div>
        <div className="progress">
          <span>{clock(preview ?? position)}</span>
          <input type="range" className="seek-bar" aria-label="播放进度" aria-valuetext={clock(preview ?? position)}
            disabled={busy || !current?.duration_ms || status === 'stopped'}
            min={0} max={(current?.duration_ms || 1000) / 1000} step={0.1}
            value={preview ?? position}
            onChange={e => setPreview(e.currentTarget.valueAsNumber)}
            onPointerUp={e => seek(e.currentTarget.valueAsNumber)}
            onPointerCancel={() => setPreview(null)}
            onKeyUp={e => { if (preview !== null) seek(e.currentTarget.valueAsNumber) }}
            onBlur={() => setPreview(null)} />
          <span>{current?.duration ?? '--:--'}</span>
        </div>
      </div>
      <div className="player-extra">
        {busy ? '正在连接…' : status === 'paused' ? '已暂停' : playing ? 'mpv 播放中' : 'mpv'}
        <button disabled={busy || status === 'stopped'} onClick={() => current && selectTrack(current, true)} aria-label="停止"><Square size={16} /></button>
      </div>
    </footer>
  </div>
}

function Cover({ track, mini = false }: { track: Track | null; mini?: boolean }) {
  const [failed, setFailed] = useState<string[]>([])
  const url = [track?.cover_url, track?.cover_fallback].find(src => src && !failed.includes(src))
  return <span className={mini ? 'mini-cover' : 'track-cover'} style={{ background: track?.color }}>
    {url ? <img src={coverUrl(url)} alt="" loading="lazy" referrerPolicy="no-referrer"
      onError={() => setFailed(prev => [...prev, url])} /> : <Album size={18} />}
  </span>
}

function TrackList({ tracks, current, playing, onSelect, onLike }: {
  tracks: Track[]; current: Track | null; playing: boolean
  onSelect: (track: Track) => void; onLike: (track: Track) => void
}) {
  if (!tracks.length) return <div className="empty-state">没有找到匹配的歌曲</div>
  return <div className="track-list">{tracks.map((track, index) =>
    <div className={`track-row ${current?.id === track.id ? 'selected' : ''}`} key={track.id}>
      <button className="track-select" onClick={() => onSelect(track)}>
        <span className="track-index">{current?.id === track.id && playing
          ? <span className="playing-bars"><i /><i /><i /></span> : String(index + 1).padStart(2, '0')}</span>
        <Cover track={track} />
        <span className="track-meta"><strong>{track.title}</strong>
          <small>{track.artist} · {track.provider === "netease" ? "网易云" : "MusicBrainz"} · {sourceLabels[track.availability]}</small>
        </span>
        <span className="track-album">{track.album}</span>
      </button>
      <button className="row-heart" aria-label={`${track.liked ? '取消收藏' : '收藏'} ${track.title}`}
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
