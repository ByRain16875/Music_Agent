// Only fixed, allowlisted library operations are exposed by the desktop bridge.
const { randomBytes } = require('node:crypto')
const { wikiFields } = require('./wiki.cjs')
const { cupEntries } = require('../src/cupSongs.js')
const { playbackSetup } = require('./netease-playback.cjs')
const preparePlayback = playbackSetup()

class SourceError extends Error {
  constructor(message, expired = false) {
    super(message)
    this.expired = expired
  }
}
const expired = () => new SourceError('平台登录已失效，请重新扫码连接', true)
const invalid = () => new SourceError('平台未返回有效数据，请稍后重试')
function array(value) {
  if (!Array.isArray(value)) throw invalid()
  return value
}

function clean(value) {
  return String(value ?? '').replace(/<[^>]*>/g, '').replace(/\0/g, '').trim().slice(0, 500)
}

function names(value) {
  return Array.isArray(value) ? value.map(s => clean(s?.name ?? s?.author_name ?? s)).filter(Boolean).join(' / ') : value
}

function artwork(value) {
  if (!value) return null
  try {
    const url = new URL(String(value).replace('{size}', '240'))
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.port ||
        !/^(?:[\w-]+\.music\.126\.net|y\.gtimg\.cn|imge(?:ssl)?\.kugou\.com)$/.test(url.hostname)) return null
    const result = 'https://' + url.hostname + url.pathname
    return result.length <= 1024 ? result : null
  } catch { return null }
}

function song(id, title, artist, album, duration, cover) {
  const ms = Math.round(Number(duration))
  return { external_id: clean(id), title: clean(title), artist: clean(artist) || '未知歌手',
    album: clean(album) || '未知专辑', duration_ms: ms > 0 && ms < 2147483648 ? ms : null, cover_url: artwork(cover) }
}

function playlist(id, name, count, owned, cover, dir) {
  return { id: clean(id), name: clean(name) || '未命名歌单', cover: artwork(cover),
    count: Number.isSafeInteger(Number(count)) && count != null ? Number(count) : null, owned,
    dir: dir != null && Number.isSafeInteger(Number(dir)) ? Number(dir) : undefined }
}

// Page boundaries are determined before filtering unusable rows or non-playlist entries.
function page(raw, normalize, offset, limit, total, more) {
  const list = array(raw)
  const items = list.filter(Boolean).map(normalize).filter(item =>
    item && /^[\w-]{1,128}$/.test(item.id || item.external_id || '') && (item.id || item.title))
  const next = offset + list.length
  const hasMore = more ?? (total != null ? next < Number(total) : list.length === limit)
  return { items, next: list.length && hasMore ? next : null }
}

function moduleFailure(action, code) {
  const status = Number(code)
  if ([301, 401].includes(status)) return expired()
  if (action !== 'song_url_v1') return invalid()
  const detail = Number.isInteger(status) && status >= 300 && status < 600 ? '（' + status + '）' : ''
  return new SourceError('网易云播放请求失败' + detail + '，请稍后重试')
}

async function moduleCall(api, session, action, params = {}, kugou = false) {
  const cookie = { ...session.cookies }
  if (action === 'song_url_v1') {
    try {
      const deviceId = await preparePlayback()
      cookie.deviceId ||= deviceId
    } catch {
      throw new SourceError('网易云播放初始化失败，请检查网络和本机存储后重试')
    }
    params = { ...params, timeout: 12000 }
  }
  let result
  try {
    result = await api[action]({ ...params, cookie })
  } catch (e) {
    throw moduleFailure(action, e?.body?.code ?? e?.status)
  }
  const body = result?.body
  if (!body || body.status === 0 || (body.code && ![200, 800, 801, 802, 803].includes(Number(body.code)))) {
    throw moduleFailure(action, body?.code ?? result?.status)
  }
  if (kugou && action === 'login_qr_check' && Number(body.data?.status) === 4) {
    const { token, userid } = body.data
    if (!token || !userid) throw invalid()
    Object.assign(session.cookies, { token, userid: String(userid) })
  }
  for (const line of result.cookie ?? []) {
    const pair = String(line).split(';')[0]
    const i = pair.indexOf('=')
    // A public KuGou playlist can carry its creator's userid. Only a confirmed QR may change identity.
    if (kugou && pair.slice(0, i) !== 'dfid') continue
    if (i > 0 && /^[\w-]+$/.test(pair.slice(0, i)) && pair.slice(i + 1)) {
      session.cookies[pair.slice(0, i)] = pair.slice(i + 1)
    }
  }
  return body
}

