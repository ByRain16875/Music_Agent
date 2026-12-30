const { randomBytes, randomUUID } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')
const { source, SourceError } = require('./sources.cjs')

const { streams } = require('./playback.cjs')
const { mediaCache, valid } = require('./media-cache.cjs')

function sessionStore(directory, safeStorage) {
  const file = key => path.join(directory, key + '.bin')
  const memory = new Map()
  function encrypted() {
    return safeStorage.isEncryptionAvailable() &&
      (process.platform !== 'linux' || safeStorage.getSelectedStorageBackend() !== 'basic_text')
  }
  return {
    read(key) {
      if (memory.has(key)) return memory.get(key)
      if (!fs.existsSync(file(key))) return null
      try {
        const data = JSON.parse(safeStorage.decryptString(fs.readFileSync(file(key))))
        if (data.key === key) return data.session
      } catch { /* A different OS login cannot open this session. */ }
      throw new SourceError(key.startsWith('binding-') ? '无法读取账号绑定密钥，请检查系统用户及加密存储' : '无法读取本机授权，请断开后重新扫码')
    },
    write(key, session) {
      if (!encrypted()) {
        this.remove(key)
        memory.set(key, session)
        return false
      }
      fs.mkdirSync(directory, { recursive: true, mode: 0o700 })
      const temp = file(key) + '.' + randomUUID()
      try {
        fs.writeFileSync(temp, safeStorage.encryptString(JSON.stringify({ key, session })), { mode: 0o600 })
        fs.renameSync(temp, file(key))
        memory.delete(key)
      } finally {
        fs.rmSync(temp, { force: true })
      }
      return true
    },
    remove(key) {
      memory.delete(key)
      fs.rmSync(file(key), { force: true })
    },
  }
}

function accountService(store, createSource = source, playback = streams()) {
  const pending = new Map()
  const snapshots = new Map()
  return async (owner, { provider, action, channel, attempt, list, offset = 0, query, account, op, id, song, name, quality, ticket, ids, seconds }, signal) => {
    if (!['netease', 'qq', 'kugou'].includes(provider) || !Number.isSafeInteger(offset) || offset < 0) {
      throw new SourceError('不支持的音乐平台或页码')
    }
    const key = owner + '-' + provider
    if (provider === 'netease' && action === 'release' && typeof ticket === 'string') {
      playback.revoke(key, ticket)
      return null
    }
    if (action === 'disconnect') {
      playback.revoke(key)
      pending.delete(key)
      snapshots.delete(key)
      store.remove(key)
      return null
    }
    if (action === 'start') {
      const login = { session: { cookies: {} }, attempt: randomUUID(), expires: Date.now() + 180000 }
      pending.set(key, login)
      const clear = () => { if (pending.get(key) === login) pending.delete(key) }
      setTimeout(clear, 180000).unref()
      try {
        const qr = await createSource(provider, login.session).start(channel === 'wechat' ? 'wechat' : 'qq')
        signal?.throwIfAborted()
        login.key = qr.key
        return { image: qr.image, attempt: login.attempt }
      } catch (error) {
        clear()
        throw error
      }
    }
    if (action === 'check' || action === 'cancel') {
      const login = pending.get(key)
      if (!login || !login.key || login.attempt !== attempt) return { state: 'expired' }
      if (action === 'cancel' || login.expires < Date.now()) {
        pending.delete(key)
        return { state: 'expired' }
      }
      const api = createSource(provider, login.session)
      const state = await api.check(login.key)
      if (pending.get(key) !== login || signal?.aborted) return { state: 'expired' }
      if (state === 'expired' && pending.get(key) === login) pending.delete(key)
      if (state !== 'confirmed') return { state }
      login.session.account = await api.profile(true)
      if (pending.get(key) !== login || signal?.aborted || login.expires < Date.now()) return { state: 'expired' }
      pending.delete(key)
      snapshots.delete(key)
      const saved = store.write(key, login.session)
      playback.revoke(key)
      return { state, account: login.session.account, saved }
    }
    const session = store.read(key)
    if (action === 'savedAccount') return session?.account ?? null
    if (action === 'status') {
      if (!session) return null
      const account = await createSource(provider, session).profile(true)
      if (account.id !== session.account.id) throw new SourceError('账号已切换，请重新扫码', true)
      return account
    }
    if (action === 'search' && typeof query === 'string' && query.trim() && query.length <= 120) {
      return createSource(provider, session ?? { cookies: {} }).search(query.trim(), offset)
    }
    if (provider === 'netease' && action === 'lyrics' && valid(id)) {
      return createSource(provider, session ?? { cookies: {} }).lyrics(id)
    }
    if (!session) throw new SourceError('请先连接平台账号')
    const api = createSource(provider, session)
    if (account != null && account !== session.account.id) throw new SourceError('音乐平台账号已切换，请刷新')
    if (provider === 'netease' && account === session.account.id) {
      if (action === 'cupArtists' && typeof query === 'string' && query.trim() && query.length <= 120) {
        return api.cupArtists(query.trim(), offset)
      }
      if (action === 'cupSongs' && valid(id)) return api.cupSongs(id)
      if (action === 'likes') return api.likes()
      if (action === 'wiki' && valid(id)) return api.wiki(id)
      if (action === 'recent' || action === 'daily') return api.feed(action === 'recent')
      if (action === 'songs' && Array.isArray(ids) && ids.length && ids.length <= 50 && ids.every(valid)) {
        return api.songs(ids)
      }
      if (action === 'listened' && valid(id) && Number.isSafeInteger(seconds) && seconds > 0 && seconds <= 86400) {
        return api.listened(id, seconds)
      }
    }
    if (provider === 'netease' && action === 'playback') {
      if (account !== session.account.id || !valid(id)) throw new SourceError('无效的网易云播放请求')
      return playback.open(key, () => api.playback(id, quality), signal)
    }
    if (provider === 'netease' && action === 'change') {
      if (account !== session.account.id || !['create','rename','delete','add','remove','subscribe','unsubscribe','like','unlike'].includes(op) ||
          (!['create','like','unlike'].includes(op) && !valid(id)) ||
          ((['add','remove','like','unlike'].includes(op) || song != null) && !valid(song)) ||
          (['create','rename'].includes(op) && (typeof name !== 'string' || !name.trim() || name.length > 40))) {
        throw new SourceError('无效的网易云编辑请求')
      }
      snapshots.delete(key)
      return api.change({ op, id, song, name })
    }
    if (action === 'playlists') return api.playlists(offset)
    if (action === 'tracks' && typeof list?.id === 'string' && /^[a-zA-Z0-9_-]{1,128}$/.test(list.id) &&
        (list.dir == null || Number.isSafeInteger(list.dir))) {
      let snapshot = snapshots.get(key)
      if (!offset || snapshot?.id !== list.id) {
        snapshot = { id: list.id }
        snapshots.set(key, snapshot)
        setTimeout(() => { if (snapshots.get(key) === snapshot) snapshots.delete(key) }, 300000).unref()
      }
      return api.tracks({ id: list.id, owned: list.owned === true, dir: list.dir }, offset, snapshot)
    }
    throw new SourceError('不支持的音乐平台请求')
  }
}

