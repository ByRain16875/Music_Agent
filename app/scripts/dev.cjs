const { spawn } = require('node:child_process')
const { createRequire } = require('node:module')
const path = require('node:path')

const requireFromHere = createRequire(__filename)
const electronBin = requireFromHere('electron')
const viteBin = path.join(path.dirname(requireFromHere.resolve('vite')), '..', '..', 'bin', 'vite.js')
const devUrl = 'http://127.0.0.1:5173'

// The queue outlives the desktop window so authorized work can finish.
if (process.platform === 'win32') {
  const api = path.resolve(__dirname, '../../api')
  const python = path.join(api, '.venv', 'Scripts', 'python.exe')
  if (require('node:fs').existsSync(python)) {
    spawn(python, ['-m', 'scripts.start_tag_services', '--installed-only'], {
      cwd: api, windowsHide: true, stdio: 'inherit',
    }).on('error', error => console.warn(error.message))
  }
}

const vite = spawn(process.execPath, [viteBin, '--host', '127.0.0.1'], {
  stdio: 'inherit',
  env: { ...process.env },
})

let electron
let stopped = false

async function waitForVite() {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    try {
      const response = await fetch(devUrl)
      if (response.ok) return
    } catch {
      // Vite is still starting.
    }
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  throw new Error('Vite did not start within 15 seconds')
}

function shutdown() {
  if (stopped) return
  stopped = true
  vite.kill()
  if (electron && !electron.killed) electron.kill()
}

process.on('SIGINT', () => { shutdown(); process.exit(0) })
process.on('SIGTERM', () => { shutdown(); process.exit(0) })
vite.on('exit', (code) => {
  if (!stopped && code !== 0) process.exitCode = code || 1
})

waitForVite()
  .then(() => {
    const electronEnv = { ...process.env, VITE_DEV_SERVER_URL: devUrl }
    delete electronEnv.ELECTRON_RUN_AS_NODE
    electron = spawn(electronBin, ['.'], {
      stdio: 'inherit',
      env: electronEnv,
    })
    electron.on('exit', (code) => {
      shutdown()
      process.exit(code || 0)
    })
  })
  .catch((error) => {
    console.error(error.message)
    shutdown()
    process.exit(1)
  })
