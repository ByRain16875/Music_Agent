const fs = require('node:fs/promises')
const path = require('node:path')
const { randomUUID } = require('node:crypto')
const { SourceError } = require('./sources.cjs')

const GB = 1024 ** 3
const day = 86400000
const formats = ['mp3', 'flac', 'wav', 'm4a', 'ogg', 'opus', 'aac']
const valid = id => typeof id === 'string' && /^[1-9]\d{0,19}$/.test(id)
const missing = () => new SourceError('未关联音频或文件已移动，请重新选择本地文件')

// Only files created with exclusive access and still matching the private index
// may be removed. A selected source file is never a cache entry.
async function identity(file) {
  const stat = await fs.lstat(file, { bigint: true })
  if (!stat.isFile() || stat.isSymbolicLink()) throw missing()
  return { bytes: Number(stat.size), fingerprint: [stat.dev, stat.ino, stat.size, stat.mtimeNs].join('-') }
}
async function matches(item) {
  try { return (await identity(item.file)).fingerprint === item.fingerprint }
  catch { return false }
}

function mediaCache({ app, dialog, shell }, defaultRoot = 'D:\\MA_cache') {
  const locks = new Map()
  const miss = Symbol('not cached')
  const base = path.join(app.getPath('userData'), 'media')
  async function handle(owner, { action, id, track, copy, capacity, days }, lines, selection) {
    if (action !== 'info' && action !== 'choose' && action !== 'configure' && action !== 'clear' && !valid(id)) {
      throw new SourceError('无效的网易云歌曲编号')
    }
    if (action === 'open' || action === 'web') {
      const web = 'https://music.163.com/#/song?id=' + id
      if (action === 'open' && process.platform === 'win32' && app.getApplicationNameForProtocol('orpheus://')) {
        try { await shell.openExternal('orpheus://song/' + id); return 'client' } catch { /* web fallback */ }
      }
      await shell.openExternal(web)
      return 'web'
    }
    const index = path.join(base, owner + '.json')
    let state
    try { state = JSON.parse(await fs.readFile(index, 'utf8')) }
    catch (error) {
      if (error.code !== 'ENOENT') throw new SourceError('无法读取本机媒体索引，已暂停缓存操作')
      state = { root: defaultRoot, capacity: 20, days: 30, sources: {}, entries: {} }
    }
    const save = async () => {
      await fs.mkdir(base, { recursive: true, mode: 0o700 })
      const temp = index + '.' + randomUUID()
      await fs.writeFile(temp, JSON.stringify(state), { mode: 0o600, flag: 'wx' })
      await fs.rename(temp, index)
    }
    const remove = async key => {
      const item = state.entries[key]
      if (!item) return
      if (await matches(item)) await fs.unlink(item.file)
      delete state.entries[key]
    }
    const now = Date.now()
    const size = () => Object.values(state.entries).reduce((sum, item) => sum + item.bytes, 0)
    async function clean(clear = false) {
      let total = size()
      const sorted = Object.entries(state.entries).sort((a, b) => a[1].used - b[1].used)
      for (const [key, item] of sorted) {
        if (clear || total > state.capacity * GB || now - item.used >= state.days * day ||
            (key.startsWith('lyrics-') && now - item.created >= 30 * day) || !(await matches(item))) {
          await remove(key)
          total -= item.bytes
        }
      }
    }
    async function put(key, bytes) {
      const dir = path.join(state.root, 'ShengXian', owner)
      await fs.mkdir(dir, { recursive: true, mode: 0o700 })
      const file = path.join(await fs.realpath(dir), randomUUID() + '.cache')
      await fs.writeFile(file, bytes, { flag: 'wx', mode: 0o600 })
      const meta = await identity(file)
      await remove(key)
      state.entries[key] = { file, ...meta, used: now, created: now }
      await clean()
    }
    const audioKey = 'audio-' + id
    const lyricKey = 'lyrics-' + id
    if (action === 'read' || action === 'lyrics') {
      const key = action === 'read' ? audioKey : lyricKey
      const item = state.entries[key]
      if (item && now - item.used < state.days * day &&
          (action === 'read' || now - item.created < 30 * day) && await matches(item)) {
        const bytes = await fs.readFile(item.file)
        item.used = now
        await save()
        return action === 'read' ? bytes : JSON.parse(bytes.toString())
      }
      if (action === 'lyrics') {
        if (!lines) return miss
        try { await put(key, JSON.stringify(lines)); await save() } catch { /* uncached text remains usable */ }
        return lines
      }
      const source = state.sources[id]
      if (!source || !(await matches(source))) throw missing()
      return fs.readFile(source.file)
    }
    if (action === 'bind') {
      if (typeof track !== 'string' || !/^[0-9a-f-]{36}$/i.test(track)) throw missing()
      const file = selection
      const format = path.extname(file).slice(1).toLowerCase()
      const meta = await identity(file)
      if (!formats.includes(format) || !meta.bytes || meta.bytes > GB / 8) {
        throw new SourceError('请选择 128 MB 以内的非加密音频文件')
      }
      if (copy === true) await put(audioKey, await fs.readFile(file))
      else await remove(audioKey)
      state.sources[id] = { file, track, format, revision: randomUUID(), ...meta }
    } else if (action === 'forget') {
      delete state.sources[id]
      await remove(audioKey)
      await remove(lyricKey)
    } else if (action === 'choose') {
      state.root = selection
    } else if (action === 'configure') {
      if (!Number.isInteger(capacity) || capacity < 1 || capacity > 500 ||
          !Number.isInteger(days) || days < 1 || days > 365) throw new SourceError('容量或保留天数超出范围')
      Object.assign(state, { capacity, days })
    } else if (!['info', 'clear'].includes(action)) throw new SourceError('不支持此媒体操作')
    await clean(action === 'clear')
    await save()
    const sources = {}
    for (const [key, source] of Object.entries(state.sources)) {
      const cached = !!state.entries['audio-' + key]
      sources[key] = { track: source.track, format: source.format, revision: source.revision,
        cached, available: cached || await matches(source) }
    }
    return { sources, bytes: size(), root: state.root, capacity: state.capacity, days: state.days }
  }
  async function locked(owner, params, lines, selection) {
    const previous = locks.get(owner) || Promise.resolve()
    const task = previous.catch(() => {}).then(() => handle(owner, params, lines, selection))
    locks.set(owner, task)
    try { return await task }
    catch (error) {
      if (error instanceof SourceError) throw error
      throw new SourceError('媒体操作失败，请检查文件、缓存目录权限和剩余空间')
    } finally { if (locks.get(owner) === task) locks.delete(owner) }
  }
  return async (owner, params, loadLyrics) => {
    // Do not stall playback while the user is browsing files. Never take a path from IPC.
    if (params.action === 'bind' || params.action === 'choose') {
      if (params.action === 'bind' && !valid(params.id)) throw new SourceError('无效的网易云歌曲编号')
      const result = await dialog.showOpenDialog(params.action === 'bind' ? {
        title: params.copy === true ? '选择允许离线复制的音频' : '选择有权播放的本地音频',
        filters: [{ name: '音频', extensions: formats }], properties: ['openFile'],
      } : { title: '选择新缓存的存放位置', properties: ['openDirectory', 'createDirectory'] })
      if (result.canceled || !result.filePaths.length) return null
      return locked(owner, params, undefined, result.filePaths[0])
    }
    const value = await locked(owner, params)
    if (value !== miss) return value
    // Network latency must not hold up audio reads, seeks or preloading.
    const lines = await loadLyrics()
    return locked(owner, params, lines)
  }
}
module.exports = { mediaCache, valid }
