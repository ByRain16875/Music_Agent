export type Mood = 'focus' | 'evening' | 'energy' | 'chill'

export type Track = {
  id: string
  title: string
  artist: string
  album: string
  artists: {id: string; name: string; join: string}[]
  release_id: string | null
  slot_id: string | null
  position: number | null
  disc: number | null
  duration: string
  mood: Mood | null
  duration_ms: number | null
  playable: boolean
  availability: 'playable' | 'pending' | 'candidate' | 'unavailable' | 'unmatched'
  provider: string
  cover_url: string | null
  cover_fallback: string | null
  color: string
  liked?: boolean
}

export type EntryRef = { kind: 'artist' | 'album'; id: string }
export type Entry = EntryRef & {
  name: string; description: string | null; category: string | null; country: string | null
  date: string | null; artist: string | null; total: number
  cover_url: string | null; cover_fallback: string | null
}
export type MusicInfo = {
  genres: string[]; genre_source: string | null; aliases: string[]; credits: Record<string, string[]>
  description: string | null; description_source: string | null
  language: string | null; company: string | null; first_release: string | null
  listeners: number | null; listens: number | null; stats_day: string | null
}
export type Detail = { item: Entry; related: Entry[]; tracks: Track[]; info?: MusicInfo }

export type Lyric = { ms: number | null; text: string; translation: string | null; romanization?: string }
export type PlayerState = { status: string; position: number; duration?: number; volume?: number; ended?: boolean }

export type Playlist = { id: string; name: string; description: string; is_public: boolean; track_ids: string[]; created_at: string }
export type Comment = { id: string; track_id: string; author: string; content: string; parent_id?: string | null; likes: number; created_at: string }
export type Profile = { id: string; display_name: string; bio: string; avatar_url?: string | null }
export type Settings = { quality: 'standard' | 'high' | 'lossless'; theme: 'dark' | 'light' | 'system'; cache_directory: string; autoplay: boolean; crossfade_seconds: number }

const API_BASE = (import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000').replace(/\/$/, '')

export const coverUrl = (path: string) => path.startsWith('/api/covers/') ? API_BASE + path : path

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = sessionStorage.getItem('session')
  const headers = new Headers(init?.headers)
  headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', 'Bearer ' + token)
  const response = await fetch(API_BASE + path, { ...init, headers })
  if (!response.ok) {
    if (token && token === sessionStorage.getItem('session')) {
      if (response.status === 401) {
        sessionStorage.removeItem('session')
        window.dispatchEvent(new Event('expired'))
      }
      if (response.status === 428) window.dispatchEvent(new Event('reauthorize'))
    }
    const detail = (await response.json().catch(() => null))?.detail
    throw new Error(typeof detail === 'string' ? detail : '请求失败，请检查输入或服务状态')
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const musicApi = {
  metadata: (id: string, signal: AbortSignal) => request<MusicInfo>(`/api/tracks/${id}/metadata`, {signal}),
  directory: (q: string) => request<Entry[]>('/api/directory?q=' + encodeURIComponent(q)),
  detail: ({ kind, id }: EntryRef) => request<Detail>(`/api/directory/${kind}/${id}`),
  authenticate: (register: boolean, username: string, password: string) =>
    request<{ token: string }>(register ? '/api/auth/register' : '/api/auth/login',
      { method: 'POST', body: JSON.stringify({ username, password }) }),
  logout: () => request<void>('/api/auth/logout', { method: 'POST' }),
  netease: (start = false) => request<{ authorized: boolean; qr?: string }>(
    '/api/auth/netease?start=' + start, { method: 'POST', headers: { 'X-Music-Desktop': '1' } }),
  saveQueue: (track_ids: string[]) => request<Track[]>('/api/playback/queue',
    { method: 'PUT', body: JSON.stringify({ track_ids }) }),
  playlist: (id: string) => request<Playlist & { tracks: Track[] }>('/api/playlists/' + id),
  changeTrack: (id: string, trackId: string, remove = false) =>
    request<Playlist & { tracks: Track[] }>(`/api/playlists/${id}/tracks/${trackId}`,
      { method: remove ? 'DELETE' : 'POST' }),
  saveSettings: (value: Partial<Settings>) => request<Settings>('/api/settings',
    { method: 'PATCH', body: JSON.stringify(value) }),
  home: () => request<{ recommendations: Track[]; recent: Track[] }>(`/api/home`),
  search: (query: string, offset = 0, playableOnly = true) => request<Track[]>(`/api/search?q=${encodeURIComponent(query)}&offset=${offset}&limit=50&playable_only=${playableOnly}`),
  lyrics: (id: string, signal: AbortSignal) => request<{ lines: Lyric[] }>(`/api/tracks/${id}/lyrics`,
    { headers: { 'X-Music-Desktop': '1' }, signal }),
  control: (track_id: string, action: 'play' | 'pause' | 'resume' | 'stop' | 'state' | 'seek' | 'volume', position?: number, volume?: number) =>
    request<PlayerState>('/api/playback/control', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Music-Desktop': '1' },
      body: JSON.stringify({ track_id, action, position, volume }),
    }),
  like: (trackId: string, liked: boolean) => request<Track>(`/api/library/likes/${trackId}`, { method: liked ? 'POST' : 'DELETE' }),
  likes: () => request<Track[]>(`/api/library/likes`),
  recent: () => request<Track[]>(`/api/library/recent`),
  local: () => request<Track[]>(`/api/library/local`),
  downloads: () => request<Track[]>(`/api/library/downloads`),
  playback: (trackId: string, action: 'play' | 'pause' | 'complete' = 'play', position = 0) => request(`/api/playback/events`, { method: 'POST', body: JSON.stringify({ track_id: trackId, action, position }) }),
  queue: () => request<Track[]>(`/api/playback/queue`),
  playlists: () => request<Playlist[]>(`/api/playlists`),
  createPlaylist: (payload: Pick<Playlist, 'name' | 'description' | 'is_public'>) => request<Playlist>(`/api/playlists`, { method: 'POST', body: JSON.stringify(payload) }),
  comments: (trackId: string) => request<Comment[]>(`/api/tracks/${trackId}/comments`),
  addComment: (trackId: string, content: string, parentId?: string) => request<Comment>(`/api/tracks/${trackId}/comments`, { method: 'POST', body: JSON.stringify({ content, parent_id: parentId }) }),
  chat: (message: string) => request<{ answer: string; tracks: Track[] }>(`/api/ai/chat`, { method: 'POST', body: JSON.stringify({ message }) }),
  profile: () => request<Profile>(`/api/profile`),
  settings: () => request<Settings>(`/api/settings`),
}
