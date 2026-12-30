import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowRight, Check, ChevronRight, Disc3, GitFork, Play, RotateCcw, Search, Shuffle, Square, Trophy, Undo2 } from 'lucide-react'
import { call, type PlatformSong } from './api'
import { draw, tournament, type Match, type Tournament } from './cup'
import { cupEntries } from './cupSongs'
import { useCupPreview, type CupPlayer } from './useCupPreview'
import './songCup.css'

type Artist = {id: string; name: string; image: string | null; aliases: string[]; count: number | null}
type ArtistPage = {items: Artist[]; next: number | null}
type Cup = {artist: string; songs: PlatformSong[]; revival: boolean; votes: number[]}

function restore(key: string): Cup | null {
  try {
    const cup: Cup = JSON.parse(localStorage.getItem(key) || 'null')
    if (!cup || typeof cup.artist !== 'string' || typeof cup.revival !== 'boolean' ||
        !Array.isArray(cup.songs) || !Array.isArray(cup.votes)) return null
    tournament(cup.songs.length, cup.revival, cup.votes)
    if (new Set(cup.songs.map(s => s.external_id)).size !== cup.songs.length ||
        !cup.songs.every(s => typeof s.external_id === 'string' && /^[1-9]\d{0,19}$/.test(s.external_id) &&
          [s.title, s.artist, s.album].every(t => typeof t === 'string') &&
          (s.cover_url === null || typeof s.cover_url === 'string') &&
          (s.duration_ms === null || Number.isSafeInteger(s.duration_ms)))) return null
    return cup
  } catch { return null }
}

function Art({src}: {src: string | null}) {
  const [failed, setFailed] = useState<string>()
  return <span className="cup-art">{src && /^https:\/\/[\w-]+\.music\.126\.net\//.test(src) && failed !== src
    ? <img src={src} referrerPolicy="no-referrer" alt="" onError={() => setFailed(src)} />
    : <Disc3 aria-hidden="true" />}</span>
}

