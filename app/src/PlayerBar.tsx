import { Fragment, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import {
  ChevronDown, Heart, ListEnd, ListMusic, ListPlus, Pause, Play, Repeat, Repeat1,
  SkipBack, SkipForward, SquarePlay, Trash2, Volume1, Volume2, VolumeX, X,
} from 'lucide-react'
import { musicApi, type EntryRef, type Lyric, type Track } from './api'
import { AlbumScene } from './AlbumScene'
import { TrackInfoButton } from './MusicInfo'
import './player.css'

const modes = ['单次播放', '列表循环', '单曲循环'] as const
export type Mode = typeof modes[number]
const icons = { 单次播放: SquarePlay, 列表循环: Repeat, 单曲循环: Repeat1 }
const clock = (s: number) => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0')

type Props = {
  onVisit: (entry: EntryRef) => void
  current: Track | null; playing: boolean; status: string; busy: boolean; cover: ReactNode
  position: number; duration: number; preview: number | null
  onPreview: (value: number | null) => void; onSeek: (value: number) => void
  onSkip: (direction: number) => void; onPlay: () => void
  mode: Mode; onMode: (mode: Mode) => void
  queue: Track[]; onEdit: (track: Track, remove: boolean) => void
  onLike: (track: Track) => void; onAdd: (track: Track) => void
  volume: number; onVolume: (value: number) => void; onError: (message: string) => void
}

function Like({ track, onLike }: { track: Track | null; onLike: Props['onLike'] }) {
  const label = track?.liked ? '取消收藏' : '收藏'
  return <button disabled={!track} title={label} aria-pressed={!!track?.liked}
    aria-label={label + ' ' + (track?.title ?? '')} onClick={() => track && onLike(track)}>
    <Heart size={18} fill={track?.liked ? 'currentColor' : 'none'} />
  </button>
}

function Volume({ current, status, volume, onVolume, onError }: Props) {
  const lastAudible = useRef(80)
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [current?.id])
  const change = (level: number) => {
    if (volume > 0) lastAudible.current = volume
    onVolume(level)
    window.clearTimeout(timer.current)
    if (current && status !== 'stopped') {
      timer.current = window.setTimeout(() => {
        musicApi.control(current.id, 'volume', undefined, level)
          .catch(() => onError('音量调节失败，请重试'))
      }, 90)
    }
  }
  const Icon = volume === 0 ? VolumeX : volume < 50 ? Volume1 : Volume2
  return <div className="volume-control">
    <button aria-label={volume ? '静音' : '取消静音'} title="音量" onClick={() => change(volume ? 0 : lastAudible.current)}>
      <Icon size={19} />
    </button>
    <div className="volume-popup">
      <output>{volume}%</output>
      <input type="range" aria-label="音量" aria-orientation="vertical" min={0} max={100} value={volume}
        onChange={e => change(e.currentTarget.valueAsNumber)} />
    </div>
  </div>
}

function Queue({ queue, mode, busy, onEdit, onLike, close }: Props & { close: () => void }) {
  const upcoming = queue.slice(1)
  return <section className="queue-popup" aria-label="播放队列">
    <header><h3>播放列表 <small>{queue.length}</small></h3>
      <button aria-label="关闭播放列表" onClick={close}><X size={18} /></button></header>
    {queue[0] && <div className="queue-current">
      <ListMusic size={18} /><span>{queue[0].title} · {queue[0].artist}</span>
    </div>}
    <p>{mode === '列表循环' ? '接下来播放' : mode === '单曲循环' ? '当前单曲循环 · 后续队列' : '单次播放 · 结束后停止'}</p>
    <div className="queue-scroll">
      {upcoming.length === 0 && <p>暂无后续歌曲</p>}
      {upcoming.map((track, index) => <div key={track.slot_id ?? index} className="queue-item">
        <small>{index + 1}</small>
        <div><strong>{track.title}</strong><small>{track.artist}</small></div>
        <button disabled={busy || !index} title="移到下一首" aria-label={'移到下一首 ' + track.title}
          onClick={() => onEdit(track, false)}><ListEnd size={17} /></button>
        <button disabled={busy} title="从列表删除" aria-label={'从列表删除 ' + track.title}
          onClick={() => onEdit(track, true)}><Trash2 size={16} /></button>
        <Like track={track} onLike={onLike} />
      </div>)}
    </div>
  </section>
}

