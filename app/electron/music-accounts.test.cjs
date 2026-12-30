const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { accountService, sessionStore, bindingError } = require('./music-accounts.cjs')
const { source } = require('./sources.cjs')

test('binding errors distinguish an offline database from missing migrations', () => {
  const error = code => bindingError(new Response('private', {
    status: 503, headers: { 'X-Music-Database-Error': code },
  }))
  assert.match(error('connection'), /启动数据库/)
  assert.match(error('config'), /DATABASE_URL/)
  assert.match(error('schema'), /init_db\.py/)
  assert.doesNotMatch(error('unknown'), /012|private|init_db/)
  assert.match(bindingError(new Response(null, { status: 422 })), /资料格式/)
})

test('NetEase keeps version evidence, order and track duplicates separate from playlist tags', async () => {
  const requested = []
  const api = source('netease', {}, async (action, params) => {
    requested.push(action)
    if (action === 'playlist_detail') {
      assert.equal(params.id, '10')
      return {playlist: {tags: ['怀旧'], trackIds: [{id: 2}, {id: 1}, {id: 2}]}}
    }
    return {songs: [{id: 1, name: 'Same'}, {id: 2, name: 'Same', mark: 131072, originCoverType: 2,
      ar: [{id: 51, name: 'A'}], al: {id: 90}, alia: ['Live'], pop: 100, publishTime: 999}]}
  })
  const page = await api.tracks({id: '10'}, 0)
  assert.deepEqual(requested, ['playlist_detail', 'song_detail'])
  assert.deepEqual(page.tags, ['怀旧'])
  assert.deepEqual(page.items.map(s => s.external_id), ['2', '1', '2'])
  assert.equal(page.items[1].metadata, undefined)
  assert.deepEqual(page.items[0].metadata, {mark: 131072, originCoverType: 2, artist_ids: ['51'],
    album_id: '90', alia: ['Live'], pop: 100, publishTime: 999})
})

test('wiki ignores playlist recommendations and only reads the selected song block', async () => {
  const entry = (title, text) => ({uiElement: {mainTitle: {title}, textLinks: [{text}]}})
  const api = source('netease', {}, async (action, params) => {
    assert.equal(action, 'song_wiki_summary')
    assert.equal(params.id, '21')
    return {data: {blocks: [
      {showType: 'SONG_PLAY_ABOUT_TAB_SONG_BASIC', creatives: [entry('语种', '粤语'), entry('情绪', '欢快'),
        {uiElement: {mainTitle: {title: '曲风'}}, resources: [entry('摇滚')]}]},
      {showType: 'PLAYLIST_MULTI_THREE_GRID', creatives: [entry('语种', '英语'), entry('曲风', '爵士')]},
    ]}}
  })
  assert.deepEqual(await api.wiki('21'), {id: '21', language: '粤语', genres: ['摇滚'], mood: ['欢快']})
})

for (const [provider, profile, code, name] of [
  ['netease', { profile: { userId: 9, nickname: 'Cloud' } }, 803, 'Cloud'],
  ['qq', { profile: { musicid: '0', info: { str_musicid: '9', nick: 'QQ' } } }, 803, 'QQ'],
  ['kugou', { user_info: { userid: 9, nickname: 'KG' } }, 4, 'KG'],
]) {
  test(provider + ' QR confirmation exposes only the account, isolated by owner and provider', async t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'music-session-'))
    t.after(() => fs.rmdirSync(dir))
    const store = sessionStore(dir, { isEncryptionAvailable: () => false })
    const mock = async (action, params) => {
      if (action === 'register_dev') return {}
      if (action.endsWith('key')) return { data: { unikey: 'private' } }
      if (action.endsWith('create')) {
        assert.equal(params.key, 'private')
        return { data: { qrimg: 'data:image/jpeg;base64,YQ==' } }
      }
      if (action.endsWith('check')) return { code, data: { status: code, token: 'secret' } }
      return { data: profile }
    }
    const service = accountService(store, (p, session) => source(p, session, mock))
    const request = (action, extra) => service('owner', { provider, action, ...extra })
    const login = await request('start')
    assert.deepEqual(Object.keys(login).sort(), ['attempt', 'image'])
    const result = await request('check', login)
    const account = { id: '9', name }
    assert.deepEqual(result, { state: 'confirmed', saved: false, account })
    assert.deepEqual(await request('status'), account)
    assert.equal(await service('other', { provider, action: 'status' }), null)
    assert.equal(await service('owner', { provider: provider === 'qq' ? 'kugou' : 'qq', action: 'status' }), null)
    assert.deepEqual(await request('check', login), { state: 'expired' })
    await request('disconnect')
    assert.equal(await request('status'), null)
  })
}

