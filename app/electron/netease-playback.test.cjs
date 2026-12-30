const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { playbackSetup } = require('./netease-playback.cjs')

const config = { deviceId: 'fixture-device', publicKey: 'public', sk: 'fixture', version: '1',
  nextUpdateTime: Date.now() + 3600000 }

function temporaryDirectory(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'netease-setup-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

test('simultaneous plays share setup and a new worker can reuse a fresh SDK configuration', async t => {
  const dir = temporaryDirectory(t)
  const register = t.mock.fn(async () => ({ ...config, extra: 'private' }))
  const setup = playbackSetup(dir, register)
  assert.deepEqual(await Promise.all([setup(), setup()]), [config.deviceId, config.deviceId])
  assert.equal(await playbackSetup(dir, register)(), config.deviceId)
  assert.equal(register.mock.callCount(), 1)
  assert.deepEqual(fs.readdirSync(dir), ['xeapi_public_key'])
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dir, 'xeapi_public_key'), 'utf8')), config)
})

test('broken, incomplete or stale configuration can be replaced after failed registration', async t => {
  const dir = temporaryDirectory(t)
  const file = path.join(dir, 'xeapi_public_key')
  for (const old of ['{', '{}', JSON.stringify({ ...config, nextUpdateTime: 1 })]) {
    fs.writeFileSync(file, old)
    let result = { ...config, sk: '' }
    const setup = playbackSetup(dir, async () => result)
    await assert.rejects(setup())
    assert.equal(fs.readFileSync(file, 'utf8'), old)
    result = config
    assert.equal(await setup(), config.deviceId)
    assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')), config)
  }
})

test('the library client prepares only playback, retries setup and preserves the QR session', async t => {
  // Set the SDK directory before either the library or our client captures os.tmpdir().
  const dir = temporaryDirectory(t)
  const env = process.env
  process.env = { ...env, TMP: dir, TEMP: dir, TMPDIR: dir }
  t.after(() => { process.env = env })
  assert.equal(os.tmpdir(), dir)
  t.mock.method(require('node:net').Socket.prototype, 'connect', () => { throw Error('network disabled') })
  const sdk = require('@neteasecloudmusicapienhanced/api')
  const keys = require('@neteasecloudmusicapienhanced/api/util/xeapiKey')
  const { source } = require('./sources.cjs')
  const session = { account: { id: '99' }, cookies: { MUSIC_U: 'fixture-login' } }
  const client = source('netease', session)
  const play = () => client.playback('42', 'high')
  const file = path.join(dir, 'xeapi_public_key')
  let offline = true
  const register = t.mock.method(keys, 'getXeapiPublicKey', async (_, deviceId) => {
    if (offline) throw Error('fixture-login')
    return { ...config, deviceId }
  })
  t.mock.method(sdk, 'user_playlist', async () => ({ body: { code: 200, playlist: [] } }))
  await client.playlists(0)
  assert.equal(register.mock.callCount(), 0)
  let response = { body: { code: 200, data: [{ id: 42, code: '200', url: 'https://mock.music.126.net/42' }] } }
  const playback = t.mock.method(sdk, 'song_url_v1', async () => response)
  await assert.rejects(play(), { message: '网易云播放初始化失败，请检查网络和本机存储后重试', expired: false })
  assert.equal(playback.mock.callCount(), 0)
  offline = false
  assert.equal((await play()).url, 'https://mock.music.126.net/42')
  const cached = JSON.parse(fs.readFileSync(file, 'utf8'))
  assert.ok(cached.deviceId)
  assert.deepEqual(cached, { ...config, deviceId: register.mock.calls[1].arguments[1] })
  const [options] = playback.mock.calls[0].arguments
  assert.deepEqual(options.cookie, { ...session.cookies, deviceId: cached.deviceId })
  assert.deepEqual(session.cookies, { MUSIC_U: 'fixture-login' })
  assert.equal(options.level, 'exhigh')
  response = { body: { code: '401' } }
  await assert.rejects(play(), { expired: true })
  response = { body: { code: 200, data: [] } }
  await assert.rejects(play(), /未返回这首歌的播放信息/)
  playback.mock.mockImplementation(async () => { throw { body: { code: 502, msg: 'fixture-login' } } })
  await assert.rejects(play(), { message: '网易云播放请求失败（502），请稍后重试', expired: false })
  assert.equal(register.mock.callCount(), 2)
})
