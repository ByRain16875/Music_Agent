const test = require('node:test')
const assert = require('node:assert/strict')
const { draw, tournament } = require('../src/cup.ts')
const { cupTitle, cupEntries } = require('../src/cupSongs.js')
const { source } = require('./sources.cjs')
const { accountService } = require('./music-accounts.cjs')

test('draw keeps the hot list intact and includes every song once', () => {
  const list = [1, 2, 3, 4, 5]
  const result = draw(list)
  assert.notEqual(result, list)
  assert.deepEqual(list, [1, 2, 3, 4, 5])
  assert.deepEqual(result.sort(), list)
})

test('both formats finish with a full ranking for every field size including byes', () => {
  for (let n = 2; n <= 32; n++) {
    for (const revival of [false, true]) {
      for (const strategy of ['left', 'right', 'alternate']) {
        const votes = []
        const total = n < 4 ? n - 1 : n + (revival ? 2 : 0)
        for (let i = 0; i < total; i++) {
          const game = tournament(n, revival, votes)
          assert.equal(game.total, total)
          assert.deepEqual(game.standings, [])
          const {left, right, number} = game.current
          assert.equal(number, i + 1)
          assert.notEqual(left, right)
          for (const s of [left, right]) assert.ok(Number.isInteger(s) && s >= 0 && s < n)
          votes.push(strategy === 'alternate' ? i % 2 ? left : right : game.current[strategy])
        }
        const game = tournament(n, revival, votes)
        assert.equal(game.current, undefined)
        assert.equal(game.standings[0].song, votes.at(-1))
        assert.deepEqual(game.standings.map(row => row.song).sort((a,b) => a-b), Array.from({length:n}, (_,i) => i))
        assert.equal(game.standings.reduce((sum, row) => sum + row.wins, 0), total)
        assert.equal(game.rounds[0].matches.filter(m => m.loser === null).length, 2 ** Math.ceil(Math.log2(n)) - n)
      }
    }
  }
})

test('a semifinal loser can win the revival, challenge and final, or lose after undo', () => {
  const votes = [0, 1, 2, 0, 2]
  const game = tournament(4, true, votes)
  assert.equal(game.current.name, '总决赛')
  assert.deepEqual(game.extra.map(m => [m.left, m.right]), [[2, 3], [2, 1], [2, 0]])
  assert.deepEqual(tournament(4, true, [...votes, 2]).standings.map(r => r.song), [2, 0, 1, 3])
  assert.deepEqual(tournament(4, true, [...votes, 0]).standings.map(r => r.song), [0, 2, 1, 3])
  assert.deepEqual(tournament(4, true, votes).current, game.current)
})

test('classic bronze, three-song byes, and eliminated opponents determine placement', () => {
  assert.deepEqual(tournament(3, true, [2, 1]).standings.map(r => r.song), [1, 2, 0])
  assert.deepEqual(tournament(8, false, [0,1,2,3,0,2,3,2]).standings.map(r => r.song), [2,0,3,1,6,4,7,5])
  for (const size of [1, 4.5, 33]) assert.throws(() => tournament(size, false, []))
  assert.throws(() => tournament(4, true, [1]))
  assert.throws(() => tournament(2, true, [0, 0]))
})

test('artist draws merge releases, version credits and typography without discarding subtitles', () => {
  for (const title of ['喜欢妳', '喜欢你（Live）', '喜欢你 - 2020 Remastered', '喜欢你【演唱会现场版】',
    '喜欢你 (Acoustic) (Live)', '喜欢你 伴奏版', '喜欢你 [DJ Remix]', '喜欢你DJ版', '喜欢你（粤语版）', '喜 欢 你！']) {
    assert.equal(cupTitle(title), '喜欢你', title)
  }
  assert.equal(cupTitle('ＨｅＬＬｏ (Club Remix)'), 'hello')
  assert.equal(cupTitle('Don’T You Remember'), cupTitle("Don't You Remember"))
  assert.notEqual(cupTitle('Song (Part I)'), cupTitle('Song (Part II)'))
  assert.notEqual(cupTitle('Song'), cupTitle('Song (A Different Story)'))
  assert.notEqual(cupTitle('Live'), '')
  const entries = ['Name (Live)', 'Name', 'Other', 'Other (Remix)'].map((title, i) => ({external_id:String(i+1), title}))
  assert.deepEqual(cupEntries(entries), [entries[0], entries[2]])
  assert.deepEqual(cupEntries(cupEntries(entries)), [entries[0], entries[2]])
})

test('artist selection retains namesakes, filters credits and preserves top-song order', async () => {
  const api = source('netease', {}, async (action, params) => {
    if (action === 'cloudsearch') {
      assert.equal(params.type, 100)
      assert.equal(params.keywords, 'Band')
      const ids = params.offset === 3 ? [8] : [5, 6, 5]
      return {result: {artistCount: 4, artists: ids.map(id => ({id, name: 'Band', picUrl: 'https://example.org/image'}))}}
    }
    assert.equal(action, 'artist_top_song')
    assert.equal(params.id, '6')
    const row = (id, artist) => ({id, name: id === 2 ? 'Song 3 (Live)' : 'Song ' + id, ar: [{id: 7}, {id: artist}]})
    return {songs: [null, row(4, 5), row(3, 6), row(3, 6), row(2, 6), ...Array.from({length: 50}, (_,i) => row(i + 10, 6))]}
  })
  const {items: artists, next} = await api.cupArtists('Band')
  assert.equal(next, 3)
  const last = await api.cupArtists('Band', next)
  assert.equal(last.next, null)
  assert.equal(last.items[0].id, '8')
  assert.deepEqual(artists.map(a => a.id), ['5', '6'])
  assert.equal(artists[0].image, null)
  const songs = await api.cupSongs(artists[1].id)
  assert.equal(songs.length, 32)
  assert.deepEqual(songs.slice(0,3).map(s => s.external_id), ['3', '10', '11'])
  assert.equal(songs.at(-1).external_id, '40')
})

test('cup requires the active NetEase account and valid search input', async () => {
  const calls = []
  const service = accountService({read: () => ({account: {id: '99'}})}, () => ({
    cupArtists: query => calls.push(query), cupSongs: id => calls.push(id),
  }))
  const request = (action, options) => service('desktop', {provider:'netease', account:'99', action, ...options})
  await request('cupArtists', {query:' Band '})
  await request('cupSongs', {id:'5'})
  for (const query of ['', '  ', 'x'.repeat(121)]) await assert.rejects(request('cupArtists', {query}))
  for (const options of [{id:'0'}, {id:'xx'}, {id:'5', account:'10'}, {id:'5', account:null}, {id:'5', provider:'qq'}]) {
    await assert.rejects(request('cupSongs', options))
  }
  assert.deepEqual(calls, ['Band', '5'])
})
