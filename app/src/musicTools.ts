import { call, musicApi, type PlatformSong, type Track } from './api'

// All actions stay in the signed-in workspace. No arbitrary files, URLs,
// platform credentials or remote mutation methods are passed to an agent.
export function musicTools(player: {
  available: (track: Track) => boolean
  play: (track: Track, queue: Track[], restart: boolean) => Promise<void>
  pause: () => Promise<void>
}) {
  const { available } = player
  function recommend(candidates: Track[], recent: Track[], limit = 30) {
    const played = new Set(recent.map(t => t.id))
    const artists = new Set(recent.slice(0, 10).map(t => t.artist))
    const score = (t: Track) => (available(t) ? 8 : 0) + (t.liked ? 3 : 0) +
      (artists.has(t.artist) ? 2 : 0) - (played.has(t.id) ? 1 : 0)
    return [...new Map(candidates.map(t => [t.id, t])).values()]
      .sort((a, b) => score(b) - score(a)).slice(0, limit)
  }
  return {
    available,
    recommend,
    async search(query: string, offset = 0) {
      const result = await call<{items: PlatformSong[]; next: number | null}>('netease', 'search', { query, offset })
      return { tracks: result.items.length ? await musicApi.platformTracks('netease', result.items) : [], next: result.next }
    },
    async play(ids: string[]) {
      const queue = (await musicApi.resolve(ids)).filter(available)
      if (!queue.length) throw new Error('未找到可用的本地或网易云音源')
      await player.play(queue[0], queue, true)
    },
    pause: player.pause,
  }
}
