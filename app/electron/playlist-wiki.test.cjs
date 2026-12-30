const {test} = require('node:test')
const assert = require('node:assert/strict')
const {refreshWiki} = require('../src/playlistWiki.ts')

const ids = Array.from({length: 45}, (_, i) => String(i + 1))
function fixture() {
  const batches = []
  const reads = []
  const controller = new AbortController()
  const options = {
    signal: controller.signal,
    stopped: () => false,
    read: async id => ({id, genres: []}),
    progress: n => reads.push(n),
    save: async entries => {
      batches.push(entries.map(e => e.id))
      return {count: entries.length}
    },
  }
  return {options, controller, batches, reads}
}

test('wiki refresh saves the entire list in order on each analysis', async () => {
  const {options, batches} = fixture()
  for (let i = 0; i < 2; i++) {
    const result = await refreshWiki(ids, options)
    assert.equal(result.saved, 45)
    assert.deepEqual(batches.map(b => b.length), [20, 20, 5])
    assert.deepEqual(batches.flat(), ids)
    batches.length = 0
  }
})

test('wiki stops after three consecutive errors and saves successes', async () => {
  const {options, batches, reads} = fixture()
  options.read = async id => {
    if (id === '2' || Number(id) >= 4) throw Error('offline')
    return {id, genres: []}
  }
  const result = await refreshWiki(ids, options)
  assert.deepEqual(result, {saved: 2, total: 45, interrupted: true})
  assert.deepEqual(batches, [['1', '3']])
  assert.equal(reads.length, 6)
})

test('manual stop saves the partial batch, navigating away discards it', async () => {
  const {options, batches, reads, controller} = fixture()
  options.stopped = () => reads.length === 2
  await refreshWiki(ids, options)
  assert.deepEqual(batches, [['1', '2']])
  reads.length = 0
  options.read = async id => {
    controller.abort()
    return {id, genres: []}
  }
  await assert.rejects(refreshWiki(ids, options), {name: 'AbortError'})
  assert.deepEqual(reads, [1])
  assert.equal(batches.length, 1)
})
