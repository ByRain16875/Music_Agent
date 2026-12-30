const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')

// Load the renderer through Vite so the test uses its actual TS imports.
// The account bridge, media clock and local decoder never access a real file or network.
test('cup previews cap playback, release stale sessions and never report a completed listen', async t => {
  const { createServer } = await import('vite')
  const vite = await createServer({
    configFile: false, root: path.resolve(__dirname, '..'),
    server: { middlewareMode: true, hmr: false, watch: null }, optimizeDeps: { noDiscovery: true },
  })
  t.after(() => vite.close())
  const { PlaybackTransport } = await vite.ssrLoadModule('/src/playbackTransport.ts')
  const calls = []
  let audio, delay, endTimer, duration
  global.sessionStorage = { getItem: () => 'test' }
  global.window = {
    clearTimeout() { endTimer = undefined },
    setTimeout(fn, ms) { endTimer = { fn, ms }; return 1 },
    desktop: { async music(_, msg) {
      calls.push(msg.action)
      if (msg.action === 'media') return {data: new Uint8Array()}
      if (msg.action === 'playback') {
        if (msg.id === '2') await new Promise(resolve => { delay = resolve })
        return {data: {ticket: msg.id, preview: false, quality: 'test'}}
      }
      return {data: null}
    }},
  }
  global.Audio = class {
    constructor() { audio = this; this.currentTime = 0; this.duration = 120 }
    async play() { this.onplaying() }
    pause() { this.paused = true }
    load() {}
    removeAttribute() {}
  }
  global.AudioContext = class {
    currentTime = 0
    createGain() { return {gain: {}, connect: node => node, disconnect() {}} }
    createAnalyser() { return {connect() {}} }
    createBufferSource() { return {connect: node => node, start(_, __, length) { duration = length }, stop() {}, disconnect() {}} }
    async decodeAudioData() { return {duration: 100, numberOfChannels: 1, sampleRate: 44100} }
    async resume() {}
    async close() {}
  }
  let ended = 0
  const playback = new PlaybackTransport({
    started() {}, sync() {}, failed: assert.fail, switching: assert.fail, ended() { ended++ },
  })
  t.after(() => playback.dispose())
  playback.account = 'fixture'
  playback.sourceFor = () => 'netease'
  const preview = id => playback.start({id, netease_id:id, title:'test', duration_ms:120000}, 0, false, 30)
  await preview('1')
  assert.equal(endTimer.ms, 30000)
  audio.currentTime = 12
  audio.onwaiting()
  audio.onplaying()
  assert.equal(endTimer.ms, 18000)
  endTimer.fn()
  assert.equal(ended, 1)
  assert.equal(audio.paused, true)
  assert.deepEqual(calls, ['playback', 'release'])
  const pending = preview('2')
  await preview('3')
  const current = audio
  delay()
  await pending
  assert.equal(current.paused, undefined)
  current.currentTime = 30
  current.ontimeupdate()
  assert.equal(ended, 2)
  assert.equal(calls.filter(c => c === 'release').length, 3)
  assert.ok(!calls.includes('listened'))
  playback.sourceFor = () => 'local'
  await preview('4')
  assert.equal(duration, 30)
  assert.equal(calls.at(-1), 'media')
})
