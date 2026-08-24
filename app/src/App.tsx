import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Album, Bot, Compass, Download, Heart, Home, Library, ListMusic, MessageCircle, MoreHorizontal, Play, Plus, Search, Settings, SkipBack, SkipForward, Sparkles, Volume2 } from 'lucide-react'
import { musicApi, type Playlist, type Track } from './api'

const fallbackTracks: Track[] = [
  { id: 'm83-midnight-city', title: 'Midnight City', artist: 'M83', album: "Hurry Up, We're Dreaming", duration: '4:03', mood: 'evening', color: '#ff8a65' },
  { id: 'radiohead-right-place', title: 'Everything In Its Right Place', artist: 'Radiohead', album: 'Kid A', duration: '4:11', mood: 'focus', color: '#6c8cff' },
  { id: 'petit-biscuit-sunset', title: 'Sunset Lover', artist: 'Petit Biscuit', album: 'Presence', duration: '3:58', mood: 'evening', color: '#f2bd5c' },
  { id: 'the-xx-intro', title: 'Intro', artist: 'The xx', album: 'xx', duration: '2:07', mood: 'chill', color: '#7bc7b1' },
]

const navItems = [
  { label: '首页', icon: Home },
  { label: '探索', icon: Compass },
  { label: '音乐库', icon: Library },
  { label: '歌单', icon: ListMusic },
]
type View = '首页' | '探索' | '音乐库' | '歌单' | '我喜欢' | '最近播放' | '本地音乐' | '设置'

