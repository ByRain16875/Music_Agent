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
  availability: 'playable' | 'pending' | 'candidate' | 'unavailable' | 'unmatched' | 'metadata'
  netease_id?: string | null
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

export type Account = { id: string; name: string; avatar?: string; bio?: string; follows?: number; fans?: number; level?: number; listens?: number }
export type LoginResult = { token?: string; owner?: string; account?: Account; error?: string; state?: string; image?: string; attempt?: string; offline?: boolean }
export type Login = { owner: string; account: Account; offline: boolean }
export const providerNames = { netease: '网易云音乐', qq: 'QQ 音乐', kugou: '酷狗音乐' }
export type Provider = keyof typeof providerNames
export type PlatformSong = Pick<Track, 'artist' | 'title' | 'album' | 'duration_ms' | 'cover_url'> & {
  external_id: string
  metadata?: {mark?: number; originCoverType?: number; publishTime?: number; pop?: number
    alia?: string[]; artist_ids?: string[]; album_id?: string}
}
export type CloudList = { liked_list?: boolean; cover?: string | null; id: string; name: string; owned: boolean; version: string; editable: boolean; count: number | null }
export type PlatformList = { liked_list?: boolean; version?: string; editable?: boolean; id: string; name: string; owned: boolean; count: number | null; dir?: number; cover: string | null }
export type Settings = { quality: 'standard' | 'high' | 'lossless'; theme: 'dark' | 'light' | 'system'; cache_directory: string; autoplay: boolean; crossfade_seconds: number }

