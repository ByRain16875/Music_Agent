const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')

test('recommendation dialogue, limits, wiki handoff, interrupted queries and local fallback', async t => {
  const { createServer } = await import('vite')
  const vite = await createServer({
    configFile: false, root: path.resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true },
  })
  t.after(() => vite.close())
  const { requestedCount, context, recommend } = await vite.ssrLoadModule('/src/recommendationFlow.ts')
  assert.equal(requestedCount('推荐 8 首爵士', 6), 8)
  assert.equal(requestedCount('想要两首', 6), 2)
  assert.equal(requestedCount('来十首', 6), 10)
  assert.equal(requestedCount('来十五首', 6), 12)
  assert.equal(requestedCount('和第 3 首类似的', 6), 6)
  const turns = Array.from({length:6}, (_, i) => ({question:'轮次'+i, answer:'推荐',
    picks:[{track:{title:'空山',artist:'测试',netease_id:String(i+1)}}]}))
  const { history, exclude } = context(turns)
  assert.equal(history.length, 4)
  assert.equal(history[0].question, '轮次2')
  assert.match(history[0].answer, /1\. 空山 · 测试/)
  assert.deepEqual(exclude, ['1','2','3','4','5','6'])

  const calls = []
  let cancel, online = true
  const query = {message:'想听轻松的民谣', count:6, history, exclude, liked:[], recent:[], mode:'online'}
  global.sessionStorage = {getItem: () => 'test'}
  global.window = { desktop: { async music(_, msg) {
    assert.equal(msg.account, '42')
    calls.push('read ' + msg.id)
    if (cancel) cancel.abort()
    return {data:{id:msg.id, genres:['民谣']}}
  }}}
  global.fetch = async (url, init) => {
    assert.equal(init.headers.get('X-Music-Desktop'), '1')
    const body = JSON.parse(init.body)
    if (url.endsWith('/plan')) {
      calls.push('plan')
      return Response.json({ids:['9','10'], wiki:['9','10'], intent:{tags:['放松']}, online,
        notice:online ? '' : '模型暂不可用'})
    }
    if (url.endsWith('/wiki')) {
      calls.push('save')
      assert.equal(body.length, 2)
      return Response.json({count:2})
    }
    calls.push(body.mode)
    assert.deepEqual(body.ids, ['9','10'])
    return Response.json({picks:[], answer:'ok', online})
  }
  const run = () => recommend('42', query, (cancel ?? new AbortController()).signal, () => false, () => {})
  assert.equal((await run()).online, true)
  assert.deepEqual(calls, ['plan', 'read 9', 'read 10', 'save', 'online'])
  online = false
  assert.equal((await run()).notice, '模型暂不可用')
  assert.equal(calls.at(-1), 'local')
  calls.length = 0
  cancel = new AbortController()
  await assert.rejects(run(), {name:'AbortError'})
  assert.deepEqual(calls, ['plan', 'read 9'])
})
