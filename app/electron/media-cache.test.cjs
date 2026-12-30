const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const path = require('node:path')
const os = require('node:os')
const { mediaCache } = require('./media-cache.cjs')
const { accountService } = require('./music-accounts.cjs')
const { source } = require('./sources.cjs')

async function setup(t) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'shengxian-test-'))
  t.after(() => fs.rm(root, {recursive: true, force: true}))
  const original = path.join(root, 'original.wav')
  const index = path.join(root, 'media', 'user.json')
  const unrelated = path.join(root, 'other.cache')
  const opened = []
  await fs.writeFile(original, 'test data')
  await fs.writeFile(unrelated, 'untouched')
  const run = mediaCache({
    app: {getPath: () => root, getApplicationNameForProtocol: () => ''},
    dialog: {showOpenDialog: async () => ({filePaths: [original]})},
    shell: {openExternal: url => opened.push(url)},
  }, root)
  const track = '1'.repeat(36)
  const call = (action, extra = {}, load) => run('user', {action, id: '27', track, ...extra}, load)
  const state = async () => JSON.parse(await fs.readFile(index, 'utf8'))
  return {run, call, state, index, original, unrelated, opened}
}

test('per-owner local grants, offline copy, clearing, and safe official links', async t => {
  const {run, call, original, unrelated, opened} = await setup(t)
  const info = await call('bind', {copy:true})
  assert.equal(info.capacity, 20)
  assert.equal(info.sources['27'].cached, true)
  assert.equal(info.sources['27'].file, undefined)
  await assert.rejects(run('someone', {action:'read', id:'27', file:original}))
  await fs.unlink(original)
  assert.equal((await call('read')).toString(), 'test data')
  assert.equal((await call('clear')).sources['27'].available, false)
  await assert.rejects(call('read'))
  assert.equal(await fs.readFile(unrelated,'utf8'), 'untouched')
  await assert.rejects(call('open', {id:'../other'}))
  await call('open')
  assert.deepEqual(opened, ['https://music.163.com/#/song?id=27'])
})

test('cleanup does not remove originals or files replaced by the user', async t => {
  const {call, state, original} = await setup(t)
  await call('bind', {copy:true})
  const file = (await state()).entries['audio-27'].file
  await fs.writeFile(file, 'different file')
  await call('clear')
  assert.equal(await fs.readFile(file, 'utf8'), 'different file')
  assert.equal((await call('read')).toString(), 'test data')
  await call('forget')
  assert.equal(await fs.readFile(original,'utf8'), 'test data')
  await assert.rejects(call('read'))
})

test('a pending file picker never blocks audio reads and a rebind invalidates decoded buffers', async t => {
  const {call, original} = await setup(t)
  const first = (await call('bind')).sources['27'].revision
  assert.ok(first)
  const root = path.dirname(original)
  let select
  const picker = new Promise(resolve => { select = resolve })
  const run = mediaCache({
    app: {getPath: () => root},
    dialog: {showOpenDialog: () => picker},
  }, root)
  const binding = run('user', {action:'bind', id:'27', track:'1'.repeat(36)})
  const data = await run('user', {action:'read', id:'27'})
  assert.equal(data.toString(), 'test data')
  select({filePaths:[original]})
  const updated = await binding
  assert.notEqual(updated.sources['27'].revision, first)
  assert.equal((await call('info')).sources['27'].revision, updated.sources['27'].revision)
})

test('cache hits, expiry and capacity eviction keep the most recently used item', async t => {
  const {call, state, index} = await setup(t)
  const load = async () => ({lrc:'sample'})
  await call('lyrics', {}, load)
  assert.deepEqual(await call('lyrics', {}, assert.fail), {lrc:'sample'})
  await call('bind', {copy:true})
  const data = await state()
  data.entries['lyrics-27'].used = Date.now() - 2 * 86400000
  await fs.writeFile(index, JSON.stringify(data))
  assert.equal((await call('configure', {days:1, capacity:1})).bytes, 9)
  await call('bind', {copy:true, id:'28'})
  const latest = await state()
  latest.entries['audio-27'].used -= 10000
  latest.capacity = 10 / 1024 ** 3
  await fs.writeFile(index, JSON.stringify(latest))
  const info = await call('info')
  assert.equal(info.sources['27'].cached, false)
  assert.equal(info.sources['28'].cached, true)
  await assert.rejects(call('configure', {days:0, capacity:0}))
})

test('NetEase edits require matching login, validated input and verified ownership', async () => {
  const calls = []
  const service = accountService({read: () => ({account: {id:'12'}})}, (p, s) =>
    source(p, s, async (action, args) => {
      calls.push({action, args})
      if (action === 'playlist_detail') return {playlist: {userId: args.id === '1' ? 12 : 34, specialType: 0}}
      if (action === 'playlist_create') return {code:200, playlist:{id:99}}
      return {code:200}
    }))
  const change = opts => service('owner', {provider:'netease', action:'change', account:'12', id:'1', ...opts})
  await assert.rejects(change({op:'delete', account:'13'}))
  await assert.rejects(change({op:'add', song:'1,2'}))
  await assert.rejects(change({op:'delete', id:'2'}))
  assert.deepEqual(calls.map(c => c.action), ['playlist_detail'])
  await change({op:'create', name:'private'})
  assert.equal(calls.at(-1).args.privacy, 10)
  await change({op:'remove', song:'82'})
  assert.deepEqual(calls.at(-1), {action:'playlist_tracks', args:{pid:'1', tracks:'82', op:'del'}})
  await change({op:'unlike', song:'82'})
  assert.equal(calls.at(-1).args.like, 'false')
})
