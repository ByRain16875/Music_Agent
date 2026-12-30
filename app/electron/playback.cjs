const { randomUUID } = require('node:crypto')
const { SourceError } = require('./sources.cjs')

const scheme = {
  scheme: 'musicstream',
  privileges: { standard: true, secure: true, stream: true },
}

// Only opaque URLs leave the main process. Each account has one current request,
// including while the platform is deciding whether playback is permitted.
function streams(fetchMedia = fetch) {
  const owners = new Map()
  const tickets = new Map()
  function revoke(key, ticket) {
    const entry = owners.get(key)
    if (!entry || (ticket !== undefined && ticket !== entry.ticket)) return
    owners.delete(key)
    tickets.delete(entry.ticket)
    clearTimeout(entry.timer)
    entry.controller.abort()
  }

  async function open(key, resolve, signal) {
    revoke(key)
    const entry = { ticket: randomUUID(), controller: new AbortController() }
    owners.set(key, entry)
    try {
      const media = await resolve()
      signal?.throwIfAborted()
      if (owners.get(key) !== entry) throw new SourceError('播放请求已取消')
      entry.url = media.url
      entry.timer = setTimeout(() => revoke(key, entry.ticket), media.seconds * 1000)
      entry.timer.unref()
      tickets.set(entry.ticket, entry)
      return { ticket: entry.ticket, preview: media.preview, quality: media.quality, lyricOffset: media.lyricOffset }
    } catch (e) {
      revoke(key, entry.ticket)
      throw e
    }
  }

  async function handle(request) {
    const url = new URL(request.url)
    const entry = tickets.get(url.pathname.slice(1))
    if (!entry || url.host !== 'netease' || request.method !== 'GET') return new Response(null, { status: 404 })
    const range = request.headers.get('range')
    if (range && !/^bytes=\d+-\d*$/.test(range)) return new Response(null, { status: 416 })
    try {
      // Forward only byte ranges. No desktop headers, cookies, redirects or disk cache.
      const response = await fetchMedia(entry.url, {
        signal: AbortSignal.any([request.signal, entry.controller.signal]),
        headers: range ? { Range: range } : {}, redirect: 'error', cache: 'no-store', credentials: 'omit',
      })
      if (![200, 206].includes(response.status) || entry.controller.signal.aborted) {
        await response.body?.cancel()
        return new Response(null, { status: 403 })
      }
      const headers = new Headers({ 'Cache-Control': 'no-store' })
      for (const name of ['content-type', 'content-length', 'content-range', 'accept-ranges']) {
        const value = response.headers.get(name)
        if (value) headers.set(name, value)
      }
      return new Response(response.body, { status: response.status, headers })
    } catch { return new Response(null, { status: 502 }) }
  }
  return { open, revoke, handle }
}

module.exports = { scheme, streams }
