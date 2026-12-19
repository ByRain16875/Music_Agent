import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Info, X } from 'lucide-react'
import { musicApi, type MusicInfo, type Track } from './api'
import './music-info.css'

export function Genres({info}: {info: MusicInfo}) {
  return info.genres.length ? <div className="music-genres" aria-label="音乐流派" title={'流派来源 · ' + info.genre_source}>
    {info.genres.map(g => <span key={g}>{g}</span>)}
  </div> : null
}

export function ListeningStats({info, album = false}: {info: MusicInfo; album?: boolean}) {
  if (info.listeners == null && info.listens == null) return null
  return <div className="listen-stats" title={'ListenBrainz 累计统计 · ' + info.stats_day}>
    {info.listeners != null && <span><b>{info.listeners.toLocaleString('zh-CN')}</b> 位听众</span>}
    {info.listens != null && <span><b>{info.listens.toLocaleString('zh-CN')}</b> 次收听</span>}
    <span>ListenBrainz · {album && '发行组合计 · '}{info.stats_day}</span>
  </div>
}

export function Description({title, text, source}: {title: string; text?: string | null; source: string}) {
  const [expanded, setExpanded] = useState(false)
  if (!text) return null
  const long = text.length > 120 || text.split('\n').length > 3
  return <section className="music-description">
    <div><strong>{title}</strong><small>{source}</small>
      {long && <button className="text-button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? '收起' : '展开全文'}
      </button>}
    </div>
    <p className={long && !expanded ? 'clamped' : ''}>{text}</p>
  </section>
}

function TrackDialog({track, close}: {track: Track; close: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [info, setInfo] = useState<MusicInfo>()
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  useEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    musicApi.metadata(track.id, controller.signal).then(result => {
      if (!controller.signal.aborted) setInfo(result)
    }).catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => controller.abort()
  }, [track.id, attempt])
  return createPortal(<dialog className="music-dialog" ref={dialog} onCancel={close} aria-label="歌曲资料"
    onClick={e => { if (e.target === dialog.current) close() }}>
    <article>
      <button className="text-button" aria-label="关闭歌曲资料" onClick={close}><X size={19} /></button>
      <span className="eyebrow">歌曲资料</span>
      <h2>{track.title}</h2>
      <p>{track.artist} · {track.album}</p>
      {error ? <p role="alert">{error} <button className="text-button" onClick={() => {
        setError(''); retry(n => n + 1)
      }}>重试</button></p> : !info ? <p role="status">正在读取资料…</p> : <>
        <Genres info={info} />
        <ListeningStats info={info} />
        <dl>
          <div><dt>时长</dt><dd>{track.duration}</dd></div>
          {info.first_release && <div><dt>首次发行</dt><dd>{info.first_release}</dd></div>}
          {!!info.aliases.length && <div><dt>别名</dt><dd>{info.aliases.join(' / ')}</dd></div>}
          {Object.entries(info.credits).map(([role, names]) =>
            <div key={role}><dt>{role}</dt><dd>{names.join('、')}</dd></div>)}
        </dl>
        <small>录音资料来自 MusicBrainz</small>
      </>}
    </article>
  </dialog>, document.body)
}

export function TrackInfoButton({track}: {track: Track}) {
  const [open, setOpen] = useState(false)
  if (track.provider !== 'musicbrainz') return null
  return <>
    <button className="text-button track-info-button" title="歌曲资料" aria-label={'歌曲资料 ' + track.title}
      onClick={() => setOpen(true)}><Info size={16} /></button>
    {open && <TrackDialog key={track.id} track={track} close={() => setOpen(false)} />}
  </>
}