function Setup({account, start}: {account: string; start: (cup: Cup) => void}) {
  const [query, setQuery] = useState('')
  const [page, setPage] = useState<ArtistPage>()
  const [offsets, setOffsets] = useState([0])
  const [pool, setPool] = useState<{artist: Artist; songs: PlatformSong[]}>()
  const [limit, setLimit] = useState(16)
  const [revival, setRevival] = useState(false)
  const [loading, setLoading] = useState('')
  const [error, setError] = useState('')
  const request = useRef(0)
  useEffect(() => () => { ++request.current }, [])

  async function lookup(name: string, artist?: Artist, history = [0]) {
    if (!name.trim()) return
    const id = ++request.current
    setError('')
    setLoading(artist ? '正在获取热门单曲…' : '正在搜索歌手…')
    try {
      if (artist) {
        const songs = await call<PlatformSong[]>('netease', 'cupSongs', {account, id: artist.id})
        if (request.current !== id) return
        if (songs.length < 2) return setError(artist.name + ' 的热门单曲合并版本后不足两首，请换一位歌手。')
        setPool({artist, songs})
        window.scrollTo(0, 0)
      } else {
        setQuery(name)
        if (name !== query) setPage(undefined)
        const results = await call<ArtistPage>('netease', 'cupArtists', {account, query: name.trim(), offset: history.at(-1)})
        if (request.current !== id) return
        setPage(results)
        setOffsets(history)
        window.scrollTo(0, 0)
      }
    } catch (e) {
      if (request.current === id) setError((e as Error).message || '获取失败，请重试')
    } finally {
      if (request.current === id) setLoading('')
    }
  }

  if (!pool) return <>
    <div className="cup-hero">
      <div className="cup-record" aria-hidden="true"><Trophy size={50} strokeWidth={1.6} /></div>
      <span className="eyebrow">SONG WORLD CUP</span>
      <h1>歌曲世界杯</h1>
      <p>选一位歌手，让热门单曲两两对决。哪首能在你的榜单夺冠？</p>
      <form onSubmit={e => { e.preventDefault(); void lookup(query) }}>
        <Search size={18} />
        <input aria-label="搜索歌手" placeholder="输入歌手或乐队名称" maxLength={120} value={query}
          onChange={e => { ++request.current; setQuery(e.target.value); setLoading(''); setError(''); setPage(undefined) }} />
        <button className="primary-button" disabled={!query.trim() || !!loading}>搜索歌手</button>
      </form>
      <div className="cup-samples">试试 {['陈奕迅', 'Beyond', '孙燕姿', 'Adele'].map(name =>
        <button key={name} onClick={() => lookup(name)}>{name}</button>)}</div>
    </div>
    {(loading || error || page?.items.length === 0) && <p className="cup-status" role="status">
      {loading || error || '没有找到相关歌手，试试别名或其他关键词。'}</p>}
    {page && <>
      {!!page.items.length && <h2>选择歌手</h2>}
      <div className="cup-grid">{page.items.map(a =>
        <button key={a.id} disabled={!!loading} className="cup-artist" onClick={() => lookup(query, a)}>
          <Art src={a.image} /><span className="cup-label"><strong>{a.name}</strong>
            <small>{a.count !== null && a.count + ' 首 · '}ID {a.id}{a.aliases.length ? ' · ' + a.aliases.join(' / ') : ''}</small>
          </span><ChevronRight size={16} /></button>)}</div>
      {(offsets.length > 1 || page.next !== null) && <div className="pager">
        <button disabled={!!loading || offsets.length === 1} onClick={() => lookup(query, undefined, offsets.slice(0, -1))}>上一页</button>
        第 {offsets.length} 页
        <button disabled={!!loading || page.next === null} onClick={() => lookup(query, undefined, [...offsets, page.next!])}>下一页</button>
      </div>}
    </>}
    {!page && !loading && !error && <div className="cup-steps">
      <div><Shuffle /><h3>抽签分组</h3><p>从网易云热门单曲中选取最多 32 首，随机配对。</p></div>
      <div><GitFork /><h3>挑选胜者</h3><p>每场选一首更喜欢的歌。开启复活赛，四强还有翻盘机会。</p></div>
      <div><Trophy /><h3>揭晓排名</h3><p>在对战图中回看晋级路线，查看你的完整排名。</p></div>
    </div>}
  </>

  const {artist} = pool
  const songs = pool.songs.slice(0, limit)
  const game = tournament(songs.length, revival, [])
  return <>
    <div className="cup-heading">
      <Art src={artist.image} /><div className="cup-label"><span className="eyebrow">参赛歌手</span><h2>{artist.name}</h2></div>
      <button className="secondary-button" onClick={() => setPool(undefined)}>换歌手</button>
    </div>
    <div className="cup-settings">
      <div className="cup-switch">参赛上限 {[4, 8, 16, 32].map(n =>
        <button key={n} aria-pressed={limit === n} onClick={() => setLimit(n)}>{n} 首</button>)}</div>
      <div className="cup-switch">选择赛制
        <button aria-pressed={!game.revive} onClick={() => setRevival(false)}>经典淘汰赛</button>
        <button aria-pressed={game.revive} disabled={songs.length < 4} onClick={() => setRevival(true)}>四强复活赛</button>
      </div>
      <p>{songs.length < 4 ? '少于 4 首，直接进行单败淘汰。' : game.revive
        ? '半决赛落败的两首先打复活赛。胜者挑战胜者组决赛的负方，赢下挑战赛就能进入总决赛。'
        : '每场胜者晋级。半决赛落败的两首争夺季军，另外两首争夺冠军。'}</p>
      <div className="cup-actions">
        <button className="primary-button" onClick={() => start({artist: artist.name, songs: draw(songs), revival: game.revive, votes: []})}>
          <Shuffle size={16} />随机抽签并开赛</button>
        <span>{songs.length} 首 · 共 {game.total} 场{songs.length < limit && ' · 已选全部可用热单'}
          {songs.length & (songs.length - 1) ? ' · 首轮含轮空' : ''}</span>
      </div>
    </div>
    <h2>参赛歌曲</h2><p>按网易云热门单曲顺序选取，同一首歌保留热度最高的版本。</p>
    <div className="cup-grid">{songs.map((s, i) => <div key={s.external_id} className="cup-entry">
      <span>{i + 1}</span><Art src={s.cover_url} /><span className="cup-label"><strong>{s.title}</strong><small>{s.album}</small></span>
    </div>)}</div>
  </>
}