test('in-flight confirmation cannot restore a cancelled, superseded or timed-out session', async () => {
  const store = new Map()
  let finish
  const service = accountService({ read: key => store.get(key), write: (key, value) => store.set(key, value) }, () => ({
    start: async () => ({ key: 'a', image: 'qr' }),
    check: () => new Promise(resolve => { finish = resolve }),
    profile: async () => ({ id: '1', name: 'test' }),
  }))
  const send = (action, extra, signal) => service('owner', { provider: 'qq', action, ...extra }, signal)
  for (const action of ['cancel', 'start', 'timeout']) {
    const login = await send('start')
    const controller = new AbortController()
    const poll = send('check', login, controller.signal)
    if (action === 'timeout') controller.abort()
    else await send(action, login)
    finish('confirmed')
    assert.deepEqual(await poll, { state: 'expired' })
    assert.equal(store.size, 0)
  }
})

test('encrypted store survives restart and retains the old login if encryption fails', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'music-accounts-'))
  t.after(() => fs.rmdirSync(dir))
  const storage = { isEncryptionAvailable: () => true, getSelectedStorageBackend: () => 'test',
    encryptString: text => Buffer.from(text), decryptString: data => data.toString() }
  const store = sessionStore(dir, storage)
  assert.equal(store.write('a', { id: 1 }), true)
  storage.encryptString = () => { throw new Error('failed') }
  assert.throws(() => store.write('a', { id: 2 }))
  assert.deepEqual(sessionStore(dir, storage).read('a'), { id: 1 })
  store.remove('a')
  assert.equal(store.read('a'), null)
})

test('NetEase keeps original offsets and order if a song is missing', async () => {
  let requests = 0
  const api = source('netease', {}, async (action, params) => {
    if (action === 'playlist_detail') {
      requests++
      return { playlist: { trackIds: Array.from({ length: 51 }, (_, id) => ({ id })) } }
    }
    assert.equal(action, 'song_detail')
    return { songs: params.ids.split(',').filter(id => id !== '5').reverse().map(id =>
      ({ id, name: 'T', ar: [{ name: 'A' }], dt: 3000, al: { name: 'Album', picUrl: 'http://p1.music.126.net/a?key=123' } })) }
  })
  const snapshot = {}
  const page = await api.tracks({ id: '123' }, 0, snapshot)
  assert.equal(page.next, 50)
  assert.equal(page.items.length, 49)
  assert.deepEqual(page.items[5], { external_id: '6', title: 'T', artist: 'A', album: 'Album',
    duration_ms: 3000, cover_url: 'https://p1.music.126.net/a' })
  assert.equal((await api.tracks({ id: '123' }, page.next, snapshot)).next, null)
  assert.equal(requests, 1)
})

test('QQ own, liked and collected playlists use distinct routes even with the same directory number', async () => {
  const calls = []
  const api = source('qq', {}, async (route, params) => {
    calls.push([route, params])
    if (route === '/user/playlist') return { playlist: [
      { tid: 10, dirId: 201, dirName: 'Liked' }, { tid: 11, dirId: 1, dirName: 'Mine' },
      { tid: 12, dirId: 201, name: 'Collected' },
    ], nextFavoriteOffset: 1000 }
    const songs = [{ songmid: 'abc', songname: 'T', singer: [{ name: 'A' }], interval: 3 }]
    return { songs, response: { cdlist: [{ dissname: 'Collected', songlist: songs }] } }
  })
  const { items, next } = await api.playlists(0)
  for (const list of items) assert.equal((await api.tracks(list, 0)).items[0].duration_ms, 3000)
  await api.playlists(next)
  assert.deepEqual(calls.map(c => c[0]), ['/user/playlist', '/user/liked-songs', '/user/playlist-detail',
    '/getSongListDetail/12', '/user/playlist'])
  assert.deepEqual(calls.at(-1)[1], { favoriteOffset: 1000 })
})

test('KuGou counts mixed entries before filtering and treats count as a possible page length', async () => {
  const api = source('kugou', { account: { id: '1' } }, async (route, params) => {
    if (route === 'user_playlist') return { data: { count: 50, list: [
      ...Array(49).fill({ source: 2 }), { global_collection_id: 'abc', name: 'Test', type: 0 },
    ] } }
    assert.equal(params.page, 2)
    return { data: { info: [{ hash: 'def', filename: 'A - T', duration: 25, cover: 'https://example.com/x' }] } }
  })
  const { items, next } = await api.playlists(0)
  assert.equal(items.length, 1)
  assert.equal(next, 50)
  const songs = await api.tracks(items[0], next)
  assert.equal(songs.next, null)
  assert.deepEqual(songs.items[0], { external_id: 'DEF', artist: 'A', title: 'T', album: '未知专辑',
    duration_ms: 25000, cover_url: null })
})