const API_BASE = (import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000').replace(/\/$/, '')

export const coverUrl = (path: string) => path.startsWith('/api/covers/') ? API_BASE + path : path

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

function expire(token: string | null) {
  if (token && token === sessionStorage.getItem('session')) {
    sessionStorage.removeItem('session')
    window.dispatchEvent(new Event('expired'))
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = sessionStorage.getItem('session')
  const headers = new Headers(init?.headers)
  headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', 'Bearer ' + token)
  const response = await fetch(API_BASE + path, { ...init, headers })
  if (!response.ok) {
    if (response.status === 401) expire(token)
    const detail = (await response.json().catch(() => null))?.detail
    throw new ApiError(response.status, typeof detail === 'string' ? detail : '请求失败，请检查输入或服务状态')
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export type TagField = 'language' | 'genre' | 'mood' | 'edition' | 'instrumental'
export type PortraitLabel = {label: string; count: number; lists: number}
type PortraitList = {id: string; name: string; count: number | null}
export type MusicPortrait = {
  pending: PortraitList[]
  analyzed: (PortraitList & {highlights: string[]; artist: string | null})[]
  empty: number; unique: number; summary: string; artist_count: number; artists: PortraitLabel[]
  stats: Record<TagField, {known: number; top: PortraitLabel[]}>
}
export type WikiEntry = {id: string; language?: string; genres: string[]; mood?: string[]}
export type TagState = 'pending' | 'processing' | 'completed' | 'unknown' | 'failed'
export type JobAction = 'start' | 'pause' | 'resume' | 'retry_failed' | 'retry_unknown'
export type Job = {
  can_resume: boolean
  state: 'running' | 'paused' | 'budget' | 'finished' | 'error'
  calls: number; budget: number; total: number; elapsed_ms: number; tokens: number; usage_reports: number; notice: string
}
export type AgentTurn = { question: string; answer: string }
export type RecoQuery = {
  message: string; history: AgentTurn[]; mode: 'online' | 'local'; count: number
  exclude: string[]; liked: string[]; recent: string[]
}
export type RecoModel = {configured: boolean; provider: string; name: string; notice: string}
export type RecoIntent = {tags: string[]; avoid: string[]; artists: string[]; hints: string[]}
export type RecoPlan = {ids: string[]; wiki: string[]; intent: RecoIntent; online: boolean; notice: string}
export type RecoReply = {
  answer: string; online: boolean; notice: string
  picks: {track: Track; reason: string; tags: Partial<Record<TagField, string[]>>; sources: Partial<Record<TagField, string>>}[]
}
export type AnalysisMode = 'local' | 'online'
export type Analysis = {
  report: {
    total: number; timed: number; duration_ms: number; artist_count: number
    review: string; advice: string
    themes: string[]
    sources: Record<TagField, Record<string, number>>
    stats: Record<TagField, {counts: Record<string, number>; known: number}>
  }
  songs: (Record<TagField, string[]> & {title: string; artist: string; state: TagState
    sources: Partial<Record<TagField, string>>
    details: Partial<Record<TagField, {version: string; confidence: string; evidence: unknown; updated_at: string}>>})[]
  job: Job | null
  wiki: string[]
  answer: string
  online: boolean
  model: {configured: boolean; provider: string; name: string; remaining: number; notice: string
    unique: number; counts: Record<TagState, number>}
}

const recommendations = '/api/ai/recommendations'
const desktop = {'X-Music-Desktop': '1'}

export const musicApi = {
  portrait: (signal: AbortSignal) => request<MusicPortrait>('/api/profile/music', {headers: desktop, signal}),
  recommendationSettings: (signal: AbortSignal) => request<RecoModel>(recommendations, {headers: desktop, signal}),
  plan: (query: RecoQuery, signal: AbortSignal) => request<RecoPlan>(recommendations + '/plan',
    {method: 'POST', headers: desktop, signal, body: JSON.stringify(query)}),
  recommendationWiki: (entries: WikiEntry[], signal: AbortSignal) => request<{count: number}>(recommendations + '/wiki',
    {method: 'PUT', headers: desktop, signal, body: JSON.stringify(entries)}),
  recommend: (query: RecoQuery, {ids, intent}: RecoPlan, signal: AbortSignal) => request<RecoReply>(recommendations,
    {method: 'POST', headers: desktop, signal, body: JSON.stringify({...query, ids, intent})}),
  queueStatus: (signal: AbortSignal) => request<{redis: boolean; celery: boolean}>('/api/ai/queue', {
    headers: {'X-Music-Desktop': '1'}, signal }),
  wikiPlan: (list: CloudList, signal: AbortSignal) =>
    request<{ids: string[]; running: boolean}>(`/api/ai/playlists/${list.id}/wiki?version=${encodeURIComponent(list.version)}`, {
      headers: {'X-Music-Desktop': '1'}, signal }),
  tagJob: (list: CloudList, signal: AbortSignal, action?: JobAction, budget = 3) =>
    request<Job | null>(`/api/ai/playlists/${list.id}/job?version=${encodeURIComponent(list.version)}`, {
      method: action ? 'POST' : 'GET', headers: {'X-Music-Desktop': '1'}, signal,
      body: action && JSON.stringify({action, budget}) }),
  wiki: (list: CloudList, entries: WikiEntry[], signal: AbortSignal) =>
    request<{count: number}>(`/api/ai/playlists/${list.id}/wiki?version=${encodeURIComponent(list.version)}`, {
      method: 'PUT', headers: {'X-Music-Desktop': '1'}, signal, body: JSON.stringify(entries) }),
  analyze: (list: CloudList, message: string, mode: AnalysisMode, history: AgentTurn[], signal: AbortSignal) =>
    request<Analysis>(`/api/ai/playlists/${list.id}/chat?version=${encodeURIComponent(list.version)}`, {
      method: 'POST', headers: {'X-Music-Desktop': '1'}, signal, body: JSON.stringify({message, mode, history}) }),

  platformTracks: (provider: Provider, songs: PlatformSong[]) => request<Track[]>('/api/library/platform-tracks',
    { method: 'POST', headers: {'X-Music-Desktop': '1'}, body: JSON.stringify({ provider, songs }) }),
  metadata: (id: string, signal: AbortSignal) => request<MusicInfo>(`/api/tracks/${id}/metadata`, {signal}),
  directory: (q: string) => request<Entry[]>('/api/directory?q=' + encodeURIComponent(q)),
  detail: ({ kind, id }: EntryRef) => request<Detail>(`/api/directory/${kind}/${id}`),
  resolve: (track_ids: string[]) => request<Track[]>('/api/library/resolve', {
    method: 'POST', body: JSON.stringify({track_ids}) }),
  cloudLists: (account: string) => request<CloudList[]>('/api/library/netease?account=' + encodeURIComponent(account)),
  snapshot: (account: string, id: string) => request<{version: string; track_ids: string[]; tags?: string[] | null} | null>(
    `/api/library/netease/${encodeURIComponent(id)}?account=${encodeURIComponent(account)}`),
  index: (account: string, lists: PlatformList[], invalidate: string) => request<CloudList[]>('/api/library/netease/index', {
    method: 'PUT', headers: {'X-Music-Desktop': '1'}, body: JSON.stringify({account, lists, invalidate}) }),
  sync: (account: string, {id, version}: CloudList, track_ids: string[], tags: string[]) => request('/api/library/netease', {
    method: 'PUT', headers: {'X-Music-Desktop': '1'}, body: JSON.stringify({id, version, account, track_ids, tags}) }),
  saveQueue: (track_ids: string[]) => request<Track[]>('/api/playback/queue',
    { method: 'PUT', body: JSON.stringify({ track_ids }) }),
  saveSettings: (value: Partial<Settings>) => request<Settings>('/api/settings',
    { method: 'PATCH', body: JSON.stringify(value) }),
  parse: (data: object, signal: AbortSignal) => request<{ lines: Lyric[] }>('/api/lyrics/parse', {
    method: 'POST', headers: {'X-Music-Desktop': '1'}, body: JSON.stringify(data), signal }),
  queue: () => request<Track[]>(`/api/playback/queue`),
  settings: () => request<Settings>(`/api/settings`),
}

export async function call<T>(provider: Provider, action: string, params = {}): Promise<T> {
  const token = sessionStorage.getItem('session')
  if (!window.desktop?.music || !token) throw new Error('请在声线桌面端连接音乐平台')
  const result = await window.desktop.music(token, { provider, action, ...params })
  if (result.expired) expire(token)
  if (token !== sessionStorage.getItem('session')) throw new Error('登录账号已切换')
  if (provider === 'netease' && result.platformExpired) window.dispatchEvent(new Event('cloud-expired'))
  if (result.error) throw new Error(result.error)
  return result.data as T
}

export async function neteaseTracks(action: 'daily' | 'recent' | 'songs', account: string, ids?: string[]) {
  const items = await call<PlatformSong[]>('netease', action, { account, ids })
  return items.length ? musicApi.platformTracks('netease', items) : []
}

export type MediaInfo = {
  root: string; bytes: number; capacity: number; days: number
  sources: Record<string, { track: string; cached: boolean; format: string; available: boolean; revision?: string }>
}

export function media<T = MediaInfo>(action: string, id?: string | null, options = {}) {
  return call<T>('netease', 'media', {request: { action, id, ...options }})
}
