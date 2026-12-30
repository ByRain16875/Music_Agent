import { call, type Settings, type Track } from './api'
import type { AudioSource } from './audioSources'
import { Transport, type Callbacks, type PlaybackTrack } from './transport'

type Stream = { ticket: string; preview: boolean; quality: string; lyricOffset: number }
type Session = { audio: HTMLAudioElement; lyricOffset?: number; ticket?: string; timer?: number }
type Events<T> = Callbacks<T> & {
  syncFailed: () => void
  switching: (remaining: T[]) => void
  sync: (status: 'playing' | 'buffering' | 'paused', seconds: number, duration: number) => void
}

function release(ticket: string) {
  void call('netease', 'release', { ticket }).catch(() => {})
}

// Web Audio schedules local files. The media element owns the online clock.
export class PlaybackTransport<T extends PlaybackTrack = Track> {
  private local: Transport<T>
  private events: Events<T>
  private online?: Session
  private next: T[] = []
  private volume = 80
  account?: string
  quality: Settings['quality'] = 'high'
  sourceFor: (t: T) => AudioSource = () => 'none'

  constructor(events: Events<T>) {
    this.events = events
    this.local = new Transport({ ...events, ended: () => this.advance() })
  }

  get lyricOffset() { return this.online?.lyricOffset ?? 0 }
  get remote() { return !!this.online }
  get analyser() { return this.online ? undefined : this.local.analyser }
  get position() { return this.online?.audio.currentTime ?? this.local.position }

  async start(track: T, offset = 0, paused = false, previewSeconds?: number) {
    this.next = []
    this.stopOnline()
    const source = this.sourceFor(track)
    if (source === 'local') return this.local.start(track, offset, paused, previewSeconds)
    this.local.stop()
    if (source === 'none' || !this.account) return this.events.failed('请扫码连接网易云或关联本地音频', true)

    const account = this.account
    const audio = new Audio()
    const session: Session = { audio }
    this.online = session
    const fail = (message: string) => {
      if (this.online !== session) return
      this.stopOnline()
      this.events.failed(message, true)
    }
    const watch = () => {
      window.clearTimeout(session.timer)
      session.timer = window.setTimeout(() => fail('网易云缓冲超时，请检查网络后重试'), 30000)
    }
    let stream: Stream
    try {
      stream = await call<Stream>('netease', 'playback', {
        id: track.netease_id, account: this.account, quality: this.quality,
      })
    } catch (e) { return fail((e as Error).message) }
    if (this.online !== session) return release(stream.ticket)
    session.ticket = stream.ticket
    session.lyricOffset = stream.lyricOffset
    let started = false
    let since: number | undefined
    let elapsed = 0
    const stopCounting = () => {
      if (since !== undefined) elapsed += performance.now() - since
      since = undefined
    }
    audio.onseeking = stopCounting
    const length = () => Number.isFinite(audio.duration) ? audio.duration : (track.duration_ms ?? 0) / 1000
    audio.volume = this.volume / 100
    audio.onloadedmetadata = () => {
      if (this.online === session && offset > 0 && offset < length()) audio.currentTime = offset
    }
    audio.onplaying = () => {
      if (this.online !== session || audio.paused) return
      window.clearTimeout(session.timer)
      if (previewSeconds) {
        session.timer = window.setTimeout(finish, Math.max(0, previewSeconds - audio.currentTime) * 1000)
      }
      since ??= performance.now()
      if (!started) {
        started = true
        this.events.started(track, length(), '网易云 · ' + (stream.preview ? '试听' : stream.quality), audio.currentTime)
      }
      this.events.sync('playing', audio.currentTime, length())
    }
    audio.onwaiting = () => {
      stopCounting()
      if (this.online !== session || audio.paused) return
      watch()
      if (started) this.events.sync('buffering', audio.currentTime, length())
    }
    audio.onpause = () => {
      stopCounting()
      if (this.online !== session || audio.ended || !started) return
      window.clearTimeout(session.timer)
      this.events.sync('paused', audio.currentTime, length())
    }
    const finish = () => {
      stopCounting()
      if (this.online !== session) return
      const seconds = Math.floor(Math.min(elapsed / 1000, audio.currentTime))
      this.stopOnline()
      if (!previewSeconds && !stream.preview && seconds > 0) {
        void call('netease', 'listened', { account, id: track.netease_id, seconds })
          .catch(() => this.events.syncFailed())
      }
      this.advance()
    }
    audio.onended = finish
    if (previewSeconds) audio.ontimeupdate = () => {
      if (audio.currentTime >= previewSeconds) finish()
    }
    const unavailable = () => fail('网易云音频无法播放，请检查网络、账号权限或切换音质后重试')
    audio.onerror = unavailable
    watch()
    audio.src = 'musicstream://netease/' + stream.ticket
    await audio.play().catch(unavailable)
  }

  schedule(candidates: T[], fade: number) {
    const split = this.online ? 0 : candidates.findIndex(t => this.sourceFor(t) !== 'local')
    this.next = split < 0 ? [] : candidates.slice(split)
    if (!this.online) void this.local.schedule(split < 0 ? candidates : candidates.slice(0, split), fade)
  }

  private advance() {
    const [track, ...remaining] = this.next
    if (!track) return this.events.ended()
    this.events.switching(remaining)
    void this.start(track)
  }

  async pause() {
    if (this.online) this.online.audio.pause()
    else await this.local.pause()
    return true
  }

  async resume() {
    const session = this.online
    if (session) {
      await session.audio.play()
      return this.online === session && !session.audio.paused
    }
    await this.local.resume()
    return true
  }

  async seek(at: number) {
    const audio = this.online?.audio
    if (audio) {
      if (!Number.isFinite(audio.duration)) throw new Error('当前音源暂不支持定位')
      audio.currentTime = Math.max(0, Math.min(at, audio.duration - 0.01))
      this.events.sync(audio.paused ? 'paused' : 'playing', audio.currentTime, audio.duration)
    }
  }

  setVolume(value: number) {
    this.volume = value
    this.local.setVolume(value)
    if (this.online) this.online.audio.volume = value / 100
  }

  invalidate(ids: Set<string>) { this.local.invalidate(ids) }

  private stopOnline() {
    const session = this.online
    if (!session) return
    this.online = undefined
    window.clearTimeout(session.timer)
    session.audio.pause()
    session.audio.removeAttribute('src')
    session.audio.load()
    if (session.ticket) release(session.ticket)
  }

  async stop() {
    this.next = []
    this.local.stop()
    this.stopOnline()
  }

  dispose() {
    this.local.dispose()
    this.stopOnline()
  }
}
