import type { MediaInfo, Track } from './api'

export type AudioSource = 'local' | 'netease' | 'none'

// The connected account can request a stream. The provider decides per-track access.
export function audioSource(track: Pick<Track, 'netease_id'>, info: MediaInfo | undefined, authorized: boolean): AudioSource {
  const id = track.netease_id
  if (!id || !/^[1-9]\d{0,19}$/.test(id)) return 'none'
  if (info?.sources[id]?.available) return 'local'
  return authorized ? 'netease' : 'none'
}