test('anonymous search is allowed but personal lists require login', async () => {
  const service = accountService({ read: () => null }, () => ({ search: async (q, offset) => [q, offset] }))
  const send = params => service('owner', { provider: 'qq', ...params })
  assert.deepEqual(await send({ action: 'search', query: ' Test ', offset: 20 }), ['Test', 20])
  await assert.rejects(send({ action: 'playlists' }), /先连接/)
  await assert.rejects(send({ action: 'search', offset: -1 }), /页码/)
  await assert.rejects(send({ provider: 'unknown' }), /平台/)
})

test('NetEase account details must belong to the QR user and include only safe avatar and public fields', async () => {
  let extra = { userId: 17, nickname: 'New', signature: 'Hi', avatarUrl: 'http://p1.music.126.net/avatar.jpg?token=private',
    follows: 0, followeds: 10, token: 'private' }
  const api = source('netease', {}, async (action, params) => {
    if (action === 'login_status') return { data: { profile: { userId: 17, nickname: 'Old' } } }
    assert.equal(params.uid, '17')
    if (!extra) throw Error('offline')
    return { profile: extra, level: 5, listenSongs: 100 }
  })
  assert.deepEqual(await api.profile(true), { id: '17', name: 'New', bio: 'Hi', avatar: 'https://p1.music.126.net/avatar.jpg',
    follows: 0, fans: 10, level: 5, listens: 100 })
  extra.avatarUrl = 'https://p1.music.126.net.example.com/foo'
  assert.equal((await api.profile(true)).avatar, undefined)
  extra.userId = 18
  assert.deepEqual(await api.profile(true), {id:'17', name:'Old'})
  extra = null
  assert.deepEqual(await api.profile(true), {id:'17', name:'Old'})
})

test('NetEase likes, recent songs, recommendations and play reports stay within the signed-in account', async () => {
  const calls = []
  const song = {id: 123, name: 'Test'}
  const replies = {
    likelist: {ids: [123, 456, 123]},
    song_detail: {songs: [{...song, id:456}, song]},
    record_recent_song: {data: {list: [{data:song}, {data:song}]}},
    recommend_songs: {data: {dailySongs: [song]}},
    scrobble: {code: 200},
    user_playlist: {playlist: [{id: 7, name: 'Liked', userId: 42, specialType: 5}]},
  }
  const service = accountService({ read: () => ({ account: {id: '42'} }) }, (p,s) => source(p,s, async (action, params) => {
    calls.push([action, params])
    return replies[action]
  }))
  const request = (action, args) => service('owner', { provider:'netease', account:'42', action, ...args })
  await assert.rejects(request('likes', {account:'13'}))
  await assert.rejects(request('songs', {ids:['1,2']}))
  await assert.rejects(request('listened', {id:'123', seconds:0}))
  assert.equal(calls.length, 0)
  assert.deepEqual(await request('likes'), ['123','456'])
  assert.deepEqual(calls, [['likelist', {uid: '42'}]])
  const [list] = (await request('playlists')).items
  assert.ok(list.liked_list && !list.editable)
  assert.deepEqual((await request('songs', {ids:['123','456']})).map(t => t.external_id), ['123','456'])
  for (const action of ['daily', 'recent']) {
    assert.deepEqual((await request(action)).map(t => t.external_id), ['123'])
  }
  await request('listened', {id:'123', seconds:15})
  assert.deepEqual(calls.at(-1), ['scrobble', {id:'123', sourceid:0, time:15}])
})

test('NetEase mutations reject unconfirmed replies and protect special lists', async () => {
  let specialType = 5
  const api = source('netease', {account:{id:'42'}}, async action => {
    if (action === 'playlist_detail') return {playlist:{userId:42, specialType}}
    if (action === 'playlist_tracks') return {code:200, body:{code:403}}
    return {}
  })
  await assert.rejects(api.change({op:'delete', id:'7'}), /普通歌单/)
  specialType = 0
  for (const op of ['create','delete','like','unlike','subscribe','unsubscribe','rename','remove','add']) {
    await assert.rejects(api.change({op, id:'7', song:'123', name:'Test'}), /未确认/)
  }
})

test('NetEase subscribes and unsubscribes by numeric list ID only', async () => {
  const calls = []
  const service = accountService({read: () => ({account: {id:'42'}})}, (p, s) =>
    source(p, s, async (action, params) => {
      calls.push([action, params])
      return {code: 200}
    }))
  const edit = (op, id) => service('owner', {provider:'netease', account:'42', action:'change', op, id})
  await assert.rejects(edit('subscribe', '1,2'))
  await edit('subscribe', '17')
  await edit('unsubscribe', '17')
  assert.deepEqual(calls, [['playlist_subscribe', {id:'17', t:1}], ['playlist_subscribe', {id:'17', t:2}]])
})