function Bracket({game, songs}: {game: Tournament; songs: PlatformSong[]}) {
  const tree = useRef<HTMLDivElement>(null)
  const [highlight, setHighlight] = useState<number>()
  useLayoutEffect(() => {
    const viewport = tree.current!
    const details = viewport.closest('details')
    function center() {
      if (details && !details.open) return
      const match = viewport.querySelector('.is-current') ?? viewport.querySelector('.cup-round:last-child .cup-pair')
      if (!match) return
      const box = match.getBoundingClientRect()
      const area = viewport.getBoundingClientRect()
      viewport.scrollTop += box.top - area.top + (box.height - area.height) / 2
      viewport.scrollLeft += box.left - area.left + (box.width - area.width) / 2
    }
    center()
    details?.addEventListener('toggle', center)
    return () => details?.removeEventListener('toggle', center)
  }, [game.current?.number])

  function card(m: Match, tag?: string) {
    return <div className={'cup-pair' + (game.current === m ? ' is-current' : '')}>
      {tag && <b>{tag}</b>}
      {[m.left, m.right].map((slot, i) => {
        const song = typeof slot === 'number' ? songs[slot] : undefined
        const won = song && m.winner === slot
        return <div key={i} className={won ? 'won' : ''} title={song && song.title + ' · ' + song.album + ' · ID ' + song.external_id}
          data-path={song && highlight === slot || undefined}
          onMouseEnter={() => setHighlight(slot ?? undefined)} onMouseLeave={() => setHighlight(undefined)}>
          <span>{song?.title ?? (slot === null ? '轮空' : m.from?.[i] ?? '待定')}</span>
          {won && <Check size={13} aria-label="胜者" />}
        </div>
      })}
    </div>
  }
  const height = game.rounds[0].matches.length * 84
  return <div className="cup-bracket">
    <div className="cup-tree" ref={tree}>{game.rounds.map(r =>
      <div key={r.name} className="cup-round">
        <h3>{r.name}</h3>
        <div style={{height}}>{r.matches.map((m, i) =>
          <div className="cup-branch" key={i}>{card(m, game.extra.length && r.matches.length === 2 ? (i ? 'B' : 'A') : undefined)}</div>)}</div>
      </div>)}</div>
    {!!game.extra.length && <div className="cup-extra">{game.extra.map((m, i) =>
      <div key={m.name}>{i > 0 && <ArrowRight size={16} />}<h3>{m.name}</h3>
        <small>{m.from?.join(' × ')}</small>{card(m)}</div>)}</div>}
  </div>
}