// Only use known error codes. Response bodies can include private profile data.
function bindingError(response) {
  if (response.status === 503) {
    switch (response.headers.get('X-Music-Database-Error')) {
      case 'config': return '本机 API 未配置 DATABASE_URL，请检查项目根目录的 .env'
      case 'connection': return '无法连接 PostgreSQL，请启动数据库并检查 DATABASE_URL，然后重试'
      case 'schema': return '数据库缺少表或字段，请确认目标库并运行 api/migration/init_db.py'
      case 'query': return '用户数据库操作失败，请检查数据库权限及服务日志'
      default: return '本机服务暂不可用（503），请检查 PostgreSQL 和 API 日志'
    }
  }
  if (response.status === 422) return '网易云账号资料格式异常，请刷新后重试'
  if (response.status === 409) return '本机账号绑定冲突，请重新登录'
  return `无法绑定网易云账号（HTTP ${response.status}），请检查本机 API`
}

function registerMusicAccounts(electron, fetchMedia) {
  const { app, safeStorage, ipcMain } = electron
  const media = mediaCache(electron)
  const { desktopSource } = require('./platform-worker.cjs')
  const store = sessionStore(path.join(app.getPath('userData'), 'music-accounts'), safeStorage)
  const playback = streams(fetchMedia)
  electron.protocol.handle('musicstream', playback.handle)
  const service = accountService(store, desktopSource, playback)
  const api = (process.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
  if (!['localhost', '127.0.0.1', '[::1]'].includes(new URL(api).hostname)) {
    throw new Error('账号绑定仅支持本机 API')
  }
  const trusted = new URL(process.env.VITE_DEV_SERVER_URL || 'musicapp://desktop/index.html')
  function verifyFrame(event) {
    const frame = event.senderFrame
    const url = new URL(frame.url)
    if (frame !== event.sender.mainFrame || url.protocol !== trusted.protocol || url.host !== trusted.host) {
      throw new SourceError('桌面请求来源无效')
    }
  }
  // QR login is the only entry point. The renderer never selects the owner or the NetEase UID.
  function sendProfile({ id, name, bio, avatar }, key, update = false) {
    return fetch(api + '/api/auth/netease' + (update ? '/profile' : ''), {
      method: update ? 'PUT' : 'POST',
      headers: { Authorization: 'Bearer ' + key, 'X-Music-Desktop': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ id, name, bio, avatar }), redirect: 'error', signal: AbortSignal.timeout(8000),
    })
  }

  function saveAccount(account) {
    const session = store.read('desktop-netease')
    if (session?.account.id === account.id && JSON.stringify(session.account) !== JSON.stringify(account)) {
      store.write('desktop-netease', { ...session, account })
    }
  }

  let active
  let generation = 0
  async function signOut() {
    generation++
    const previous = active
    active = undefined
    await service('desktop', { provider: 'netease', action: 'disconnect' })
    if (previous) await fetch(api + '/api/auth/logout', { method: 'POST',
      headers: { Authorization: 'Bearer ' + previous.token }, redirect: 'error',
      signal: AbortSignal.timeout(4000) }).catch(() => {})
  }
  ipcMain.handle('music:workspace', async (event, action, attempt) => {
    try {
      verifyFrame(event)
      if (action === 'logout') { await signOut(); return { state: 'signedOut' } }
      const version = generation
      const auth = action => service('desktop', { provider: 'netease', action, attempt })
      let account, offline = false
      if (action === 'restore') {
        const saved = await auth('savedAccount')
        if (!saved) return { state: 'signedOut' }
        try { account = await auth('status') }
        catch (error) {
          if (error.expired) { await signOut(); return { state: 'signedOut' } }
          account = saved
          offline = true
        }
      } else {
        if (active || !['start', 'check', 'cancel'].includes(action)) throw new SourceError('登录操作无效')
        const result = await auth(action)
        if (action !== 'check' || result.state !== 'confirmed') return result
        account = result.account
      }
      if (!valid(account?.id) || generation !== version) throw new SourceError('请重新扫码登录')
      const binding = 'binding-' + account.id
      let key = store.read(binding)
      if (!key) {
        key = randomBytes(32).toString('hex')
        store.write(binding, key)
      }
      const response = await sendProfile(account, key).catch(() => {
        throw new SourceError('无法连接本机 API，请确认后端已启动并检查服务地址')
      })
      const id = account.id
      if (!response.ok) throw new SourceError(bindingError(response))
      const { owner, token } = await response.json()
      if (generation !== version || !owner || !token) throw new SourceError('登录已取消')
      saveAccount(account)
      active = { owner, token, uid: id, account }
      return { state: 'confirmed', account, owner, token, offline }
    } catch (e) {
      if (e.expired) await signOut()
      return { error: e instanceof SourceError ? e.message : '登录失败，请检查本机服务和网络' }
    }
  })
  ipcMain.handle('music:account', async (event, token, params) => {
    let timer
    try {
      verifyFrame(event)
      if (!active || token !== active.token) return { expired: true }
      const login = active
      // Derive ownership from a live API session. Never accept a user ID from renderer IPC.
      const response = await fetch(api + '/api/profile', {
        headers: { Authorization: 'Bearer ' + token }, redirect: 'error', signal: AbortSignal.timeout(6000),
      })
      if (response.status === 401) return { expired: true }
      if (!response.ok) throw new SourceError('无法验证账号，请检查本机服务')
      const { id, netease_id } = await response.json()
      if (active !== login || id !== login.owner || netease_id !== login.uid) return { expired: true }
      const netease = params?.provider === 'netease'
      if (netease && ['start', 'check', 'cancel', 'disconnect'].includes(params.action)) {
        throw new SourceError('请在个人资料页切换网易云账号')
      }
      if (typeof id !== 'string' || !/^[0-9a-f-]{36}$/i.test(id)) throw new SourceError('账号绑定无效')
      if (params?.provider === 'netease' && params.action === 'media') {
        const data = await media(id, params.request, () => Promise.race([
          service('desktop', { provider: 'netease', action: 'lyrics', id: params.request.id }),
          new Promise((_, reject) => { timer = setTimeout(() => reject(new SourceError('歌词请求超时')), 10000) }),
        ]))
        return { data }
      }
      const controller = new AbortController()
      const data = await Promise.race([service(netease ? 'desktop' : id, params, controller.signal), new Promise((_, reject) => {
        timer = setTimeout(() => {
          controller.abort()
          reject(new SourceError('平台请求超时，请重试'))
        }, 25000)
      })])
      if (active === login && netease && params.action === 'status' && data?.id === login.uid &&
          JSON.stringify(login.account) !== JSON.stringify(data)) {
        const key = store.read('binding-' + login.uid)
        if (!key || !(await sendProfile(data, key, true)).ok) throw new SourceError('本机资料同步失败，请重试')
        if (active !== login) return { expired: true }
        saveAccount(data)
        login.account = data
      }
      return active === login ? { data } : { expired: true }
    } catch (error) {
      // Never serialize a library error (request URLs, credentials or cookies) into IPC.
      return { platformExpired: error instanceof SourceError && error.expired,
        error: error instanceof SourceError ? error.message : '连接音乐平台失败，请检查网络并重试' }
    } finally {
      clearTimeout(timer)
    }
  })
}

module.exports = { registerMusicAccounts, accountService, sessionStore, bindingError }
