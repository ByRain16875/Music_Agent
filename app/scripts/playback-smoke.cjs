const { app, BrowserWindow, net, protocol } = require('electron')
const path = require('node:path')
const fs = require('node:fs')
const { pathToFileURL } = require('node:url')
// Use an isolated API and database. This test creates disposable NetEase bindings.
const base = path.resolve(__dirname, '..')
const dist = process.env.PLAYBACK_TEST_DIST
if (!dist || !path.isAbsolute(dist) || process.env.VITE_API_URL !== 'http://127.0.0.1:59539') {
  throw Error('Set PLAYBACK_TEST_DIST and VITE_API_URL as described in docs/PLAYBACK.md')
}
const temp = fs.mkdtempSync(path.join(app.getPath('temp'), 'shengxian-smoke-'))
app.setPath('userData', temp)
const log = console.log
// Six seconds of mono PCM silence.
const pcm = Buffer.alloc(44 + 22050 * 2 * 6)
pcm.write('RIFF')
pcm.writeUInt32LE(pcm.length - 8, 4)
pcm.write('WAVEfmt ', 8)
pcm.writeUInt32LE(16, 16)
pcm.writeUInt16LE(1, 20)
pcm.writeUInt16LE(1, 22)
pcm.writeUInt32LE(22050, 24)
pcm.writeUInt32LE(44100, 28)
pcm.writeUInt16LE(2, 32)
pcm.writeUInt16LE(16, 34)
pcm.write('data', 36)
pcm.writeUInt32LE(pcm.length - 44, 40)
fs.writeFileSync(path.join(temp, 'silence.wav'), pcm)
protocol.registerSchemesAsPrivileged([
  require('../electron/playback.cjs').scheme,
  { scheme: 'musicapp', privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true } },
])
app
  .whenReady()
  .then(async () => {
    const mod = require(path.join(base, 'electron/sources.cjs'))
    let offline = false, expired = false, count = 122, scans = 0, plays = 0, streams = 0,
      reads = 0, details = 0, directories = 0
    let uid = 234, nickname = 'Test', created = null, recommend = false
    const likes = new Set(), heard = [], added = new Set()
    const real = mod.source
    mod.source = (provider, session) =>
      real(provider, session, async (action, params) => {
        if (offline) throw Error('offline')
        if (expired && action === 'login_status') return { data: {} }
        if (action === 'song_detail') reads++
        if (recommend && action === 'song_wiki_summary') {
          return {data: {blocks: [{showType: 'SONG_PLAY_ABOUT_TAB_SONG_BASIC', creatives: [
            {uiElement: {mainTitle: {title: '曲风'}, textLinks: [{text: '蓝调'}]}},
          ]}]}}
        }
        if (action === 'login_qr_key') { scans++; return { data: { unikey: 'fixture' } } }
        if (action === 'song_url_v1') {
          if (session.cookies.fixture !== 'confirmed' || session.account.id !== '234') throw Error('missing QR session')
          plays++
          const id = params.id
          return { data: [{ id, code: 200, level: params.level, freeTrialInfo: id === '5' ? { end: 6 } : null,
            url: id === '6' ? null : 'https://mock.music.126.net/' + id }] }
        }
        if (action === 'login_qr_create') return { data: { qrimg: 'data:image/png;base64,iVBORw0KGgo=' } }
        if (action === 'login_qr_check') { expired = false; session.cookies.fixture = 'confirmed'; return { code: 803 } }
        if (action === 'login_status') return { data: { profile: { userId: uid, nickname } } }
        if (action === 'user_detail') return { profile: { userId: uid, signature: 'Testing profile', followeds: 231, avatarUrl:'https://p1.music.126.net/photo.jpg' },
          level: 7, listenSongs: 5678 }
        if (action === 'likelist') return { ids: [...likes] }
        if (action === 'like') {
          if (params.like === 'true') likes.add(params.id)
          else likes.delete(params.id)
          return { code: 200 }
        }
        if (action === 'recommend_songs') return { data: { dailySongs: [{id: 1, name: 'track1'}] } }
        if (action === 'record_recent_song') return { data: { list: heard.map(({id}) => ({data:{id, name: 'track' + id}})) } }
        if (action === 'scrobble') { heard.push(params); return { code: 200 } }
        if (action === 'playlist_create') {
          created = { id: 15, name: params.name, userId: uid, specialType: 0 }
          return { code: 200, playlist: created }
        }
        if (action === 'playlist_name_update' && params.id === '15') {
          created.name = params.name
          return { code: 200 }
        }
        if (action === 'playlist_delete' && params.id === '15') {
          created = null
          return { code: 200 }
        }
        if (action === 'playlist_tracks' && params.pid === '15') {
          if (params.op === 'add') added.add(params.tracks)
          else added.delete(params.tracks)
          return { body: { code: 200 } }
        }
        if (action === 'user_playlist') {
          directories++
          return {
            playlist: uid !== 234 ? [] : [
              { id: 12, name: 'Test list', trackCount: count, userId: uid, specialType: 0, trackUpdateTime: 1 },
              { id: 13, name: 'Never open', trackCount: 77, userId: uid, specialType: 0, trackUpdateTime: 2 },
              ...(created ? [{ ...created, trackCount: added.size, trackUpdateTime: 3 }] : []),
            ],
          }
        }
        if (action === 'playlist_detail') {
          if (params.id === '15') return { playlist: { ...created, trackIds: [...added].map(id => ({id})) } }
          if (params.id !== '12') throw Error('unexpected list')
          details++
          return { playlist: { userId: uid, specialType: 0, trackIds: Array.from({ length: 122 }, (_, i) => ({ id: i + 1 })) } }
        }
        if (action === 'song_detail')
          return { songs: params.ids.split(',').map((id) => ({ id, name: id === '122' ? '舒缓爵士 (粤语版)' : 'track' + id, dt: 60000 })) }
        if (action === 'lyric')
          return {
            lrc: { lyric: '[00:00]Test lyric' },
            tlyric: { lyric: '[00:00]translation' },
            romalrc: { lyric: '[00:00]roman' },
          }
        throw Error(action)
      })
    const cache = require(path.join(base, 'electron/media-cache.cjs'))
    const orig = cache.mediaCache
    cache.mediaCache = (e) =>
      orig(
        { app, dialog: { showOpenDialog: async () => ({ filePaths: [path.join(temp, 'silence.wav')] }) } },
        path.join(temp, 'cache'),
      )
    require(path.join(base, 'electron/music-accounts.cjs')).registerMusicAccounts(require('electron'), async (url, options) => {
      if (!/^https:\/\/mock\.music\.126\.net\/[345]$/.test(url)) throw Error('unexpected media')
      streams++
      const start = Number(options.headers.Range?.match(/^bytes=(\d+)-/)?.[1] || 0)
      const headers = { 'Content-Type': 'audio/wav', 'Content-Length': String(pcm.length - start), 'Accept-Ranges': 'bytes' }
      if (options.headers.Range) headers['Content-Range'] = 'bytes ' + start + '-' + (pcm.length - 1) + '/' + pcm.length
      return new Response(pcm.subarray(start), { status: options.headers.Range ? 206 : 200, headers })
    })
    protocol.handle('musicapp', async (r) => {
      const response = await net.fetch(pathToFileURL(path.join(dist, new URL(r.url).pathname)).href)
      if (!r.url.endsWith('/index.html')) return response
      const headers = new Headers(response.headers)
      headers.set('Content-Security-Policy', "media-src 'self' musicstream://netease")
      return new Response(response.body, { headers })
    })
    const w = new BrowserWindow({
      show: false,
      width: 1366,
      height: 800,
      webPreferences: { preload: path.join(base, 'electron/preload.cjs'), backgroundThrottling: false },
    })
    w.webContents.session.webRequest.onBeforeRequest({ urls: ['http://*/*', 'https://*/*'] }, (request, done) => {
      if (request.url === 'https://p1.music.126.net/photo.jpg') {
        return done({ redirectURL: 'musicapp://desktop/ShengXian.png' })
      }
      done({ cancel: new URL(request.url).origin !== process.env.VITE_API_URL })
    })
    await w.loadURL('musicapp://desktop/index.html')
    const js = (s) => w.webContents.executeJavaScript(s)
    const clickText = (label) => js(`Array.from(document.querySelectorAll('button')).find(b=>b.textContent===${JSON.stringify(label)}).click()`)
    const wait = async (cond) => {
      for (let i = 0; i < 90; i++) {
        if (await js(cond)) return
        await new Promise((r) => setTimeout(r, 100))
      }
      throw new Error(cond + ' timeout ' + (await js('document.body.innerText.slice(0,380)')))
    }
    await wait('!!document.querySelector(".platform-qr")')
    await wait('!!document.querySelector(".profile")')
    await js('document.querySelector(".profile").click()')
    await wait("document.body.innerText.includes('UID 234') && document.body.innerText.includes('Testing profile') && document.body.innerText.includes('5678')")
    await wait("document.querySelector('.identity .avatar img')?.naturalWidth>0 && document.querySelector('.profile img')?.naturalWidth>0")
    log('QR login, profile and avatar OK')
    await wait("document.body.innerText.includes('已更新 2 个歌单目录')")
    await wait('document.querySelector(".portrait progress")?.max===2 && document.querySelector(".portrait progress").value===0')
    if (reads || details || directories !== 1) throw Error('eager playlist fetch')
    await clickText('开始分析')
    await wait('document.querySelector(".agent-summary")?.innerText.includes("122 首")')
    await js('document.querySelector("button[aria-label=关闭歌单分析]").click()')
    await wait('document.querySelector(".portrait progress")?.value===1 && document.querySelector(".portrait")?.innerText.includes("爵士")')
    await wait('document.querySelector(".portrait-actions select")?.value==="13" && document.querySelector(".portrait")?.innerText.includes("继续分析")')
    await js('document.querySelector(".portrait-lists summary").click()')
    await wait('document.querySelector(".portrait-lists button")?.innerText.includes("粤语")')
    if (reads !== 3 || details !== 1) throw Error('portrait fetched pending playlists')
    log('profile analysis, partial portrait and pending list OK')
    await clickText('歌单')
    await wait('!!document.querySelector(".playlist-card")')
    await js('document.querySelector(".playlist-card").click()')
    await wait('document.querySelectorAll(".track-row").length===122')
    if (reads !== 3 || details !== 1) throw Error('expected one playlist in 3 batches')
    log('lazy cloud sync 122 OK')
    await clickText('分析歌单')
    await wait('document.querySelector(".agent-summary")?.innerText.includes("122 首")')
    await wait('document.querySelectorAll(".agent-report tbody tr").length === 30')
    await js('document.querySelector(".agent-group button").click()')
    await wait('document.querySelector(".agent-report tbody")?.innerText.includes("122. 舒缓爵士")')
    await wait('document.querySelectorAll(".agent-report tbody tr").length === 1')
    await clickText('语种分布')
    await wait('document.querySelector(".agent-chat [role=log]")?.innerText.includes("未知 121 首")')
    await js(`(()=>{const el=document.querySelector('.agent-chat input')
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'第122首是什么风格')
      el.dispatchEvent(new Event('input',{bubbles:true}))})()`)
    await js('document.querySelector(".agent-chat form button").click()')
    await wait('document.querySelector(".agent-chat [role=log]")?.innerText.includes("曲风 · 爵士")')
    await js('document.querySelector("button[aria-label=关闭歌单分析]").click()')
    if (reads !== 3 || details !== 1) throw Error('agent fetched additional playlists')
    log('local playlist agent + follow-up OK')
    for (const i of [0, 1]) {
      await js('document.querySelectorAll(".track-actions button[title=音源与网易云歌单]")[' + i + '].click()')
      await wait('!!document.querySelector(".source-dialog")')
      await js(
        'document.querySelector(".source-dialog input").click(); document.querySelector(".source-dialog .secondary-button").click()',
      )
      await wait('document.querySelector(".source-dialog .primary-button")?.textContent==="在声线播放"')
      await js('document.querySelector(".source-dialog>.text-button:last-child").click()')
    }
    log('bind/cache OK')
    await js('document.querySelector(".track-select").click()')
    await wait('!!document.querySelector(".spectrum")')
    await wait('!!document.querySelector(".lyric-preview")')
    await js('document.querySelector(".player-bar .play-button").click()')
    await wait('navigator.mediaSession.playbackState==="paused" && !document.querySelector(".spectrum")')
    await js('document.querySelector(".cover-toggle").click()')
    await wait("document.body.innerText.includes('translation')&&document.body.innerText.includes('roman')")
    await js('document.querySelector(".lyrics-close").click()')
    await js(
      `(()=>{let el=document.querySelector(".seek-bar");Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(el,'1.5');el.dispatchEvent(new Event("input",{bubbles:true}));})()`,
    )
    await js('document.querySelector(".seek-bar").dispatchEvent(new PointerEvent("pointerup",{bubbles:true}))')
    await new Promise((r) => setTimeout(r, 500))
    await wait(
      '!document.querySelector(".seek-bar").disabled && Number(document.querySelector(".seek-bar").value)===1.5 && navigator.mediaSession.playbackState==="paused"',
    )
    log('pause, seek and lyrics OK')
    await js('document.querySelector(".play-button").click()')
    await wait("document.querySelector('.now-playing strong').innerText==='track2'")
    log('automatic switch OK')
    await js('document.querySelector(".play-button").click()')
    await new Promise((r) => setTimeout(r, 500))
    await new Promise((resolve) => {
      w.webContents.once('did-finish-load', resolve)
      w.reload()
    })
    await wait(
      "document.querySelector('.now-playing strong')?.innerText==='track2' && !document.querySelector('.spectrum')",
    )
    if (plays || streams) throw Error('local priority lost')
    log('reload stopped OK')
    await clickText('歌单')
    await wait("document.body.innerText.includes('已更新 2 个歌单目录')")
    await js("document.querySelector('.playlist-card').click()")
    await wait('document.querySelectorAll(".track-row").length===122')
    if (reads !== 3 || details !== 1) throw Error('expected 3 detail requests, got ' + reads)
    log('incremental sync OK')
    count = 123
    await clickText('刷新曲目')
    await wait("document.body.innerText.includes('已显示上次保存的曲目') && document.querySelectorAll('.track-row').length === 122")
    if (reads !== 6 || details !== 2 || directories !== 3) throw Error('unexpected refresh requests')
    log('manual refresh and incomplete snapshot protection OK')
    offline = true
    await new Promise((resolve) => {
      w.webContents.once('did-finish-load', resolve)
      w.reload()
    })
    await wait('document.querySelectorAll(".nav-item").length>4')
    await clickText('歌单')
    await wait(
      "document.body.innerText.includes('本次同步未完成') && document.querySelector('.playlist-card')!=null",
    )
    await js("document.querySelector('.playlist-card').click()")
    await wait('document.querySelectorAll(".track-row").length===122')
    log('offline snapshot OK')
    await js('document.querySelector(".play-button").click()')
    await wait('navigator.mediaSession.playbackState==="playing"')
    await js('document.querySelectorAll(".track-actions button[title=音源与网易云歌单]")[1].click()')
    await wait('!!document.querySelector(".source-dialog")')
    await js(
      'window.confirm=()=>true; Array.from(document.querySelectorAll(".source-dialog button")).find(b=>b.textContent==="解除关联").click()',
    )
    await wait('navigator.mediaSession.playbackState==="none" && !document.querySelector(".spectrum")')
    log('revoking source stops audio OK')
    await js('document.querySelector(".source-dialog>.text-button:last-child").click()')
    offline = false
    count = 122
    await clickText('返回全部歌单')
    await clickText('重新同步')
    await wait("document.body.innerText.includes('已更新 2 个歌单目录')")
    await js('document.querySelector(".playlist-card").click()')
    await wait('document.querySelectorAll(".track-row").length===122')
    await js('document.querySelectorAll(".track-select")[2].click()')
    await wait('navigator.mediaSession.playbackState==="playing" && document.querySelector(".now-playing").innerText.includes("网易云")')
    await js('document.querySelector(".play-button").click()')
    await wait('navigator.mediaSession.playbackState==="paused"')
    await js(`(()=>{let el=document.querySelector(".seek-bar");Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,"value").set.call(el,'4');el.dispatchEvent(new Event("input",{bubbles:true}));})()`)
    await js('document.querySelector(".seek-bar").dispatchEvent(new PointerEvent("pointerup",{bubbles:true}))')
    await wait('!document.querySelector(".seek-bar").disabled && Number(document.querySelector(".seek-bar").value)===4')
    await js('document.querySelector(".play-button").click()')
    await wait("document.querySelector('.now-playing strong').innerText==='track4' && navigator.mediaSession.playbackState==='playing'")
    log('single-session streaming, pause, seek, resume, completion OK')
    await js('document.querySelectorAll(".track-select")[5].click()')
    await wait("document.body.innerText.includes('无此曲播放权限') && navigator.mediaSession.playbackState==='none'")
    await js('document.querySelectorAll(".track-select")[4].click()')
    await wait('navigator.mediaSession.playbackState==="playing" && document.querySelector(".now-playing").innerText.includes("试听")')
    log('unavailable and preview OK')
    await js('document.querySelector(".track-select").click()')
    await wait('!!document.querySelector(".spectrum")')
    await js('document.querySelectorAll(".track-select")[2].click()')
    await wait('!document.querySelector(".spectrum") && navigator.mediaSession.playbackState==="playing"')
    await js('document.querySelector(".profile").click()')
    nickname = 'Cloud name'
    await clickText('刷新资料和歌单')
    await wait("document.querySelector('.identity h2')?.innerText==='Cloud name' && document.body.innerText.includes('已更新 2 个歌单目录')")
    await wait("navigator.mediaSession.playbackState==='playing'")
    const savedName = await js("fetch('http://127.0.0.1:59539/api/profile',{headers:{Authorization:'Bearer '+sessionStorage.getItem('session')}}).then(r=>r.json()).then(p=>p.display_name)")
    if (savedName !== nickname) throw Error('cached profile out of sync')
    if (scans !== 1 || !streams || plays !== 5) throw Error(JSON.stringify({scans, streams, plays}))
    if (heard.length !== 1 || heard[0].id !== '3' || !(heard[0].time > 0 && heard[0].time < 4)) throw Error('invalid playback record')
    log('mixed queue, actual elapsed listening time and refresh OK')
    await js('document.querySelector(".play-button").click()')
    await clickText('最近播放')
    await wait("document.querySelector('.track-meta strong')?.innerText==='track3'")
    await js('document.querySelector(".row-heart").click()')
    await wait('document.querySelector(".row-heart")?.ariaPressed==="true"')
    if (!likes.has('3')) throw Error('missing cloud like')
    await clickText('我喜欢的音乐')
    await wait("document.querySelector('.track-meta strong')?.innerText==='track3'")
    await js('document.querySelector(".row-heart").click()')
    await wait("document.body.innerText.includes('暂无喜欢的歌曲')")
    if (likes.size) throw Error('missing cloud unlike')
    likes.add('4')
    await wait("Array.from(document.querySelectorAll('button')).some(b=>b.innerText==='刷新喜欢列表'&&!b.disabled)")
    await clickText('刷新喜欢列表')
    await wait("document.querySelector('.track-meta strong')?.innerText==='track4'")
    log('bidirectional likes and recent playback OK')
    await js('document.querySelector("button[title=加入网易云歌单]").click()')
    await wait('!!document.querySelector("dialog input")')
    await js("(()=>{const el=document.querySelector('dialog input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'New list'); el.dispatchEvent(new Event('input',{bubbles:true}))})()")
    await clickText('新建并加入')
    await wait("!document.querySelector('dialog')")
    await clickText('歌单')
    await wait("document.body.innerText.includes('已更新 3 个歌单目录')")
    await js("document.querySelectorAll('.playlist-card')[2].click()")
    await wait("document.querySelector('.track-meta strong')?.innerText==='track4'")
    await clickText('移除')
    await wait("document.body.innerText.includes('歌单暂无歌曲')")
    if (added.size || created?.name !== 'New list') throw Error('cloud edits failed')
    log('create, add and remove OK')
    await clickText('返回全部歌单')
    await js("(()=>{const el=document.querySelector('.cloud-edit select'); el.value='15'; el.dispatchEvent(new Event('change',{bubbles:true}))})()")
    await wait("document.body.innerText.includes('改名')")
    await js("(()=>{const el=document.querySelector('.cloud-edit input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'Renamed'); el.dispatchEvent(new Event('input',{bubbles:true}))})()")
    await clickText('改名')
    await wait("document.querySelectorAll('.playlist-card strong')[2]?.innerText==='Renamed'")
    if (created.name !== 'Renamed') throw Error('rename not sent')
    created.name = 'External change'
    await clickText('重新同步')
    await wait("document.querySelectorAll('.playlist-card strong')[2]?.innerText==='External change'")
    await js("(()=>{const el=document.querySelector('.cloud-edit select'); el.value='15'; el.dispatchEvent(new Event('change',{bubbles:true}))})()")
    await wait("document.body.innerText.includes('删除歌单')")
    await clickText('删除歌单')
    await wait("document.body.innerText.includes('已更新 2 个歌单目录') && document.querySelectorAll('.playlist-card').length===2")
    if (created) throw Error('remote list not deleted')
    log('bidirectional rename and delete OK')
    recommend = true
    await js('document.querySelector(".ai-button").click()')
    await wait('!!document.querySelector(".rec-input input")')
    await js(`(()=>{const el=document.querySelector('.rec-input input')
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,'推荐两首蓝调')
      el.dispatchEvent(new Event('input',{bubbles:true}))})()`)
    await wait('document.querySelector(".rec-input button")?.disabled===false')
    await js('document.querySelector(".rec-input button").click()')
    await wait('document.querySelectorAll(".rec-song").length===2')
    await wait("document.querySelector('.rec-song small b')?.textContent==='网易云百科'")
    await js('document.querySelector(".rec-controls button").click()')
    await wait('document.querySelectorAll(".rec-song").length===4')
    if (!await js('new Set(Array.from(document.querySelectorAll(".rec-cover"),b=>b.ariaLabel)).size===4')) {
      throw Error('repeated recommendations')
    }
    log('recommendations with NetEase wiki and follow-up OK')
    await clickText('歌单')
    await wait("document.body.innerText.includes('重新同步')")
    await js("fetch('http://127.0.0.1:59539/api/auth/logout',{method:'POST',headers:{Authorization:'Bearer '+sessionStorage.getItem('session')}}).then(()=>true)")
    await clickText('重新同步')
    await wait("document.querySelector('.nav-item.active')?.innerText==='首页' && document.querySelector('.now-playing strong')?.innerText==='track3'")
    if (scans !== 1) throw Error('unexpected QR on local token renewal')
    log('API token renewal OK')
    await js('document.querySelector(".profile").click()')
    await wait("document.body.innerText.includes('已更新 2 个歌单目录')")
    expired = true
    await clickText('刷新资料和歌单')
    await wait('!!document.querySelector(".platform-qr")')
    await wait("document.querySelector('.now-playing strong')?.innerText==='track3'")
    await js('document.querySelector(".profile").click()')
    await clickText('退出登录')
    await wait('!!document.querySelector(".platform-qr")')
    uid = 456
    nickname = 'Second'
    likes.clear()
    heard.length = 0
    await wait("document.querySelector('.profile strong')?.innerText==='Second'")
    await js('document.querySelector(".profile").click()')
    await wait("document.body.innerText.includes('UID 456') && document.body.innerText.includes('已更新 0 个歌单目录')")
    await wait('document.querySelector(".portrait")?.innerText.includes("还没有歌单资料")')
    if (scans !== 3 || !(await js("document.querySelector('.now-playing strong')?.innerText==='暂无歌曲'"))) throw Error('session isolation')
    log('session expiration, reconnect, logout and switch OK')
    app.exit(0)
  })
  .catch((e) => {
    log(e.stack)
    app.exit(1)
  })
setTimeout(() => {
  log('timeout')
  app.exit(2)
}, 100000)