function Matchup({song, pick, preview}: {song: PlatformSong; pick: () => void; preview: ReturnType<typeof useCupPreview>}) {
  const seconds = Math.floor((song.duration_ms ?? 0) / 1000)
  const active = preview.active === song.external_id
  const label = active ? preview.loading ? '取消加载' : '停止试听' : '试听 ' + preview.seconds + ' 秒'
  return <div className="cup-choice">
    <Art src={song.cover_url} />
    <strong title={song.title}>{song.title}</strong>
    <span title={song.artist + ' · ' + song.album}>{song.artist} · {song.album}</span>
    <small>{seconds > 0 && Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0') + ' · '}ID {song.external_id}</small>
    <div className="cup-buttons">
      <button className="cup-listen" aria-label={label + ' · ' + song.title} aria-pressed={active}
        disabled={preview.busy} onClick={() => preview.toggle(song)}>
        {active ? <Square size={13} fill="currentColor" /> : <Play size={14} fill="currentColor" />}{label}
      </button>
      <button className="cup-pick" aria-label={'选这首 · ' + song.title} onClick={pick}>选这首 <ArrowRight size={15}/></button>
    </div>
  </div>
}

export function SongCup({owner, account, player}: {owner: string; account: string; player: CupPlayer}) {
  const key = 'song-cup:v1:' + owner
  const [cup, setCup] = useState(() => restore(key))
  const [unsaved, setUnsaved] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const preview = useCupPreview(account, player)
  const lastPick = useRef(0)
  function save(next: Cup | null) {
    preview.stop()
    setLeaving(false)
    setCup(next)
    try {
      if (next) localStorage.setItem(key, JSON.stringify(next))
      else localStorage.removeItem(key)
      setUnsaved(false)
    } catch { setUnsaved(true) }
    window.scrollTo(0, 0)
  }

  function render() {
    if (!cup) return <Setup account={account} start={save} />
    const {artist, songs, revival, votes} = cup
    const entries = cupEntries(songs)
    const legacy = entries.length !== songs.length
    const game = tournament(songs.length, revival, votes)
    const m = game.current
    const champion = !m && songs[game.standings[0].song]
    const pick = (song: number) => {
      const now = performance.now()
      if (lastPick.current && now - lastPick.current < 300) return
      lastPick.current = now
      save({...cup, votes: [...votes, song]})
    }
    return <>
      <div className="cup-heading">
        <div className="cup-label" aria-live="polite">
          <span className="eyebrow">{artist} · {songs.length} 首 · {revival ? '四强复活赛' : '经典淘汰赛'}</span>
          <h2>{m ? m.name + '　' + (votes.length + 1) + ' / ' + game.total : '最终战报'}</h2>
        </div>
        <button className="text-button" disabled={!votes.length} onClick={() => {
          lastPick.current = 0
          save({...cup, votes: votes.slice(0, -1)})
        }}><Undo2 size={15} />撤销上一场</button>
        {!m && !legacy && <button className="secondary-button" onClick={() => save({...cup, songs: draw(songs), votes: []})}>
          <RotateCcw size={14} />再来一届</button>}
        <button className="secondary-button" onClick={() => { preview.stop(); setLeaving(true) }}>换歌手</button>
      </div>
      {legacy && <div className="cup-status cup-actions">
        旧赛程含重复版本，已保留原投票。{entries.length < 2 ? '去重后不足两首，请换歌手。' :
          <button className="secondary-button" onClick={() => save({...cup, songs: draw(entries), revival: revival && entries.length >= 4, votes: []})}>
            清空本届投票并按 {entries.length} 首重赛
          </button>}
      </div>}
      {leaving && <dialog className="cup-confirm" ref={node => { if (node && !node.open) node.showModal() }} onCancel={() => setLeaving(false)}>
        <h3>清除本届记录并重新选歌手？</h3>
        <div className="cup-actions"><button className="secondary-button" onClick={() => setLeaving(false)}>取消</button>
          <button className="primary-button" onClick={() => save(null)}>确认换歌手</button></div>
      </dialog>}
      {m && <>
        <progress value={votes.length} max={game.total} aria-label="已完成场次" />
        <div className="cup-duel">
          <Matchup song={songs[m.left!]} pick={() => pick(m.left!)} preview={preview} />
          <i>VS</i>
          <Matchup song={songs[m.right!]} pick={() => pick(m.right!)} preview={preview} />
        </div>
        {preview.error && <p className="cup-status" role="alert">试听失败 · {preview.error}</p>}
        <details><summary>查看世界杯对战图</summary><Bracket game={game} songs={songs} /></details>
      </>}
      {champion && <>
        <div className="cup-winner">
          <Art src={champion.cover_url} /><div><b><Trophy size={17} /> 本届冠军</b>
            <h2>{champion.title}</h2><p>{champion.artist} · {champion.album}</p></div>
        </div>
        <h2>世界杯对战图</h2><p>悬停歌名可追踪比赛路线。✓ 表示胜者，轮空自动晋级，不计胜场。</p>
        <Bracket game={game} songs={songs} />
        <h2>完整排名</h2>
        <p>前四名由比赛结果决定。其余歌曲按淘汰轮次排位，同轮中输给更高名次对手的歌曲排在前面。</p>
        <ol className="cup-ranking">{game.standings.map(({song, wins, out}, i) => {
          const s = songs[song]
          return <li key={song}><b>{i + 1}</b><Art src={s.cover_url}/><span className="cup-label">
            <strong>{s.title}</strong><small>{s.artist} · {s.album}</small></span><span>{wins} 胜</span><span>{out}</span></li>
        })}</ol>
      </>}
    </>
  }
  return <section className="cup">{unsaved && <p role="alert">本机记录保存失败，离开页面后可能无法恢复进度。</p>}{render()}</section>
}