function App() {
  const [activeNav, setActiveNav] = useState<View>('首页')
  const [tracks, setTracks] = useState<Track[]>(fallbackTracks)
  const [recommendations, setRecommendations] = useState<Track[]>(fallbackTracks)
  const [recent, setRecent] = useState<Track[]>(fallbackTracks.slice(0, 3))
  const [libraryTracks, setLibraryTracks] = useState<Track[]>([])
  const [playlists, setPlaylists] = useState<Playlist[]>([])
  const [current, setCurrent] = useState<Track>(fallbackTracks[0])
  const [playing, setPlaying] = useState(false)
  const [query, setQuery] = useState('')
  const [liked, setLiked] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    musicApi.home().then((data) => {
      if (data.recommendations.length) {
        setRecommendations(data.recommendations)
        setTracks(data.recommendations)
        setCurrent(data.recommendations[0])
      }
      if (data.recent.length) setRecent(data.recent)
    }).catch(() => setError('后端暂不可用，当前显示离线推荐')).finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    if (!query.trim()) {
      setTracks(recommendations.length ? recommendations : fallbackTracks)
      return
    }
    const timer = window.setTimeout(() => musicApi.search(query).then(setTracks).catch(() => setError('搜索服务暂不可用')), 220)
    return () => window.clearTimeout(timer)
  }, [query, recommendations])

  useEffect(() => {
    if (activeNav === '我喜欢') musicApi.likes().then(setLibraryTracks).catch(() => setLibraryTracks([]))
    if (activeNav === '最近播放') musicApi.recent().then(setLibraryTracks).catch(() => setLibraryTracks(recent))
    if (activeNav === '本地音乐') musicApi.local().then(setLibraryTracks).catch(() => setLibraryTracks([]))
    if (activeNav === '歌单') musicApi.playlists().then(setPlaylists).catch(() => setPlaylists([]))
  }, [activeNav, recent])

  const visibleRecent = useMemo(() => recent.slice(0, 3), [recent])
  const selectTrack = (track: Track) => {
    setCurrent(track)
    setPlaying(true)
    setLiked(Boolean(track.liked))
    setRecent((items) => [track, ...items.filter((item) => item.id !== track.id)].slice(0, 10))
    musicApi.playback(track.id).catch(() => undefined)
  }
  const changeView = (view: View) => {
    setActiveNav(view)
    setQuery('')
    setError('')
  }
  const toggleLike = () => {
    const next = !liked
    setLiked(next)
    setCurrent((track) => ({ ...track, liked: next }))
    setTracks((items) => items.map((track) => track.id === current.id ? { ...track, liked: next } : track))
    musicApi.like(current.id, next).catch(() => setLiked(!next))
  }
  const createPlaylist = () => {
    const name = window.prompt('歌单名称', '我的新歌单')?.trim()
    if (!name) return
    musicApi.createPlaylist({ name, description: '', is_public: false }).then((playlist) => setPlaylists((items) => [...items, playlist])).catch(() => setError('歌单创建失败'))
  }

  const renderHome = () => <>
    <section className="hero"><div className="hero-copy"><span className="eyebrow">今日为你推荐</span><h1>让音乐，<em>贴近</em>你的每一种情绪。</h1><p>根据你的收听习惯，声线每天为你挑选值得重复的声音。</p><button className="primary-button" onClick={() => tracks[0] && selectTrack(tracks[0])}><Play size={16} fill="currentColor" /> 开始播放</button></div><div className="hero-art"><div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" /><div className="art-disc"><span>WAV<br /><b>DAILY</b></span></div><div className="art-caption">VOL. 018 <span>2024.08.18</span></div></div></section>
    <section className="section"><div className="section-heading"><div><span className="eyebrow">为你精选</span><h2>{query ? `搜索结果：${query}` : '每日推荐'}</h2></div><button className="text-button" onClick={() => changeView('探索')}>查看全部 <SkipForward size={14} /></button></div>{loading ? <div className="empty-state">正在加载推荐…</div> : <TrackList tracks={tracks} current={current} playing={playing} onSelect={selectTrack} />}</section>
    <section className="section split-section"><div className="section-heading"><div><span className="eyebrow">继续沉浸</span><h2>最近播放</h2></div><button className="text-button" onClick={() => changeView('最近播放')}>历史记录 <SkipForward size={14} /></button></div><div className="recent-grid">{visibleRecent.map((track) => <button className="recent-card" key={track.id} onClick={() => selectTrack(track)}><span className="recent-art" style={{ background: `linear-gradient(135deg, ${track.color}, #20252e)` }}><Play size={22} fill="currentColor" /></span><strong>{track.title}</strong><small>{track.artist}</small></button>)}</div></section>
    <section className="assistant-strip"><div className="assistant-icon"><Bot size={22} /></div><div><span className="eyebrow">声线 AI</span><h3>不知道现在该听什么？</h3><p>告诉我你此刻的心情，我来帮你找到合适的歌。</p></div><button className="secondary-button"><MessageCircle size={16} /> 开始对话</button></section>
  </>

  const renderView = () => {
    if (activeNav === '首页') return renderHome()
    if (activeNav === '探索') return <PageShell eyebrow="发现新声音" title="探索" description="按关键词搜索歌曲、歌手、专辑，找到下一首喜欢的歌。"><TrackList tracks={tracks} current={current} playing={playing} onSelect={selectTrack} /></PageShell>
    if (activeNav === '音乐库') return <PageShell eyebrow="你的收藏" title="音乐库" description="收藏、最近播放和下载内容都在这里。"><div className="library-actions"><button className="secondary-button" onClick={() => changeView('我喜欢')}><Heart size={16} /> 我喜欢</button><button className="secondary-button" onClick={() => changeView('最近播放')}><MessageCircle size={16} /> 最近播放</button><button className="secondary-button" onClick={() => changeView('本地音乐')}><Download size={16} /> 本地音乐</button></div></PageShell>
    if (activeNav === '歌单') return <PageShell eyebrow="整理你的音乐" title="歌单" description="创建主题歌单，按你的方式组织音乐。"><div className="playlist-grid"><button className="playlist-create" onClick={createPlaylist}><Plus size={22} /><strong>新建歌单</strong><small>从零开始整理收藏</small></button>{playlists.map((playlist) => <div className="playlist-card" key={playlist.id}><span className="playlist-art"><ListMusic size={22} /></span><strong>{playlist.name}</strong><small>{playlist.track_ids.length} 首歌曲</small></div>)}</div></PageShell>
    if (activeNav === '设置') return <PageShell eyebrow="偏好设置" title="设置" description="调整播放、音质和隐私偏好。"><div className="settings-list"><label><span>音质</span><select defaultValue="high"><option value="standard">标准</option><option value="high">高品质</option><option value="lossless">无损</option></select></label><label><span>自动播放</span><input type="checkbox" defaultChecked /></label><label><span>主题</span><select defaultValue="dark"><option value="dark">深色</option><option value="light">浅色</option><option value="system">跟随系统</option></select></label></div></PageShell>
    const titles: Record<string, [string, string]> = { '我喜欢': ['我喜欢的音乐', '收藏过的歌曲会显示在这里。'], '最近播放': ['最近播放', '继续收听你最近播放过的音乐。'], '本地音乐': ['本地音乐', '扫描后的本地文件会显示在这里。'] }
    const [title, description] = titles[activeNav]
    return <PageShell eyebrow="你的音乐" title={title} description={description}>{libraryTracks.length ? <TrackList tracks={libraryTracks} current={current} playing={playing} onSelect={selectTrack} /> : <div className="empty-state">这里还没有歌曲</div>}</PageShell>
  }

  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><span className="brand-mark">声</span><span>声线</span></div><div className="sidebar-label">工作台</div><nav>{navItems.map(({ label, icon: Icon }) => <button key={label} className={`nav-item ${activeNav === label ? 'active' : ''}`} onClick={() => changeView(label as View)}><Icon size={18} /><span>{label}</span></button>)}</nav><div className="sidebar-label library-label">你的音乐</div><nav><button className={`nav-item ${activeNav === '我喜欢' ? 'active' : ''}`} onClick={() => changeView('我喜欢')}><Heart size={18} /><span>我喜欢的音乐</span></button><button className={`nav-item ${activeNav === '最近播放' ? 'active' : ''}`} onClick={() => changeView('最近播放')}><MessageCircle size={18} /><span>最近播放</span></button><button className={`nav-item ${activeNav === '本地音乐' ? 'active' : ''}`} onClick={() => changeView('本地音乐')}><Download size={18} /><span>本地音乐</span></button></nav><div className="sidebar-spacer" /><button className={`nav-item ${activeNav === '设置' ? 'active' : ''}`} onClick={() => changeView('设置')}><Settings size={18} /><span>设置</span></button><div className="profile"><div className="avatar">林</div><div><strong>林默</strong><small>个人空间</small></div><MoreHorizontal size={18} /></div></aside>
    <main className="main-content"><header className="topbar"><div className="search-box"><Search size={18} /><input value={query} onChange={(event) => { setQuery(event.target.value); if (activeNav !== '首页' && activeNav !== '探索') setActiveNav('探索') }} placeholder="搜索歌曲、歌手、专辑或歌词" aria-label="搜索" /></div><button className="ai-button"><Sparkles size={16} /> AI 音乐助手</button></header><div className="content-scroll">{error && <div className="status-banner" role="status">{error}</div>}{renderView()}</div></main>
    <footer className="player-bar"><div className="now-playing"><span className="mini-cover" style={{ background: current.color }}><Album size={18} /></span><div><strong>{current.title}</strong><small>{current.artist}</small></div><button className={liked ? 'liked' : ''} onClick={toggleLike} aria-label="喜欢"><Heart size={17} fill={liked ? 'currentColor' : 'none'} /></button></div><div className="player-controls"><div className="control-buttons"><button aria-label="上一首"><SkipBack size={18} fill="currentColor" /></button><button className="play-button" onClick={() => { setPlaying(!playing); musicApi.playback(current.id, playing ? 'pause' : 'play').catch(() => undefined) }} aria-label={playing ? '暂停' : '播放'}>{playing ? <span className="pause-icon"><i /><i /></span> : <Play size={18} fill="currentColor" />}</button><button aria-label="下一首"><SkipForward size={18} fill="currentColor" /></button></div><div className="progress"><span>1:24</span><div className="progress-track"><div className="progress-value" /></div><span>{current.duration}</span></div></div><div className="player-extra"><Volume2 size={18} /><div className="volume-track"><div /></div><button aria-label="播放队列"><ListMusic size={18} /></button></div></footer>
  </div>
}

function TrackList({ tracks, current, playing, onSelect }: { tracks: Track[]; current: Track; playing: boolean; onSelect: (track: Track) => void }) {
  if (!tracks.length) return <div className="empty-state">没有找到匹配的歌曲</div>
  return <div className="track-list">{tracks.map((track, index) => <button className={`track-row ${current.id === track.id ? 'selected' : ''}`} key={track.id} onClick={() => onSelect(track)}><span className="track-index">{current.id === track.id && playing ? <span className="playing-bars"><i /><i /><i /></span> : String(index + 1).padStart(2, '0')}</span><span className="track-cover" style={{ background: track.color }}><Album size={20} /></span><span className="track-meta"><strong>{track.title}</strong><small>{track.artist}</small></span><span className="track-album">{track.album}</span><Heart size={17} className="row-heart" fill={track.liked ? 'currentColor' : 'none'} /><span className="track-duration">{track.duration}</span></button>)}</div>
}

function PageShell({ eyebrow, title, description, children }: { eyebrow: string; title: string; description: string; children: ReactNode }) {
  return <section className="page-shell"><span className="eyebrow">{eyebrow}</span><h1 className="page-title">{title}</h1><p className="page-description">{description}</p><div className="page-content">{children}</div></section>
}

export default App