async function qqRequest(session, route, params = {}) {
  // In-process Web Request adapter. The package root would start an HTTP listener.
  const { handleRequest } = require('@yakult-green-tea/qq-music-api/serverless')
  session.secret ??= randomBytes(32).toString('hex')
  const url = new URL(route, 'https://qq.local')
  url.search = new URLSearchParams(params).toString()
  const res = await handleRequest(new Request(url, {
    headers: session.token ? { 'x-qq-session': session.token } : {},
  }), { QQ_SESSION_SECRET: session.secret })
  if (res.status === 401) throw expired()
  if (!res.ok) throw invalid()
  const token = res.headers.get('set-cookie')?.match(/qqmusic_session=([^;]+)/)?.[1]
  if (token) session.token = token
  return res.json()
}

function labels(values) {
  return Array.isArray(values) ? values.filter(v => typeof v === 'string').map(clean).filter(Boolean).slice(0, 32) : []
}

function neteaseSong(s) {
  const album = s.al ?? s.album
  const artists = s.ar ?? s.artists
  const item = song(s.id, s.name, names(artists), album?.name, s.dt ?? s.duration, album?.picUrl)
  const id = value => /^[1-9]\d{0,19}$/.test(String(value)) ? String(value) : null
  const meta = {}
  for (const [key, value] of Object.entries({mark: s.mark, originCoverType: s.originCoverType,
    publishTime: s.publishTime, pop: s.pop})) {
    if (Number.isSafeInteger(value) && value >= 0) meta[key] = value
  }
  if (Array.isArray(s.alia)) meta.alia = labels(s.alia)
  if (id(album?.id)) meta.album_id = id(album.id)
  const ids = Array.isArray(artists) && artists.map(a => id(a?.id)).filter(Boolean)
  if (ids?.length) meta.artist_ids = ids.slice(0, 100)
  if (Object.keys(meta).length) item.metadata = meta
  return item
}

function qqSong(s) {
  const mid = s.album?.mid || s.albummid
  return song(s.mid || s.songmid || s.id || s.songid, s.title || s.songname || s.name,
    names(s.singer ?? s.singers ?? s.artist), s.album?.name || s.albumname || s.albumName, s.interval * 1000,
    mid && 'https://y.gtimg.cn/music/photo_new/T002R300x300M000' + mid + '.jpg')
}

function kugouSong(s) {
  const audio = s.audio_info ?? s.audioInfo
  const file = clean(s.filename || s.FileName || s.name).split(' - ')
  const duration = Number(s.Duration ?? s.duration ?? s.timelen ?? s.timelength ?? audio?.duration)
  const hash = clean(s.hash || s.FileHash || s.filehash || audio?.hash || s.base?.hash)
  return song(hash.toUpperCase() || s.album_audio_id || s.mixsongid || s.base?.album_audio_id,
    s.SongName || s.songname || s.song_name || s.audio_name || s.base?.audio_name || file.at(-1),
    names(s.authors ?? s.singers ?? s.singerinfo ?? s.SingerName ?? s.singername ?? s.singer_name ?? s.author_name) || (file.length > 1 ? file[0] : ''),
    s.AlbumName || s.album_name || s.albumname || s.albuminfo?.name || s.album_info?.album_name || s.base?.album_name,
    duration < 10000 ? duration * 1000 : duration, s.cover || s.AlbumImage || s.Image || s.album_info?.cover || audio?.cover)
}

function kugouList(data) {
  if (Array.isArray(data)) return data
  return array(data?.info ?? data?.lists ?? data?.list ?? data?.songs ?? data?.songlist ?? data?.song_list ?? data?.items ?? data?.data)
}

function kugouPage(data, normalize, offset, limit) {
  const rows = kugouList(data)
  // Some endpoints report the page length in count, even when more pages follow.
  const total = data.total ?? data.total_count ?? (data.count > limit ? data.count : null)
  return page(rows, normalize, offset, limit, total, rows.length === limit && (total == null || offset + limit < total))
}

function client(provider, session) {
  if (provider === 'qq') return (route, params) => qqRequest(session, route, params)
  if (provider === 'kugou') {
    const api = require('kugoumusicapi')
    const { getGuid, calculateMid, generateWebGLHash } = require('kugoumusicapi/util/util')
    if (!session.cookies.KUGOU_API_GUID) {
      const guid = getGuid()
      Object.assign(session.cookies, { KUGOU_API_GUID: guid, KUGOU_API_MID: calculateMid(guid),
        KUGOU_API_PLATFORM: 'lite', KUGOU_API_WEBGL: generateWebGLHash() })
    }
    return (action, params) => moduleCall(api, session, action, params, true)
  }
  return (action, params) => moduleCall(require('@neteasecloudmusicapienhanced/api'), session, action, params)
}

