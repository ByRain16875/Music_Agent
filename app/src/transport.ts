import { media, type Track } from './api'

export const modes = ['顺序播放', '列表循环', '单曲循环', '随机播放'] as const
export type Mode = typeof modes[number]
export const sameTrack = (a: Track | null, b: Track) =>
  a?.slot_id && b.slot_id ? a.slot_id === b.slot_id : a?.id === b.id

export type PlaybackTrack = Pick<Track, 'id' | 'netease_id' | 'title' | 'duration_ms'>
type Voice<T> = {
  node: AudioBufferSourceNode; gain: GainNode; track: T
  start: number; end: number; offset: number
}
export type Callbacks<T = Track> = {
  started: (track: T, duration: number, quality: string, offset: number) => void
  failed: (message: string, stopped: boolean) => void
  ended: () => void
}

// AudioBufferSourceNode.start uses the hardware clock, even when Chromium
// throttles UI timers. Only the current and upcoming decoded files are retained.
export class Transport<T extends PlaybackTrack = Track> {
  private ctx?: AudioContext
  private master?: GainNode
  analyser?: AnalyserNode
  private current?: Voice<T>
  private next?: Voice<T>
  private generation = 0
  private plan = 0
  private volume = 80
  private pending = false
  private ended = false
  private transition?: number
  private voices = new Set<Voice<T>>()
  private reads = new Map<string, Promise<AudioBuffer>>()
  private callbacks: Callbacks<T>

  constructor(callbacks: Callbacks<T>) { this.callbacks = callbacks }

  setVolume(value: number) {
    this.volume = value
    if (this.master && this.ctx) this.master.gain.setTargetAtTime(value / 100, this.ctx.currentTime, 0.01)
  }

  private init() {
    if (!this.ctx) {
      const ctx = this.ctx = new AudioContext()
      this.master = ctx.createGain()
      this.master.gain.value = this.volume / 100
      this.analyser = ctx.createAnalyser()
      this.analyser.fftSize = 256
      this.master.connect(this.analyser).connect(ctx.destination)
    }
    return this.ctx
  }

  get position() {
    const v = this.current
    return !v ? 0 : Math.min(v.end, Math.max(v.start, this.ctx!.currentTime)) - v.start + v.offset
  }

  async pause() { await this.ctx?.suspend() }
  async resume() { await this.ctx?.resume() }

  private load(track: T) {
    const id = track.netease_id!
    const existing = this.reads.get(id)
    if (existing) return existing
    const context = this.ctx!
    const decode = async () => {
      const data = await media<Uint8Array>('read', id)
      return context.decodeAudioData(new Uint8Array(data).buffer)
    }
    const result: Promise<AudioBuffer> = decode().catch(() => {
      if (this.reads.get(id) !== result) throw new Error('音源已更换')
      return decode()
    }).finally(() => {
      if (this.reads.get(id) === result) this.reads.delete(id)
    })
    this.reads.set(id, result)
    return result
  }

  private voice(track: T, buffer: AudioBuffer, start: number, offset: number, fade: number, limit?: number): Voice<T> {
    const ctx = this.ctx!
    const node = ctx.createBufferSource()
    node.buffer = buffer
    const gain = ctx.createGain()
    node.connect(gain).connect(this.master!)
    if (fade > 0) {
      gain.gain.setValueAtTime(0, start)
      gain.gain.linearRampToValueAtTime(1, start + fade)
    }
    const length = Math.min(buffer.duration - offset, limit ?? Infinity)
    const voice = { node, gain, track, start, offset, end: start + length }
    this.voices.add(voice)
    node.onended = () => {
      this.voices.delete(voice)
      node.disconnect()
      gain.disconnect()
      if (this.current !== voice) return
      if (this.next) this.promote()
      else {
        this.ended = true
        if (!this.pending) this.finish()
      }
    }
    if (limit === undefined) node.start(start, offset)
    else node.start(start, offset, length)
    return voice
  }

  private finish() {
    this.current = undefined
    this.callbacks.ended()
  }

  private announce(v: Voice<T>) {
    const b = v.node.buffer!
    this.callbacks.started(v.track, b.duration, (b.sampleRate / 1000) + ' kHz · ' + b.numberOfChannels + ' 声道', v.offset)
  }

  private promote() {
    if (!this.next || !this.current) return
    if (this.ctx!.currentTime + 0.001 < this.next.start) {
      this.transition = window.setTimeout(() => this.promote(), Math.max(40, (this.next.start - this.ctx!.currentTime) * 1000))
      return
    }
    window.clearTimeout(this.transition)
    this.current = this.next
    this.next = undefined
    this.ended = false
    this.announce(this.current)
  }

  async start(track: T, offset = 0, paused = false, limit?: number) {
    const ctx = this.init()
    const warm = this.next?.track.id === track.id ? this.next.node.buffer :
      this.current?.track.id === track.id ? this.current.node.buffer : null
    this.stop()
    const generation = this.generation
    try {
      if (!paused) await ctx.resume()
      const buffer = warm ?? await this.load(track)
      if (generation !== this.generation) return
      const from = offset >= buffer.duration ? 0 : Math.max(0, offset)
      this.current = this.voice(track, buffer, ctx.currentTime, from, 0, limit)
      this.announce(this.current)
    } catch {
      if (generation === this.generation) this.callbacks.failed('音频不可用或格式不支持，已重试一次', true)
    }
  }

  async schedule(candidates: T[], seconds: number) {
    const current = this.current
    if (!current || !this.ctx) return
    const plan = ++this.plan
    window.clearTimeout(this.transition)
    if (this.next) {
      this.next.node.stop()
      this.next = undefined
      current.gain.gain.cancelScheduledValues(this.ctx.currentTime)
      current.gain.gain.setValueAtTime(1, this.ctx.currentTime)
    }
    this.pending = !!candidates.length
    for (const track of candidates) {
      try {
        const buffer = current.track.id === track.id ? current.node.buffer! : await this.load(track)
        if (plan !== this.plan || current !== this.current) return
        const now = this.ctx.currentTime
        const fade = Math.max(0, Math.min(seconds, buffer.duration / 2, (current.end - now) / 2))
        const start = Math.max(now, current.end - fade)
        this.next = this.voice(track, buffer, start, 0, fade)
        if (fade) {
          current.gain.gain.setValueAtTime(1, start)
          current.gain.gain.linearRampToValueAtTime(0, current.end)
        }
        this.pending = false
        this.transition = window.setTimeout(() => this.promote(), (start - now) * 1000)
        return
      } catch {
        if (plan !== this.plan) return
        this.callbacks.failed('预载失败，已跳过《' + track.title + '》', false)
      }
    }
    this.pending = false
    if (this.ended) this.finish()
  }

  invalidate(ids: Set<string>) {
    for (const id of ids) this.reads.delete(id)
    // A previous track may still be fading out.
    for (const voice of this.voices) {
      if (voice !== this.current && voice !== this.next && ids.has(voice.track.netease_id!)) voice.node.stop()
    }
  }

  stop() {
    ++this.plan
    ++this.generation
    window.clearTimeout(this.transition)
    this.current = this.next = undefined
    this.ended = this.pending = false
    for (const voice of this.voices) {
      voice.node.onended = null
      voice.node.stop()
      voice.node.disconnect()
      voice.gain.disconnect()
    }
    this.voices.clear()
  }

  dispose() {
    this.stop()
    this.reads.clear()
    void this.ctx?.close()
    this.ctx = undefined
    this.master = undefined
    this.analyser = undefined
  }
}
