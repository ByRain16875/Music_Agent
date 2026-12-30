const test = require('node:test')
const assert = require('node:assert/strict')
const { source } = require('./sources.cjs')
const { accountService } = require('./music-accounts.cjs')
const { streams } = require('./playback.cjs')

const account = { id: '99' }
const row = { id: 42, code: 200, url: 'http://m7.music.126.net/fixture?signature=private', level: 'standard' }
const params = { provider: 'netease', action: 'playback', id: '42', account: account.id, quality: 'high' }
const request = (ticket, headers = {}) => new Request('musicstream://netease/' + ticket, { headers })

test('the signed-in account can only request the original recording with its granted quality', async () => {
  let data = [row]
  const api = source('netease', { account }, async (action, options) => {
    assert.equal(action, 'song_url_v1')
    assert.deepEqual(options, { id: '42', level: 'exhigh' })
    return { data }
  })
  const play = () => api.playback('42', 'high')
  assert.deepEqual(await play(), { url: row.url.replace('http:', 'https:'), preview: false, quality: '标准', seconds: 600, lyricOffset: 0 })
  data = [{ ...row, freeTrialInfo: { start: 10, end: 40 } }]
  const trial = await play()
  assert.equal(trial.preview, true)
  assert.equal(trial.lyricOffset, 10)
  for (const override of [{ id: 41 }, { url: null }, { code: 403 }, { expi: 0 }, { url: 'file:///abc' },
    { url: 'https://m1.music.126.net.evil.com' }, { url: 'https://a@x.music.126.net/s' },
    { url: 'http://127.0.0.1/' }, { url: 'https://x.music.126.net:8090/a' }]) {
    data = [{ ...row, ...override }]
    await assert.rejects(play())
  }
})

test('stream tickets hide signed URLs, preserve byte ranges and are revoked on change or disconnect', async () => {
  let signal
  const playback = streams(async (url, options) => {
    assert.equal(url, row.url.replace('http:', 'https:'))
    assert.deepEqual(options.headers, { Range: 'bytes=2-4' })
    assert.equal(options.redirect, 'error')
    signal = options.signal
    return new Response('abc', { status: 206, headers: { 'Content-Range': 'bytes 2-4/10', 'Set-Cookie': 'private' } })
  })
  const store = new Map([['owner-netease', { account, cookies: { session: 'secret' } }]])
  const service = accountService({ read: key => store.get(key), remove: key => store.delete(key) },
    (provider, session) => source(provider, session, async () => {
      assert.equal(session.cookies.session, 'secret')
      return { data: [row] }
    }), playback)
  const send = extra => service('owner', { ...params, ...extra })
  await assert.rejects(service('other', params))
  await assert.rejects(send({ account: '98' }))
  await assert.rejects(send({ account: undefined }))
  await assert.rejects(send({ id: '42,43' }))
  const first = await send()
  assert.deepEqual(Object.keys(first).sort(), ['lyricOffset', 'preview', 'quality', 'ticket'])
  const result = await playback.handle(request(first.ticket, { Range: 'bytes=2-4', Cookie: 'bad' }))
  assert.equal(result.status, 206)
  assert.equal(result.headers.get('content-range'), 'bytes 2-4/10')
  assert.equal(result.headers.get('set-cookie'), null)
  assert.equal(result.headers.get('cache-control'), 'no-store')
  assert.equal(await result.text(), 'abc')
  const next = await send()
  assert.equal(signal.aborted, true)
  assert.equal((await playback.handle(request(first.ticket))).status, 404)
  await send({ action: 'release', ticket: first.ticket })
  assert.equal((await playback.handle(request(next.ticket, { Range: 'bad' }))).status, 416)
  await send({ action: 'disconnect' })
  assert.equal((await playback.handle(request(next.ticket))).status, 404)
  await assert.rejects(send())
})

test('a late reply cannot issue a ticket after a disconnect or timeout', async () => {
  for (const disconnect of [true, false]) {
    let finish
    const service = accountService({ read: () => ({ account }), remove() {} }, () => ({
      playback: () => new Promise(resolve => { finish = resolve }),
    }))
    const controller = new AbortController()
    const pending = service('owner', params, controller.signal)
    if (disconnect) await service('owner', { ...params, action: 'disconnect' })
    else controller.abort()
    finish({ ...row, seconds: 60 })
    await assert.rejects(pending)
  }
})