function LyricsView({ track, lines, index, message, close, retry, onVisit }: {
  onVisit: Props['onVisit']
  track: Track; lines: Lyric[]; index: number; message: string; close: () => void; retry: () => void
}) {
  const container = useRef<HTMLDivElement>(null)
  const focused = useRef<HTMLParagraphElement>(null)
  const centerLine = (behavior: ScrollBehavior) => {
    const root = container.current
    const line = focused.current
    if (root && line) root.scrollTo({
      top: line.offsetTop - (root.clientHeight - line.clientHeight) / 2, behavior,
    })
  }
  useLayoutEffect(() => {
    const root = container.current
    if (!root) return
    centerLine('instant')
    const resize = new ResizeObserver(() => centerLine('instant'))
    resize.observe(root)
    return () => resize.disconnect()
  }, [lines])

  useEffect(() => {
    if (index < 0) container.current?.scrollTo(0, 0)
    else centerLine(window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth')
  }, [index])
  return <section className="lyrics-view" aria-label="歌曲歌词">
    <button className="lyrics-close" aria-label="收起歌词" onClick={close}><ChevronDown /></button>
    <header><h2>{track.title}</h2><p>
      {track.artists?.length ? track.artists.map((a, i) => <Fragment key={i}>
        <button onClick={() => onVisit({kind: 'artist', id: a.id})}>{a.name}</button>{a.join}
      </Fragment>) : track.artist}
      {'　/　'}
      {track.release_id ? <button onClick={() => onVisit({kind: 'album', id: track.release_id!})}>{track.album}</button> : track.album}
      <TrackInfoButton track={track} />
    </p></header>
    <div className="lyrics-layout">
      <AlbumScene key={track.id} track={track} />
      {message ? <div className="lyrics-message">{message}
        {!message.startsWith('正在') && <button onClick={retry}>重试</button>}
      </div> : <div ref={container} className={lines[0]?.ms == null ? 'lyrics-lines plain' : 'lyrics-lines'}>
        {lines.map((line, i) => <p key={i} ref={index === i ? focused : null} aria-current={index === i}>
          {line.text}{line.translation && <span>{line.translation}</span>}
        </p>)}
      </div>}
    </div>
  </section>
}

function Progress({ expanded, seconds, duration, status, busy, preview, onPreview, onSeek }:
  Pick<Props, 'duration' | 'status' | 'busy' | 'preview' | 'onPreview' | 'onSeek'> &
  { expanded: boolean; seconds: number }) {
  const [hover, setHover] = useState<number | null>(null)
  const played = duration ? seconds / duration : 0
  const tip = preview !== null ? played : hover ?? played
  return <div className="progress">
    {!expanded && <span>{clock(seconds)}</span>}
    <input type="range" className="seek-bar" aria-label="播放进度" aria-valuetext={clock(seconds)}
      disabled={busy || !duration || status === 'stopped'} min={0} max={duration || 1} step={0.1} value={seconds}
      style={{ backgroundSize: played * 100 + '% ' + (expanded ? '100%' : '3px') }}
      onPointerMove={expanded ? e => {
        const bounds = e.currentTarget.getBoundingClientRect()
        // The native range stops half a thumb width from each edge.
        const ratio = (e.clientX - bounds.left - 7) / (bounds.width - 14)
        setHover(Math.min(1, Math.max(0, ratio)))
      } : undefined}
      onPointerLeave={() => setHover(null)}
      onChange={e => onPreview(e.currentTarget.valueAsNumber)}
      onPointerUp={e => onSeek(e.currentTarget.valueAsNumber)}
      onPointerCancel={() => onPreview(null)}
      onKeyUp={e => { if (preview !== null) onSeek(e.currentTarget.valueAsNumber) }}
      onBlur={() => onPreview(null)} />
    {expanded ? <span className="seek-tip" style={{ left: 'clamp(62px, ' + tip * 100 + '%, 100% - 62px)' }}>
      {clock(tip * duration)} / {duration ? clock(duration) : '--:--'}
    </span> : <span>{duration ? clock(duration) : '--:--'}</span>}
  </div>
}

export function PlayerBar(props: Props) {
  const { current, status, playing, position, preview, duration, busy, mode, queue } = props
  const [expanded, setExpanded] = useState(false)
  const [showQueue, setShowQueue] = useState(false)
  const [lyrics, setLyrics] = useState<{ id: string; lines: Lyric[]; message: string }>()
  const [attempt, setAttempt] = useState(0)
  const [elapsed, setElapsed] = useState(position)
  const panel = useRef<HTMLDivElement>(null)
  const active = status !== 'stopped'
  const id = current?.playable && (active || expanded) ? current.id : null
  const cached = lyrics?.id === id
  useEffect(() => {
    if (!id || cached) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      musicApi.lyrics(id, controller.signal).then(({ lines }) => {
        if (!controller.signal.aborted) setLyrics({ id, lines, message: lines.length ? '' : '这首歌暂无歌词' })
      }).catch(e => {
        if (!controller.signal.aborted) setLyrics({ id, lines: [], message: e.message })
      })
    }, 150)
    return () => { window.clearTimeout(timer); controller.abort() }
  }, [id, cached, attempt])

  useEffect(() => {
    setElapsed(position)
    if (status !== 'playing') return
    const start = performance.now()
    const timer = window.setInterval(() => {
      setElapsed(position + Math.min(1.2, (performance.now() - start) / 1000))
    }, 100)
    return () => window.clearInterval(timer)
  }, [current?.id, position, status])

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || document.querySelector('dialog[open]')) return
      if (showQueue) setShowQueue(false)
      else setExpanded(false)
    }
    const outside = (e: PointerEvent) => {
      if (!panel.current?.contains(e.target as Node)) setShowQueue(false)
    }
    document.addEventListener('keydown', key)
    document.addEventListener('pointerdown', outside)
    return () => {
      document.removeEventListener('keydown', key)
      document.removeEventListener('pointerdown', outside)
    }
  }, [showQueue])

  const seconds = preview ?? Math.min(duration || Infinity, elapsed)
  const result = lyrics?.id === current?.id ? lyrics : undefined
  const lines = result?.lines ?? []
  let index = -1
  for (const line of lines) {
    if (line.ms === null || line.ms > seconds * 1000) break
    index++
  }
  const snippet = !expanded && active && lines[index]?.text
  const ModeIcon = icons[mode]
  const nextMode = modes[(modes.indexOf(mode) + 1) % modes.length]
  return <>
    {expanded && current && <LyricsView track={current} lines={lines} index={index}
      onVisit={entry => { setExpanded(false); props.onVisit(entry) }}
      message={result?.message ?? '正在获取歌词…'} close={() => setExpanded(false)}
      retry={() => { setLyrics(undefined); setAttempt(n => n + 1) }} />}
    <footer className={expanded ? 'player-bar detail-bar' : 'player-bar'}>
      <div className="now-playing">
        <button className="cover-toggle" disabled={!current?.playable} aria-label={expanded ? '收起歌词页' : '查看歌词'}
          aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>{props.cover}</button>
        <div><strong>{current?.title ?? '暂无歌曲'}</strong><small>{current?.artist ?? '等待加载'}</small></div>
      </div>
      <div className={'player-controls' + (snippet ? ' synced' : '')}>
        <div className="control-slot">
          {snippet && <div className="lyric-preview" key={index}>{snippet}</div>}
          <div className="control-buttons">
            <button disabled={busy || queue.length < 2} onClick={() => props.onSkip(-1)} aria-label="上一首"><SkipBack size={17} fill="currentColor" /></button>
            <button className="play-button" disabled={busy || !current?.playable} onClick={props.onPlay} aria-label={playing ? '暂停' : '播放'}>
              {playing ? <Pause size={15} fill="currentColor" /> : <Play size={16} fill="currentColor" />}
            </button>
            <button disabled={busy || queue.length < 2} onClick={() => props.onSkip(1)} aria-label="下一首"><SkipForward size={17} fill="currentColor" /></button>
          </div>
        </div>
        <Progress expanded={expanded} seconds={seconds} duration={duration} status={status} busy={busy}
          preview={preview} onPreview={props.onPreview} onSeek={props.onSeek} />
      </div>
      <div className="player-extra">
        <Like track={current} onLike={props.onLike} />
        <button title="加入歌单" aria-label="加入歌单" disabled={!current} onClick={() => current && props.onAdd(current)}><ListPlus size={20} /></button>
        <Volume {...props} />
        <div ref={panel} className="queue-control">
          <button title="播放列表" aria-label="播放列表" aria-expanded={showQueue} onClick={() => setShowQueue(!showQueue)}><ListMusic size={19} /></button>
          {showQueue && <Queue {...props} close={() => setShowQueue(false)} />}
        </div>
        <button title={mode + ' · 点击切换至' + nextMode} aria-label={'播放模式：' + mode}
          onClick={() => props.onMode(nextMode)}><ModeIcon size={19} /></button>
      </div>
    </footer>
  </>
}