function source(provider, session, call = client(provider, session)) {
  const qq = provider === 'qq'
  const kg = provider === 'kugou'
  return {
    async start(channel) {
      if (kg && !session.cookies.dfid) await call('register_dev')
      const { data } = await call(qq ? '/login/qr/key' : 'login_qr_key', qq ? { channel } : {})
      const key = data?.unikey || data?.qrcode || data?.key
      if (!key) throw invalid()
      const result = await call(qq ? '/login/qr/create' : 'login_qr_create', { key, qrimg: true })
      const image = result.data?.qrimg || result.data?.base64
      if (!/^data:image\/(?:png|jpeg);base64,[a-zA-Z0-9+/]+=*$/.test(image)) throw invalid()
      return { key, image }
    },
    async check(key) {
      const result = await call(qq ? '/login/qr/check' : 'login_qr_check', { key })
      const state = kg ? ['expired', 'waiting', 'scanned', 'scanned', 'confirmed'][Number(result.data?.status)]
        : ['expired', 'waiting', 'scanned', 'confirmed'][Number(result.code) - 800]
      if (!state) throw invalid()
      return state
    },
    async profile(includeDetail = false) {
      const { data } = await call(kg ? 'user_detail' : qq ? '/login/status' : 'login_status')
      const p = kg ? data?.user_info ?? data?.userinfo ?? data?.profile ?? data : data?.profile
      if (!p) throw expired()
      const info = p.info ?? p
      const ids = kg ? [p.userid, p.user_id, p.id, p.uid, session.cookies.userid] : qq ?
        [p.str_musicid, info.str_musicid, p.musicid, info.musicid, p.uin, info.uin, p.id] : [p.userId]
      const id = ids.map(clean).find(value => value && value !== '0')
      if (!id) throw expired()
      const account = { id, name: clean(p.nickname || info.nickname || info.nick || p.nick_name || p.username || info.name) || id }
      if (provider !== 'netease') return account
      if (!/^[1-9]\d{0,19}$/.test(id)) throw expired()
      let detail
      if (includeDetail) {
        try { detail = await call('user_detail', { uid: id, timeout: 6000 }) }
        catch (error) { if (error.expired) throw error } // login_status also provides the basic profile
      }
      const extra = String(detail?.profile?.userId) === id ? detail : null
      const profile = { ...p, ...extra?.profile }
      account.name = clean(profile.nickname) || account.name
      const avatar = artwork(profile.avatarUrl)
      if (avatar && new URL(avatar).hostname.endsWith('.music.126.net')) account.avatar = avatar
      if (profile.signature) account.bio = clean(profile.signature)
      for (const [key, value] of Object.entries({ follows: profile.follows, fans: profile.followeds,
        level: extra?.level, listens: extra?.listenSongs })) {
        if (Number.isSafeInteger(value) && value >= 0) account[key] = value
      }
      return account
    },
    async playlists(offset) {
      const limit = 50
      if (qq) {
        const result = await call('/user/playlist', offset ? { favoriteOffset: offset } : {})
        const { items } = page(result.playlist, p => playlist(p.tid || p.dissid || p.id || p.dirId, p.dirName ?? p.name ?? p.dissname,
          p.songNum ?? p.songnum, p.dirName != null, p.bigpicUrl || p.picUrl || p.picurl || p.coverUrl, p.dirId ?? p.dirid), 0, limit)
        return { items, next: result.nextFavoriteOffset > offset ? result.nextFavoriteOffset : null }
      }
      if (kg) {
        const { data } = await call('user_playlist', { userid: session.account.id, page: offset / limit + 1, pagesize: limit })
        return kugouPage(data, p => Number(p.source) === 2 || p.musiclib_id != null || p.musicLibId != null ? null :
          playlist(p.global_collection_id || p.globalCollectionId || p.specialid || p.id, p.name || p.listname || p.specialname,
            p.song_count ?? p.count ?? p.m_count ?? p.total, !Number(p.type), p.pic || p.img || p.cover), offset, limit)
      }
      const result = await call('user_playlist', { uid: session.account.id, limit, offset })
      return page(result.playlist, p => {
        const owned = String(p.userId ?? p.creator?.userId) === session.account.id
        return { ...playlist(p.id, p.name, p.trackCount, owned, p.coverImgUrl),
          version: p.trackUpdateTime || p.updateTime ? [p.trackUpdateTime, p.updateTime, p.trackCount].join('-') : '',
          liked_list: owned && Number(p.specialType) === 5,
          editable: owned && Number(p.specialType) === 0 }
      },
        offset, limit, null, result.more)
    },
    async tracks(list, offset, snapshot = {}) {
      const limit = 50
      if (qq) {
        if (list.owned && list.dir != null) {
          const result = Number(list.dir) === 201 ? await call('/user/liked-songs', { offset, limit })
            : await call('/user/playlist-detail', { tid: list.id, dirid: list.dir, offset, limit })
          return page(result.songs, qqSong, offset, limit, result.total, result.more)
        }
        if (!snapshot.rows) {
          const result = await call('/getSongListDetail/' + encodeURIComponent(list.id))
          const detail = result.response?.cdlist?.[0]
          if (!detail?.dissname) throw new SourceError('这个 QQ 音乐歌单无法读取，可能已设为私密')
          snapshot.rows = array(detail.songlist).map(row => row && qqSong(row))
        }
        const rows = snapshot.rows
        return page(rows.slice(offset, offset + limit), item => item, offset, limit, rows.length)
      }
      if (kg) {
        const { data } = await call('playlist_track_all', { id: list.id, page: offset / limit + 1, pagesize: limit })
        return kugouPage(data, kugouSong, offset, limit)
      }
      if (!snapshot.ids) {
        const { playlist } = await call('playlist_detail', { id: list.id })
        snapshot.ids = array(playlist?.trackIds).map(row => String(row.id))
        snapshot.tags = labels(playlist.tags)
      }
      const ids = snapshot.ids.slice(offset, offset + limit)
      if (!ids.length) return { items: [], next: null, tags: snapshot.tags }
      const result = await call('song_detail', { ids: ids.join(',') })
      const byId = new Map(array(result.songs).filter(Boolean).map(row => [String(row.id), row]))
      return { ...page(ids.map(id => byId.get(id)), neteaseSong, offset, limit, snapshot.ids.length), tags: snapshot.tags }
    },
    async cupArtists(query, offset = 0) {
      const limit = 12
      const {result} = await call('cloudsearch', {keywords: query, type: 100, limit, offset, timeout: 8000})
      if (!result) throw invalid()
      const artists = new Map()
      const rows = array(result.artists ?? (result.artistCount === 0 ? [] : undefined))
      for (const a of rows) {
        const id = String(a?.id)
        const name = clean(a?.name)
        if (!/^[1-9]\d{0,19}$/.test(id) || !name || artists.has(id)) continue
        artists.set(id, {id, name, image: artwork(a.picUrl) || artwork(a.img1v1Url),
          aliases: labels(a.alias).slice(0, 3), count: Number.isSafeInteger(a.musicSize) ? a.musicSize : null})
      }
      const more = result.artistCount == null ? rows.length === limit : offset + rows.length < result.artistCount
      return {items: [...artists.values()].slice(0, limit), next: more && rows.length ? offset + rows.length : null}
    },
    async cupSongs(id) {
      const result = await call('artist_top_song', {id, timeout: 8000})
      const songs = []
      for (const row of array(result.songs)) {
        if (!row?.name || !/^[1-9]\d{0,19}$/.test(String(row.id))) continue
        const track = neteaseSong(row)
        if (track.title && track.metadata?.artist_ids?.includes(id)) songs.push(track)
      }
      return cupEntries(songs).slice(0, 32)
    },
    async wiki(id) {
      const data = wikiFields(await call('song_wiki_summary', { id, timeout: 6000 }))
      return { id, ...data }
    },
    async likes() {
      const { ids } = await call('likelist', { uid: session.account.id })
      return [...new Set(array(ids).map(String).filter(id => /^[1-9]\d{0,19}$/.test(id)))]
    },
    async songs(ids) {
      const result = await call('song_detail', { ids: ids.join(',') })
      const byId = new Map(array(result.songs).filter(Boolean).map(row => [String(row.id), row]))
      return ids.map(id => byId.get(id)).filter(Boolean).map(neteaseSong)
    },
    async feed(recent) {
      const { data } = recent ? await call('record_recent_song', { limit: 50 }) : await call('recommend_songs')
      const songs = recent ? array(data?.list).map(row => row?.data) : array(data?.dailySongs)
      return [...new Map(songs.filter(row => row?.id && row.name).map(row => [row.id, neteaseSong(row)])).values()].slice(0, 100)
    },
    async listened(id, seconds) {
      const result = await call('scrobble', { id, sourceid: 0, time: seconds })
      if (Number(result?.code) !== 200) throw invalid()
      return true
    },
    async playback(id, quality) {
      if (provider !== 'netease' || !session.account) throw expired()
      const level = quality === 'lossless' ? 'lossless' : quality === 'high' ? 'exhigh' : 'standard'
      const { data } = await call('song_url_v1', { id, level })
      const item = Array.isArray(data) && data.find(row => String(row?.id) === id)
      if (!item) throw new SourceError('网易云未返回这首歌的播放信息，请稍后重试')
      if ([301, 401].includes(Number(item.code))) throw expired()
      if (!item.url || Number(item.code) !== 200) throw new SourceError('当前网易云账号无此曲播放权限或歌曲已下架')
      let url
      const invalidUrl = () => new SourceError('网易云返回的播放地址无效，请稍后重试')
      try { url = new URL(item.url) } catch { throw invalidUrl() }
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.port ||
          !/^[\w-]+\.music\.126\.net$/.test(url.hostname)) throw invalidUrl()
      url.protocol = 'https:'
      const preview = typeof item.freeTrialInfo === 'object' && item.freeTrialInfo !== null
      const start = preview ? Number(item.freeTrialInfo.start) : 0
      const qualityName = new Map([['standard', '标准'], ['higher', '较高'], ['exhigh', '极高'], ['lossless', '无损']]).get(item.level)
      const lifetime = Number(item.expi ?? 600)
      if (!Number.isFinite(lifetime) || lifetime <= 0) throw new SourceError('网易云播放地址已失效，请重新播放')
      return { url: url.href, seconds: Math.min(lifetime, 1800), preview, quality: qualityName || '在线',
        lyricOffset: Number.isFinite(start) && start > 0 ? start : 0 }
    },
    async lyrics(id) {
      const result = await call('lyric', { id })
      const text = key => typeof result[key]?.lyric === 'string' ? result[key].lyric.replaceAll('\0', '').slice(0, 500000) : ''
      return { lrc: text('lrc'), tlyric: text('tlyric'), romalrc: text('romalrc') }
    },
    async change({ op, id, song, name }) {
      if (provider !== 'netease') throw invalid()
      async function write(action, params) {
        const result = await call(action, params)
        if (Number(result?.body?.code ?? result?.code) !== 200) throw new SourceError('网易云未确认修改，请刷新后重试')
        return result
      }
      if (op === 'create') {
        const result = await write('playlist_create', { name, privacy: 10 })
        const created = String(result.playlist?.id ?? result.id)
        if (!/^[1-9]\d{0,19}$/.test(created)) throw new SourceError('未收到新歌单编号，请刷新确认')
        return created
      }
      else if (op === 'subscribe' || op === 'unsubscribe') await write('playlist_subscribe', { id, t: op === 'subscribe' ? 1 : 2 })
      else if (op === 'like' || op === 'unlike') await write('like', { id: song, like: String(op === 'like') })
      else {
        const { playlist } = await call('playlist_detail', { id })
        if (String(playlist?.userId ?? playlist?.creator?.userId) !== session.account.id || Number(playlist?.specialType) !== 0) {
          throw new SourceError('只能修改自己创建的普通歌单')
        }
        if (op === 'delete') await write('playlist_delete', { id })
        else if (op === 'rename') await write('playlist_name_update', { id, name })
        else if (op === 'add' || op === 'remove') {
          await write('playlist_tracks', { pid: id, tracks: song, op: op === 'add' ? 'add' : 'del' })
        } else throw invalid()
      }
      return true
    },
    async search(keyword, offset) {
      const limit = qq ? 20 : 50
      if (qq) {
        const result = await call('/search', { keyword, type: 'song', limit, page: offset / limit + 1 })
        return page(result.items, qqSong, offset, limit, result.total, result.more)
      }
      if (kg) {
        const { data } = await call('search', { keywords: keyword, type: 'song', page: offset / limit + 1, pagesize: limit })
        return kugouPage(data, kugouSong, offset, limit)
      }
      const { result } = await call('cloudsearch', { keywords: keyword, type: 1, offset, limit })
      return page(result?.songs ?? (result?.songCount === 0 ? [] : undefined), neteaseSong, offset, limit, result?.songCount)
    },
  }
}

module.exports = { source, client, SourceError }
