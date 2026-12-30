const { app, BrowserWindow, net, protocol } = require('electron')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const appIcon = require('./icon.cjs')

const appId = 'cn.shengxian.musicagent'
if (process.platform === 'win32') app.setAppUserModelId(appId)

protocol.registerSchemesAsPrivileged([require('./playback.cjs').scheme, {
  scheme: 'musicapp',
  privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true },
}])

function createWindow() {
  const icon = appIcon()
  const window = new BrowserWindow({
    icon,
    show: false,
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 700,
    backgroundColor: '#101216',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  })

  if (process.platform === 'win32') {
    window.setAppDetails({
      appId,
      appIconPath: icon,
      relaunchDisplayName: '声线',
      relaunchCommand: app.isPackaged ? `"${process.execPath}"` : `"${process.execPath}" "${app.getAppPath()}"`,
    })
  }
  window.once('ready-to-show', () => window.show())

  if (process.env.VITE_DEV_SERVER_URL) {
    window.loadURL(process.env.VITE_DEV_SERVER_URL)
  } else {
    window.loadURL('musicapp://desktop/index.html')
  }
}

app.whenReady().then(() => {
  require('./music-accounts.cjs').registerMusicAccounts(require('electron'))
  protocol.handle('musicapp', async request => {
    const url = new URL(request.url)
    if (url.host !== 'desktop' || !/^\/(index\.html|ShengXian\.(png|gif)|assets\/[\w.-]+)$/.test(url.pathname)) {
      return new Response('Not found', { status: 404 })
    }
    const file = path.join(__dirname, '..', 'dist', url.pathname)
    const response = await net.fetch(pathToFileURL(file).href)
    if (url.pathname !== '/index.html') return response
    const headers = new Headers(response.headers)
    headers.set('Content-Security-Policy', [
      "default-src 'self'",
      "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
      "font-src 'self' https://fonts.gstatic.com",
      "connect-src 'self' http://localhost:* http://127.0.0.1:*",
      "img-src 'self' data: http://localhost:* http://127.0.0.1:* https://*.music.126.net https://y.gtimg.cn https://imge.kugou.com https://imgessl.kugou.com",
      "media-src 'self' musicstream://netease",
      "object-src 'none'",
      "base-uri 'none'",
    ].join('; '))
    return new Response(response.body, { status: response.status, headers })
  })
  createWindow()
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit()
})
