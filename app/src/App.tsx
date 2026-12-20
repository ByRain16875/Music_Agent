import { PlayerBar, type Mode } from './PlayerBar'
import { DirectoryPage, Entries } from './Directory'
import { TrackInfoButton } from './MusicInfo'
import { Access } from './Access'
import { useEffect, useEffectEvent, useMemo, useState, type ReactNode } from 'react'
import { Album, Bot, Compass, Download, Heart, Home, Library, ListEnd, ListMusic, MessageCircle, LogOut, Play, Plus, Search, Settings, SkipForward, Sparkles } from 'lucide-react'
import { coverUrl, musicApi, type EntryRef, type Entry, type Detail, type Profile, type Settings as Preferences, type Playlist, type Track } from './api'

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

function sameTrack(a: Track | null, b: Track) {
  return a?.slot_id && b.slot_id ? a.slot_id === b.slot_id : a?.id === b.id
}

function App() {
  return <Access>{(user, logout) => <Workspace key={user.id} user={user} logout={logout} />}</Access>
}

function Workspace({user, logout}: {user: Profile; logout: () => void}) {
  const [selected, setSelected] = useState<Playlist | null>(null)
  const [adding, setAdding] = useState<Track | null>(null)
  const [name, setName] = useState('')
  const [queue, setQueue] = useState<Track[]>([])
  const [preferences, setPreferences] = useState<Preferences>()
  const fail = (e: Error) => setError(e.message)
  const save = (patch: Partial<Preferences>) => musicApi.saveSettings(patch).then(setPreferences).catch(fail)
  const [playableOnly, setPlayableOnly] = useState(true)
  const [activeNav, setActiveNav] = useState<View>('首页')
  const [tracks, setTracks] = useState<Track[]>([])
  const [recent, setRecent] = useState<Track[]>([])
  const [libraryTracks, setLibraryTracks] = useState<Track[]>([])
  const [playlists, setPlaylists] = useState<Playlist[]>([])
  const [current, setCurrent] = useState<Track | null>(null)
  const [status, setStatus] = useState('stopped')
  const [busy, setBusy] = useState(true)
  const [preview, setPreview] = useState<number | null>(null)
  const [position, setPosition] = useState(0)
  const [page, setPage] = useState(0)
  const playing = status !== 'stopped' && status !== 'paused'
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
  const [mode, setMode] = useState<Mode>('单次播放')
  const [volume, setVolume] = useState<number>()
  const [duration, setDuration] = useState<number>()
  const [editing, setEditing] = useState(false)
  const [queueNotice, setQueueNotice] = useState('')
  useEffect(() => {
    if (!queueNotice) return
    const timer = window.setTimeout(() => setQueueNotice(''), 2000)
    return () => window.clearTimeout(timer)
  }, [queueNotice])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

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
    if (activeNav !== '首页' && activeNav !== '探索') return
    let cancelled = false
    setLoading(true)
    setMatches([])
    const timer = window.setTimeout(async () => {
      try {
        const home = activeNav === '首页' && !query.trim() ? await musicApi.home() : null
        const [items, entries] = await Promise.all([
          home ? home.recommendations : musicApi.search(query, page * 50, playableOnly),
          query.trim() ? musicApi.directory(query.trim()) : [],
        ])
        if (cancelled) return
        if (home) setRecent(home.recent)
        setMatches(entries)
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

  const finished = useEffectEvent((track: Track, seconds: number) => {
    musicApi.playback(track.id, 'complete', seconds).catch(fail)
    if (mode === '单次播放') return
    const next = mode === '列表循环' && playback.length > 1 ? playback[1] : track
    void selectTrack(next, false, playback, true)
  })

  useEffect(() => {
    if (!current || status === 'stopped' || busy || editing || preview !== null) return
    let cancelled = false
    let timer: number
    const poll = async () => {
      try {
        const state = await musicApi.control(current.id, 'state')
        if (cancelled) return
        setStatus(state.status)
        setPosition(state.position)
        if (state.duration) setDuration(state.duration)
        if (state.status === 'stopped') {
          const length = duration || (current.duration_ms ?? 0) / 1000
          if (state.ended || (status === 'playing' && (!length || position >= length - 3))) {
            finished(current, length || position)
          } else {
            setError('播放提前结束，请检查音源或重新播放')
          }
        } else {
          timer = window.setTimeout(poll, 1000)
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : '无法读取播放状态')
          setStatus('stopped')
        }
      }
    }
    timer = window.setTimeout(poll, 900)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [current?.id, status, busy, editing, preview, position, duration])

  useEffect(() => {
    let cancelled = false
    musicApi.settings().then(setPreferences).catch(fail)
    musicApi.playlists().then(setPlaylists).catch(fail)
    musicApi.queue().then(items => {
      if (!cancelled && items.length) {
        setQueue(items)
        setCurrent(items[0])
      }
    }).catch(fail).finally(() => { if (!cancelled) setBusy(false) })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    let cancelled = false
    const request = activeNav === '我喜欢' ? musicApi.likes() :
      activeNav === '最近播放' ? musicApi.recent() :
      activeNav === '本地音乐' ? musicApi.local() :
      activeNav === '歌单' && selected ? musicApi.playlist(selected.id).then(p => p.tracks) : null
    if (!request) return
    setLibraryTracks([])
    request.then(items => { if (!cancelled) setLibraryTracks(items) })
      .catch(e => { if (!cancelled) fail(e) })
    return () => { cancelled = true }
  }, [activeNav, selected])

  const visibleRecent = useMemo(() => recent.slice(0, 3), [recent])
  const selectTrack = async (track: Track, stop = false, source = available, restart = false) => {
    if (busy || editing) return
    if (!track.playable) {
      setError(`《${track.title}》${sourceLabels[track.availability]}`)
      return
    }
    const action = stop ? 'stop' : restart || !sameTrack(current, track) || status === 'stopped'
      ? 'play' : playing ? 'pause' : 'resume'
    setBusy(true)
    setPreview(null)
    setError('')
    try {
      const state = await musicApi.control(track.id, action, undefined, action === 'play' ? volume : undefined)
      setCurrent(track)
      setStatus(state.status)
      setPosition(state.position)
      if (action === 'play') {
        setDuration(state.duration)
        if (volume === undefined && state.volume != null) setVolume(Math.min(100, Math.round(state.volume)))
        setRecent(items => [track, ...items.filter(t => t.id !== track.id)].slice(0, 20))
        const index = source.findIndex(t => sameTrack(t, track))
        const ordered = index < 0 ? [track] : [...source.slice(index), ...source.slice(0, index)]
        setQueue(ordered)
        await musicApi.saveQueue(ordered.map(t => t.id))
          .catch(() => setError('歌曲已开始播放，但播放列表未保存'))
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '播放失败')
    } finally {
      setBusy(false)
    }
  }
  const changeView = (view: View) => {
    setSelected(null)
    setTrail([])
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
      setCurrent(item => item?.id === updated.id ? {...item, liked: updated.liked} : item)
      const replace = (items: Track[]) => items.map(t => t.id === updated.id ? {...t, liked: updated.liked} : t)
      setDetail(d => d && {...d, tracks: replace(d.tracks)})
      setTracks(replace)
      setRecent(replace)
      setQueue(replace)
      setLibraryTracks(items => activeNav === '我喜欢' && !updated.liked
        ? items.filter(t => t.id !== updated.id) : replace(items))
    } catch { setError('收藏更新失败') }
  }
  const available = (target ? detail?.tracks ?? [] : ['歌单', '我喜欢', '最近播放', '本地音乐'].includes(activeNav) ? libraryTracks : tracks)
    .filter(t => t.playable)
  const playback = queue.length ? queue : current?.playable
    ? [current, ...available.filter(t => t.id !== current.id)] : available
  const editQueue = async (track: Track, action: 'next' | 'remove' | 'append') => {
    if (busy || editing || !track.playable || sameTrack(current, track)) return
    const head = current?.playable ? current : null
    const remaining = playback.filter(t => !sameTrack(t, track) && !sameTrack(head, t))
    if (action === 'append') remaining.push(track)
    if (action === 'next') remaining.unshift(track)
    const ordered = head ? [head, ...remaining] : remaining
    setEditing(true)
    try {
      await musicApi.saveQueue(ordered.map(t => t.id))
      setQueue(ordered)
      if (!head) setCurrent(ordered[0] ?? null)
      if (action === 'append') setQueueNotice(`《${track.title}》已排到队尾`)
      setError('')
    } catch { setError('播放列表更新失败，请重试') }
    finally { setEditing(false) }
  }
  const skip = (direction: number) => {
    const i = playback.findIndex(t => sameTrack(current, t))
    const next = playback[i < 0 ? 0 : (i + direction + playback.length) % playback.length]
    if (next && !sameTrack(current, next)) selectTrack(next, false, playback)
  }
  const changeTrack = async (id: string, track: Track, remove = false) => {
    try {
      const updated = await musicApi.changeTrack(id, track.id, remove)
      setPlaylists(items => items.map(p => p.id === id ? updated : p))
      if (selected?.id === id) setLibraryTracks(updated.tracks)
      setAdding(null)
    } catch (e) { setAdding(null); fail(e as Error) }
  }

  const createForm = <form className="create-list" onSubmit={async event => {
    event.preventDefault()
    try {
      const item = await musicApi.createPlaylist({ name: name.trim(), description: '', is_public: false })
      setPlaylists(items => [...items, item])
      setName('')
      if (adding) await changeTrack(item.id, adding)
      else setSelected(item)
    } catch (e) { setAdding(null); fail(e as Error) }
  }}>
    <input aria-label="歌单名称" placeholder="输入新歌单名称" maxLength={80} value={name}
      onChange={e => setName(e.target.value)} />
    <button className="secondary-button" disabled={!name.trim()}><Plus size={16} />新建歌单{adding && '并加入'}</button>
  </form>

  const renderHome = () => <>
    <section className="hero"><div className="hero-copy"><span className="eyebrow">音乐目录</span><h1>让音乐，<em>贴近</em>你的每一种情绪。</h1><p>首页只展示有可用音源的歌曲，完整曲库可在探索中查看。</p><button className="primary-button" disabled={busy || !available.length || loading} onClick={() => selectTrack(available[0])}><Play size={16} fill="currentColor" /> {playing && available[0]?.id === current?.id ? '暂停播放' : '开始播放'}</button></div><div className="hero-art"><div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" /><div className="art-disc"><span>WAV<br /><b>DAILY</b></span></div><div className="art-caption">CATALOG <span>MPV</span></div></div></section>
    <section className="section"><div className="section-heading"><div><span className="eyebrow">曲库</span><h2>{query ? `搜索结果：${query}` : '最新可播放'}</h2></div><button className="text-button" onClick={() => changeView('探索')}>探索曲库 <SkipForward size={14} /></button></div>{loading ? <div className="empty-state">正在加载曲库…</div> : !tracks.length ? <div className="empty-state">暂无已确认的可播放歌曲，可在探索中取消“仅显示可播放歌曲”查看匹配状态。</div> : <TrackList tracks={tracks} current={current} playing={playing} onSelect={selectTrack} onLike={toggleLike} onAdd={setAdding}
        queueBusy={busy || editing} onAppend={track => editQueue(track, 'append')} />}</section>
    <section className="section split-section"><div className="section-heading"><div><span className="eyebrow">继续沉浸</span><h2>最近播放</h2></div><button className="text-button" onClick={() => changeView('最近播放')}>历史记录 <SkipForward size={14} /></button></div><div className="recent-grid">{visibleRecent.map((track) => <button className="recent-card" key={track.id} onClick={() => selectTrack(track, false, recent.filter(t => t.playable))}><span className="recent-art" style={{ background: `linear-gradient(135deg, ${track.color}, #20252e)` }}><Play size={22} fill="currentColor" /></span><strong>{track.title}</strong><small>{track.artist}</small></button>)}</div></section>
    <section className="assistant-strip"><div className="assistant-icon"><Bot size={22} /></div><div><span className="eyebrow">声线 AI</span><h3>不知道现在该听什么？</h3><p>告诉我你此刻的心情，我来帮你找到合适的歌。</p></div><button className="secondary-button"><MessageCircle size={16} /> 开始对话</button></section>
  </>

  const renderView = () => {
    if (target) {
      if (!detail || detail.item.id !== target.id) return <>
        <button className="secondary-button" onClick={back}>返回</button>
        {!error && <div className="empty-state">正在加载曲库…</div>}
      </>
      return <DirectoryPage detail={detail} visit={visit} back={back} disabled={busy || editing}
        play={() => available.length && selectTrack(available[0], false, available, true)}>
        <TrackList tracks={detail.tracks} current={current} playing={playing} onSelect={selectTrack}
          onLike={toggleLike} onAdd={setAdding} queueBusy={busy || editing}
          onAppend={track => editQueue(track, 'append')} />
      </DirectoryPage>
    }
    if (activeNav === '首页') return renderHome()
    if (activeNav === '探索') return <PageShell eyebrow="发现新声音" title="探索" description="按关键词搜索歌曲、歌手、专辑，找到下一首喜欢的歌。">
      {matches.length > 0 && <>
        <h2 className="directory-heading">歌手与专辑</h2>
        <Entries items={matches} visit={visit} />
        <h2 className="directory-heading">相关歌曲</h2>
      </>}
      <label className="availability-filter"><input type="checkbox" checked={playableOnly}
        onChange={event => { setPlayableOnly(event.target.checked); setPage(0) }} />仅显示可播放歌曲</label>
      {loading ? <div className="empty-state">正在加载曲库…</div> : !tracks.length && playableOnly ?
        <div className="empty-state">没有可播放的结果，可取消勾选查看全部录音。</div> : <TrackList tracks={tracks} current={current} playing={playing} onSelect={selectTrack} onLike={toggleLike} onAdd={setAdding}
        queueBusy={busy || editing} onAppend={track => editQueue(track, 'append')} />}
      <div className="pager">
        <button disabled={!page || loading} onClick={() => setPage(page - 1)}>上一页</button>
        第 {page + 1} 页
        <button disabled={tracks.length < 50 || loading} onClick={() => setPage(page + 1)}>下一页</button>
      </div></PageShell>
    if (activeNav === '音乐库') return <PageShell eyebrow="你的收藏" title="音乐库" description="收藏、最近播放和下载内容都在这里。"><div className="library-actions"><button className="secondary-button" onClick={() => changeView('我喜欢')}><Heart size={16} /> 我喜欢</button><button className="secondary-button" onClick={() => changeView('最近播放')}><MessageCircle size={16} /> 最近播放</button><button className="secondary-button" onClick={() => changeView('本地音乐')}><Download size={16} /> 本地音乐</button></div></PageShell>
    if (activeNav === '歌单') return selected ?
      <PageShell eyebrow="我的歌单" title={selected.name} description="在歌曲旁点击加号即可加入歌单。">
        <button className="secondary-button" onClick={() => setSelected(null)}>返回全部歌单</button>
        <TrackList tracks={libraryTracks} current={current} playing={playing} onSelect={selectTrack}
          onLike={toggleLike} onAdd={setAdding} onRemove={track => changeTrack(selected.id, track, true)} />
      </PageShell> :
      <PageShell eyebrow="整理你的音乐" title="歌单" description="创建主题歌单，按你的方式组织音乐。">
        {createForm}
        <div className="playlist-grid">{playlists.map(item =>
          <button className="playlist-card" key={item.id} onClick={() => setSelected(item)}>
            <span className="playlist-art"><ListMusic size={22} /></span>
            <strong>{item.name}</strong><small>{item.track_ids.length} 首歌曲</small>
          </button>)}</div>
      </PageShell>
    if (activeNav === '设置') return <PageShell eyebrow="偏好设置" title="设置" description="偏好保存在当前账号中。">
      {preferences && <div className="settings-list">
        <label>音质<select value={preferences.quality} onChange={e => save({quality: e.target.value as Preferences['quality']})}>
          <option value="standard">标准</option><option value="high">高品质</option><option value="lossless">无损</option></select></label>
        <label>自动播放<input type="checkbox" checked={preferences.autoplay} onChange={e => save({autoplay: e.target.checked})} /></label>
        <label>主题<select value={preferences.theme} onChange={e => save({theme: e.target.value as Preferences['theme']})}>
          <option value="dark">深色</option><option value="light">浅色</option><option value="system">跟随系统</option></select></label>
      </div>}</PageShell>
    const titles: Record<string, [string, string]> = { '我喜欢': ['我喜欢的音乐', '收藏过的歌曲会显示在这里。'], '最近播放': ['最近播放', '继续收听你最近播放过的音乐。'], '本地音乐': ['本地音乐', '扫描后的本地文件会显示在这里。'] }
    const [title, description] = titles[activeNav]
    return <PageShell eyebrow="你的音乐" title={title} description={description}>{libraryTracks.length ? <TrackList tracks={libraryTracks} current={current} playing={playing} onSelect={selectTrack} onLike={toggleLike} onAdd={setAdding} /> : <div className="empty-state">这里还没有歌曲</div>}</PageShell>
  }

  return <div className="app-shell">
    {queueNotice && <div className="queue-notice" role="status">{queueNotice}</div>}
    <aside className="sidebar"><div className="brand"><img className="brand-mark" src="/ShengXian.png" alt="" /><span>声线</span></div><div className="sidebar-label">工作台</div><nav>{navItems.map(({ label, icon: Icon }) => <button key={label} className={`nav-item ${activeNav === label ? 'active' : ''}`} onClick={() => changeView(label as View)}><Icon size={18} /><span>{label}</span></button>)}</nav><div className="sidebar-label library-label">你的音乐</div><nav><button className={`nav-item ${activeNav === '我喜欢' ? 'active' : ''}`} onClick={() => changeView('我喜欢')}><Heart size={18} /><span>我喜欢的音乐</span></button><button className={`nav-item ${activeNav === '最近播放' ? 'active' : ''}`} onClick={() => changeView('最近播放')}><MessageCircle size={18} /><span>最近播放</span></button><button className={`nav-item ${activeNav === '本地音乐' ? 'active' : ''}`} onClick={() => changeView('本地音乐')}><Download size={18} /><span>本地音乐</span></button></nav><div className="sidebar-spacer" /><button className={`nav-item ${activeNav === '设置' ? 'active' : ''}`} onClick={() => changeView('设置')}><Settings size={18} /><span>设置</span></button><div className="profile"><div className="avatar">{user.display_name.slice(0,1)}</div><div><strong>{user.display_name}</strong><small>个人空间</small></div><button className="text-button" disabled={busy || editing} title="退出登录" aria-label="退出登录" onClick={async () => { if (current && status !== 'stopped') await selectTrack(current, true); logout() }}><LogOut size={18} /></button></div></aside>
    <main className="main-content"><header className="topbar"><div className="search-box"><Search size={18} /><input value={query} onChange={(event) => { setTrail([]); setQuery(event.target.value); setPage(0); setActiveNav('探索') }} placeholder="搜索歌曲、歌手、专辑" aria-label="搜索" /></div><button className="ai-button"><Sparkles size={16} /> AI 音乐助手</button></header>{error && <div className="status-banner" role="status">{error}</div>}<div className="content-scroll">{renderView()}</div></main>
    {adding && <dialog className="list-dialog" ref={node => { if (node && !node.open) node.showModal() }}
      onCancel={() => setAdding(null)}>
      <h3>将《{adding.title}》加入歌单</h3>
      {playlists.map(p => <button className="secondary-button" key={p.id}
        disabled={p.track_ids.includes(adding.id)} onClick={() => changeTrack(p.id, adding)}>
        {p.name}{p.track_ids.includes(adding.id) && ' · 已加入'}</button>)}
      {createForm}
      <button className="text-button" onClick={() => setAdding(null)}>取消</button>
    </dialog>}
    <PlayerBar onVisit={visit} current={current} playing={playing} status={status} busy={busy || editing}
      cover={<Cover key={current?.id} track={current} mini />}
      position={position} duration={duration || (current?.duration_ms ?? 0) / 1000}
      preview={preview} onPreview={setPreview} onSeek={seek} onSkip={skip}
      onPlay={() => current && selectTrack(current, false, playback)}
      mode={mode} onMode={setMode} queue={playback} onEdit={(track, remove) => editQueue(track, remove ? 'remove' : 'next')}
      onLike={toggleLike} onAdd={setAdding} volume={volume ?? 100}
      onVolume={setVolume} onError={setError} />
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

function TrackList({ tracks, current, playing, onSelect, onLike, onAdd, onRemove, onAppend, queueBusy }: {
  onAppend?: (track: Track) => void; queueBusy?: boolean
  onAdd: (track: Track) => void; onRemove?: (track: Track) => void
  tracks: Track[]; current: Track | null; playing: boolean
  onSelect: (track: Track) => void; onLike: (track: Track) => void
}) {
  if (!tracks.length) return <div className="empty-state">没有找到匹配的歌曲</div>
  const multi = tracks.some(t => (t.disc ?? 1) > 1)
  return <div className="track-list">{tracks.map((track, index) =>
    <div className={`track-row ${sameTrack(current, track) ? 'selected' : ''}`} key={track.slot_id ?? track.id}>
      <button className="track-select" onClick={() => onSelect(track)}>
        <span className="track-index">{sameTrack(current, track) && playing
          ? <span className="playing-bars"><i /><i /><i /></span> : (multi && track.disc ? track.disc + '·' : '') + String(track.position ?? index + 1).padStart(2, '0')}</span>
        <Cover track={track} />
        <span className="track-meta"><strong>{track.title}</strong>
          <small>{track.artist} · {track.provider === "netease" ? "网易云" : "MusicBrainz"} · {sourceLabels[track.availability]}</small>
        </span>
        <span className="track-album">{track.album}</span>
      </button>
      <div className="track-actions">
        <TrackInfoButton track={track} />
        {onAppend && <button className="text-button" title={!track.playable ? sourceLabels[track.availability]
          : sameTrack(current, track) ? '当前歌曲' : '加入播放队列末尾'}
          aria-label={`加入播放队列末尾 ${track.title}`} disabled={queueBusy || !track.playable || sameTrack(current, track)}
          onClick={() => onAppend(track)}><ListEnd size={17} /></button>}
        <button className="text-button" title="加入歌单" aria-label={`加入歌单 ${track.title}`} onClick={() => onAdd(track)}><Plus size={16} /></button>
        {onRemove && <button className="text-button" onClick={() => onRemove(track)}>移除</button>}
      </div>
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
