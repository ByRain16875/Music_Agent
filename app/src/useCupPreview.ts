import { useCallback, useEffect, useLayoutEffect, useState } from 'react'
import type { MediaInfo, PlatformSong, Settings } from './api'
import { audioSource } from './audioSources'
import { PlaybackTransport } from './playbackTransport'
import type { PlaybackTrack } from './transport'

export type CupPlayer = {
  info?: MediaInfo
  quality?: Settings['quality']
  volume: number
  playing: boolean
  busy: boolean
  yieldPlayback: () => void
}

const seconds = 30

// A preview has no upcoming tracks, queue persistence or listening history.
export function useCupPreview(account: string, player: CupPlayer) {
  const [active, setActive] = useState<string>()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [transport] = useState(() => new PlaybackTransport<PlaybackTrack>({
    started() { setLoading(false) },
    ended() { setActive(undefined) },
    failed(message) { setActive(undefined); setError(message) },
    sync(status) { setLoading(status === 'buffering') },
    switching() {},
    syncFailed() {},
  }))

  const stop = useCallback(() => {
    void transport.stop()
    setActive(undefined)
    setError('')
  }, [transport])

  useLayoutEffect(() => {
    if (player.playing || player.busy) stop()
  }, [player.playing, player.busy, stop])
  useLayoutEffect(() => {
    window.addEventListener('pagehide', stop)
    return () => {
      window.removeEventListener('pagehide', stop)
      transport.dispose()
    }
  }, [stop, transport])
  useLayoutEffect(() => stop(), [account, stop])
  useEffect(() => { transport.setVolume(player.volume) }, [player.volume, transport])

  function toggle(song: PlatformSong) {
    const id = song.external_id
    stop()
    if (id === active || player.busy) return
    player.yieldPlayback()
    setActive(id)
    setLoading(true)
    transport.sourceFor = track => audioSource(track, player.info, !!account)
    transport.account = account
    transport.quality = player.quality ?? 'high'
    void transport.start({id, netease_id: id, title: song.title, duration_ms: song.duration_ms}, 0, false, seconds)
  }

  return {active, loading, error, stop, toggle, busy: player.busy, seconds}
}
