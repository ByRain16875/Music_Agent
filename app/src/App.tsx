import { useMemo, useState } from 'react'
import {
  Album,
  Bot,
  Compass,
  Heart,
  Home,
  Library,
  ListMusic,
  MessageCircle,
  MoreHorizontal,
  Play,
  Search,
  Settings,
  SkipBack,
  SkipForward,
  Sparkles,
  Volume2,
} from 'lucide-react'

type Track = { title: string; artist: string; album: string; duration: string; color: string }

const tracks: Track[] = [
  { title: 'Midnight City', artist: 'M83', album: 'Hurry Up, We’re Dreaming', duration: '4:03', color: '#ff8a65' },
  { title: 'Everything In Its Right Place', artist: 'Radiohead', album: 'Kid A', duration: '4:11', color: '#6c8cff' },
  { title: 'Sunset Lover', artist: 'Petit Biscuit', album: 'Presence', duration: '3:58', color: '#f2bd5c' },
  { title: 'Intro', artist: 'The xx', album: 'xx', duration: '2:07', color: '#7bc7b1' },
]

const navItems = [
  { label: '首页', icon: Home },
  { label: '探索', icon: Compass },
  { label: '音乐库', icon: Library },
  { label: '歌单', icon: ListMusic },
]

function App() {
  const [activeNav, setActiveNav] = useState('首页')
  const [current, setCurrent] = useState(tracks[0])
  const [playing, setPlaying] = useState(false)
  const [liked, setLiked] = useState(false)
  const [query, setQuery] = useState('')

  const filteredTracks = useMemo(
    () => tracks.filter((track) => `${track.title} ${track.artist} ${track.album}`.toLowerCase().includes(query.toLowerCase())),
    [query],
  )

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><span className="brand-mark">声</span><span>声线</span></div>
        <div className="sidebar-label">工作台</div>
        <nav>
          {navItems.map(({ label, icon: Icon }) => <button key={label} className={`nav-item ${activeNav === label ? 'active' : ''}`} onClick={() => setActiveNav(label)}><Icon size={18} /><span>{label}</span></button>)}
        </nav>
        <div className="sidebar-label library-label">你的音乐</div>
        <nav>
          <button className="nav-item"><Heart size={18} /><span>我喜欢的音乐</span></button>
          <button className="nav-item"><MessageCircle size={18} /><span>最近播放</span></button>
          <button className="nav-item"><DownloadIcon /><span>本地音乐</span></button>
        </nav>
        <div className="sidebar-spacer" />
        <button className="nav-item"><Settings size={18} /><span>设置</span></button>
        <div className="profile"><div className="avatar">林</div><div><strong>林默</strong><small>个人空间</small></div><MoreHorizontal size={18} /></div>
      </aside>

      <main className="main-content">
        <header className="topbar"><div className="search-box"><Search size={18} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索歌曲、歌手、专辑或歌词" /></div><button className="ai-button"><Sparkles size={16} /> AI 音乐助手</button></header>
        <div className="content-scroll">
          <section className="hero"><div className="hero-copy"><span className="eyebrow">今日为你推荐</span><h1>让音乐，<em>贴近</em>你的每一种情绪。</h1><p>根据你的收听习惯，声线每天为你挑选值得重复的声音。</p><button className="primary-button" onClick={() => { setCurrent(tracks[0]); setPlaying(true) }}><Play size={16} fill="currentColor" /> 开始播放</button></div><div className="hero-art"><div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" /><div className="art-disc"><span>WAV<br /><b>DAILY</b></span></div><div className="art-caption">VOL. 018 <span>2024.08.18</span></div></div></section>

          <section className="section"><div className="section-heading"><div><span className="eyebrow">为你精选</span><h2>每日推荐</h2></div><button className="text-button">查看全部 <SkipForward size={14} /></button></div><div className="track-list">{filteredTracks.map((track, index) => <button className={`track-row ${current.title === track.title ? 'selected' : ''}`} key={track.title} onClick={() => { setCurrent(track); setPlaying(true) }}><span className="track-index">{current.title === track.title && playing ? <span className="playing-bars"><i /><i /><i /></span> : String(index + 1).padStart(2, '0')}</span><span className="track-cover" style={{ background: track.color }}><Album size={20} /></span><span className="track-meta"><strong>{track.title}</strong><small>{track.artist}</small></span><span className="track-album">{track.album}</span><Heart size={17} className="row-heart" /><span className="track-duration">{track.duration}</span></button>)}</div></section>

          <section className="section split-section"><div className="section-heading"><div><span className="eyebrow">继续沉浸</span><h2>最近播放</h2></div><button className="text-button">历史记录 <SkipForward size={14} /></button></div><div className="recent-grid">{tracks.slice(0, 3).map((track) => <button className="recent-card" key={track.title} onClick={() => { setCurrent(track); setPlaying(true) }}><span className="recent-art" style={{ background: `linear-gradient(135deg, ${track.color}, #20252e)` }}><Play size={22} fill="currentColor" /></span><strong>{track.title}</strong><small>{track.artist}</small></button>)}</div></section>

          <section className="assistant-strip"><div className="assistant-icon"><Bot size={22} /></div><div><span className="eyebrow">声线 AI</span><h3>不知道现在该听什么？</h3><p>告诉我你此刻的心情，我来帮你找到合适的歌。</p></div><button className="secondary-button"><MessageCircle size={16} /> 开始对话</button></section>
        </div>
      </main>

      <footer className="player-bar"><div className="now-playing"><span className="mini-cover" style={{ background: current.color }}><Album size={18} /></span><div><strong>{current.title}</strong><small>{current.artist}</small></div><button className={liked ? 'liked' : ''} onClick={() => setLiked(!liked)}><Heart size={17} fill={liked ? 'currentColor' : 'none'} /></button></div><div className="player-controls"><div className="control-buttons"><button><SkipBack size={18} fill="currentColor" /></button><button className="play-button" onClick={() => setPlaying(!playing)}>{playing ? <span className="pause-icon"><i /><i /></span> : <Play size={18} fill="currentColor" />}</button><button><SkipForward size={18} fill="currentColor" /></button></div><div className="progress"><span>1:24</span><div className="progress-track"><div className="progress-value" /></div><span>{current.duration}</span></div></div><div className="player-extra"><Volume2 size={18} /><div className="volume-track"><div /></div><button><ListMusic size={18} /></button></div></footer>
    </div>
  )
}

function DownloadIcon() { return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3v12" /><path d="m7 10 5 5 5-5" /><path d="M5 21h14" /></svg> }

export default App
