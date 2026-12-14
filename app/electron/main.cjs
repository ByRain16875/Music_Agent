const { app, BrowserWindow, net, protocol } = require('electron')
const path = require('node:path')
const { pathToFileURL } = require('node:url')

protocol.registerSchemesAsPrivileged([{
  scheme: 'musicapp',
  privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true },
}])

function createWindow() {
  const window = new BrowserWindow({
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

  if (process.env.VITE_DEV_SERVER_URL) {
    window.loadURL(process.env.VITE_DEV_SERVER_URL)
  } else {
    window.loadURL('musicapp://desktop/index.html')
  }
}

app.whenReady().then(() => {
  protocol.handle('musicapp', async request => {
    const url = new URL(request.url)
    if (url.host !== 'desktop' || !/^\/(index\.html|assets\/[\w.-]+)$/.test(url.pathname)) {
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
      "img-src 'self' http://localhost:* http://127.0.0.1:*",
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
