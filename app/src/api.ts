export type Mood = 'focus' | 'evening' | 'energy' | 'chill'

export type Track = {
  id: string
  title: string
  artist: string
  album: string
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

export type Playlist = { id: string; name: string; description: string; is_public: boolean; track_ids: string[]; created_at: string }
export type Comment = { id: string; track_id: string; author: string; content: string; parent_id?: string | null; likes: number; created_at: string }
export type Profile = { id: string; display_name: string; bio: string; avatar_url?: string | null }
export type Settings = { quality: 'standard' | 'high' | 'lossless'; theme: 'dark' | 'light' | 'system'; cache_directory: string; autoplay: boolean; crossfade_seconds: number }

const API_BASE = (import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000').replace(/\/$/, '')

export const coverUrl = (path: string) => path.startsWith('/api/covers/') ? API_BASE + path : path

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, { headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) }, ...init })
  if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail ?? `Request failed (${response.status})`)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const musicApi = {
  home: () => request<{ recommendations: Track[]; recent: Track[] }>(`/api/home`),
  search: (query: string, offset = 0, playableOnly = true) => request<Track[]>(`/api/search?q=${encodeURIComponent(query)}&offset=${offset}&limit=50&playable_only=${playableOnly}`),
  control: (track_id: string, action: 'play' | 'pause' | 'resume' | 'stop' | 'state' | 'seek', position?: number) =>
    request<{ status: string; position: number }>('/api/playback/control', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Music-Desktop': '1' },
      body: JSON.stringify({ track_id, action, position }),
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
