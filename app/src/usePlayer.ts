import { useCallback, useEffect, useRef, useState } from 'react'
import { media, musicApi, type MediaInfo, type Settings, type Track } from './api'
import { audioSource } from './audioSources'
import { PlaybackTransport } from './playbackTransport'
import { modes, sameTrack, type Mode } from './transport'

type Bookmark = { id?: string; position?: number; volume?: number; mode?: Mode }
function readMark(key: string): Bookmark {
  try { return JSON.parse(localStorage.getItem(key) || '{}') || {} } catch { return {} }
}

export function usePlayer(owner: string, account: string | undefined, settings: Settings | undefined, setError: (s: string) => void) {
  const fade = settings?.crossfade_seconds ?? 0
  const key = 'playback:' + owner
  const [mark] = useState(() => readMark(key))
  const [info, setInfo] = useState<MediaInfo>()
  const [current, setCurrent] = useState<Track | null>(null)
  const [queue, setQueue] = useState<Track[]>([])
  const [status, setStatus] = useState('stopped')
  const [busy, setBusy] = useState(true)
  const [position, setPosition] = useState(0)
  const [preview, setPreview] = useState<number | null>(null)
  const [duration, setDuration] = useState(0)
  const [mode, setMode] = useState<Mode>(mark.mode && modes.includes(mark.mode) ? mark.mode : modes[0])
  const [volume, setVolume] = useState(typeof mark.volume === 'number' ? Math.min(100, Math.max(0, mark.volume)) : 80)
  const [quality, setQuality] = useState('')
  const [dialog, setDialog] = useState<Track | null>(null)
  const [revision, setRevision] = useState(0)
  const [ready, setReady] = useState(false)
  const intent = useRef<'play' | 'seek' | 'paused'>('play')
  const fallback = useRef<Track[]>([])
  const writes = useRef(Promise.resolve())
  const playing = status === 'playing'
  const sourceFor = (t: Track) => audioSource(t, info, !!account)
  const playable = (t: Track) => sourceFor(t) !== 'none'
  const fail = (e: Error) => setError(e.message)
  const [transport] = useState(() => new PlaybackTransport({
    switching(remaining) {
      intent.current = 'play'
      // Avoid walking a whole library on authorization or network failures.
      fallback.current = remaining.slice(0, 2)
      setBusy(true)
    },
    sync(status, seconds, length) {
      setStatus(status)
      setPosition(seconds)
      setDuration(length)
      setBusy(status === 'buffering')
    },
    started(track, length, label, offset) {
      const action = intent.current
      intent.current = 'play'
      fallback.current = []
      setCurrent(track)
      setDuration(length)
      setQuality(label)
      setStatus(action === 'paused' ? 'paused' : 'playing')
      setPosition(offset)
      setBusy(false)
      setRevision(n => n + 1)
    },
    syncFailed() { setError('本次听歌记录未能同步到网易云') },
    ended() { setStatus('stopped'); setPosition(0) },
    failed(message, stopped) {
      setError(message)
      if (!stopped) return
      const next = fallback.current.shift()
      if (next) {
        intent.current = 'play'
        void transport.start(next)
      } else {
        setBusy(false)
        setStatus('stopped')
        setPosition(0)
      }
    },
  }))

  useEffect(() => {
    let alive = true
    if (window.desktop?.music) media('info').then(value => { if (alive) setInfo(value) }).catch(fail)
    musicApi.queue().then(items => {
      if (!alive || !items.length) return
      setQueue(items)
      const previous = items.find(t => t.id === mark.id)
      setCurrent(previous ?? items[0])
      if (previous && Number.isFinite(mark.position)) setPosition(Math.max(0, mark.position!))
    }).catch(fail).finally(() => { if (alive) { setReady(true); setBusy(false) } })
    return () => { alive = false; transport.dispose() }
  }, [transport, mark])

  useEffect(() => {
    transport.sourceFor = sourceFor
    const changed = transport.account !== account
    transport.account = account
    if (changed && transport.remote) {
      setQuality('')
      setDuration(0)
      setPreview(null)
      fallback.current = []
      void transport.stop().catch(fail)
      setStatus('stopped')
      setBusy(false)
      setPosition(0)
    }
  }, [transport, info, account])
  useEffect(() => { transport.quality = settings?.quality ?? 'high' }, [transport, settings?.quality])
  useEffect(() => { transport.setVolume(volume) }, [transport, volume])
  const previousInfo = useRef<MediaInfo | undefined>(undefined)
  useEffect(() => {
    const old = previousInfo.current?.sources
    previousInfo.current = info
    if (!old || !info) return
    const changed = new Set(Object.keys(old).filter(id => {
      const source = info.sources[id]
      return !source || source.revision !== old[id].revision || (old[id].available && !source.available)
    }))
    if (!changed.size) return
    transport.invalidate(changed)
    fallback.current = fallback.current.filter(t => !changed.has(t.netease_id!))
    if (!current?.netease_id || !changed.has(current.netease_id)) return
    void transport.stop().catch(fail)
    setStatus('stopped')
    setBusy(false)
    setPreview(null)
    setPosition(0)
    setDuration(0)
    setQuality('')
  }, [info, current, transport])
  useEffect(() => {
    if (!ready) return
    const save = () => {
      const seconds = playing ? transport.position : position
      localStorage.setItem(key, JSON.stringify({ id: current?.id, position: seconds, volume, mode }))
    }
    save()
    const leave = () => {
      save()
      if (transport.remote) void transport.stop().catch(() => {})
    }
    window.addEventListener('pagehide', leave)
    const timer = window.setInterval(save, 4000)
    return () => { window.clearInterval(timer); window.removeEventListener('pagehide', leave) }
  }, [ready, current?.id, playing, playing ? null : position, volume, mode, key, transport])

  const readPosition = useCallback(() => transport.position, [transport])

  const index = current ? queue.findIndex(t => sameTrack(current, t)) : -1
  const upcoming = queue.slice(index + 1)
  const before = queue.slice(0, Math.max(0, index))
  const playback = current ? [current, ...upcoming, ...before] : queue

  useEffect(() => {
    if (!current || status === 'stopped' || busy) return
    let candidates = upcoming.filter(playable)
    if (mode === '单曲循环') candidates = [current]
    if (mode === '列表循环' || mode === '随机播放') {
      candidates.push(...before.filter(playable))
      if (!candidates.length) candidates.push(current)
      if (mode === '随机播放') {
        const n = Math.floor(Math.random() * candidates.length)
        candidates.unshift(...candidates.splice(n, 1))
      }
    }
    void transport.schedule(candidates, mode === '单曲循环' ? 0 : fade)
  }, [transport, revision, queue, mode, fade, info, account, busy, current?.id, status])

  function persist(items: Track[]) {
    setQueue(items)
    const session = sessionStorage.getItem('session')
    writes.current = writes.current.then(async () => {
      if (session === sessionStorage.getItem('session')) await musicApi.saveQueue(items.map(t => t.id))
    }).catch(() => setError('当前队列未能保存，请检查连接'))
  }

  async function pause() {
    if (!current || !playing) return
    try { if (!await transport.pause()) return }
    catch (e) { fail(e as Error); return }
    setStatus('paused')
    setPosition(transport.position)
  }

  // The account owns one playback ticket. Keep the queue and resume position,
  // but discard the previous ticket before handing playback to the cup.
  function yieldPlayback() {
    if (status === 'stopped') return
    setPosition(transport.position)
    setPreview(null)
    setStatus('stopped')
    fallback.current = []
    void transport.stop()
  }

  async function selectTrack(track: Track, source = queue, restart = false) {
    if (busy) return
    if (!restart && sameTrack(current, track) && playing) return pause()
    if (!track.netease_id) { setError('这首歌暂无已确认的网易云关联'); return }
    if (!playable(track)) { setDialog(track); return }
    setPreview(null)
    setError('')
    const same = sameTrack(current, track)
    if (same && !restart && status === 'paused') {
      try { if (!await transport.resume()) return }
      catch (e) { fail(e as Error); return }
      setStatus('playing')
      return
    }
    const ordered = source.some(t => sameTrack(t, track)) ? source.filter(playable) : [track]
    const i = ordered.findIndex(t => sameTrack(t, track))
    fallback.current = ordered.slice(i + 1)
    if (mode === '列表循环' || mode === '随机播放') fallback.current.push(...ordered.slice(0, i))
    if (sourceFor(track) === 'netease') fallback.current = []
    setBusy(true)
    setStatus('stopped')
    intent.current = 'play'
    const offset = same && !restart ? position : 0
    setCurrent(track)
    setDuration(0)
    setPosition(offset)
    setQuality('')
    persist(ordered)
    await transport.start(track, offset)
  }

  function seek(at: number) {
    setPreview(null)
    if (!current || busy || status === 'stopped' || !Number.isFinite(at)) return
    setBusy(true)
    if (transport.remote) {
      void transport.seek(at)
        .catch(fail).finally(() => setBusy(false))
      return
    }
    intent.current = playing ? 'seek' : 'paused'
    void transport.start(current, Math.max(0, Math.min(at, duration - 0.01)), !playing)
  }

  function skip(direction: number) {
    const others = playback.slice(1).filter(playable)
    const next = mode === '随机播放' && direction > 0 ? others[Math.floor(Math.random() * others.length)]
      : direction > 0 ? others[0] : others.at(-1)
    if (next) void selectTrack(next, queue, true)
    else if (current) void selectTrack(current, queue, true)
  }

  function editQueue(track: Track, action: 'next' | 'remove' | 'append') {
    if (busy || sameTrack(current, track)) return
    if (action !== 'remove' && !playable(track)) { setDialog(track); return }
    const remaining = queue.filter(t => !sameTrack(t, track))
    if (action === 'append') remaining.push(track)
    if (action === 'next') remaining.splice(remaining.findIndex(t => sameTrack(current, t)) + 1, 0, track)
    persist(remaining)
    if (!current) setCurrent(remaining[0] ?? null)
  }

  useEffect(() => {
    const session = navigator.mediaSession
    if (!session || !current) return
    session.metadata = new MediaMetadata({ title: current.title, artist: current.artist, album: current.album })
    session.playbackState = playing ? 'playing' : status === 'paused' ? 'paused' : 'none'
    const handlers: Partial<Record<MediaSessionAction, MediaSessionActionHandler>> = {
      play: () => { if (!playing) void selectTrack(current) }, pause,
      previoustrack: () => skip(-1), nexttrack: () => skip(1),
      seekto: d => seek(d.seekTime ?? 0),
      seekbackward: d => seek(transport.position - (d.seekOffset ?? 10)),
      seekforward: d => seek(transport.position + (d.seekOffset ?? 10)),
    }
    const actions = Object.keys(handlers) as MediaSessionAction[]
    for (const a of actions) { try { session.setActionHandler(a, handlers[a]!) } catch { /* unsupported */ } }
    return () => {
      for (const a of actions) { try { session.setActionHandler(a, null) } catch { /* unsupported */ } }
      session.metadata = null
      session.playbackState = 'none'
    }
  }, [current, queue, status, mode, info, account, busy, duration])

  useEffect(() => {
    if (duration && status !== 'stopped') navigator.mediaSession?.setPositionState({ duration, position: Math.min(duration, position) })
    else navigator.mediaSession?.setPositionState()
  }, [position, status, duration, revision])

  return { current, setCurrent, setQueue, info, setInfo, sourceFor, playable, status, busy,
    playing, mode, setMode, volume, setVolume, position, readPosition, preview, setPreview, duration, dialog, setDialog, yieldPlayback,
    quality, lyricOffset: transport.lyricOffset, analyser: transport.analyser, playback, queue, selectTrack, seek, skip, editQueue, pause }
}
