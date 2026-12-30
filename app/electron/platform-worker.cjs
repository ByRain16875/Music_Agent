const { Worker, isMainThread, parentPort, workerData, MessageChannel } = require('node:worker_threads')
const { mkdirSync } = require('node:fs')
const path = require('node:path')
const { source, client, SourceError } = require('./sources.cjs')

// The SDKs load many synchronous modules, change environment variables and may log
// complete error responses. Keep this work and its output out of the desktop process.
if (!isMainThread) {
  const { Writable } = require('node:stream')
  const { Console } = require('node:console')
  global.console = new Console(new Writable({ write(_data, _encoding, done) { done() } }))
  if (workerData === 'kugou') process.env.platform = 'lite'
  parentPort.on('message', async ({ session, action, params, port }) => {
    try {
      const result = await client(workerData, session)(action, params)
      port.postMessage({ result, session })
    } catch (error) {
      port.postMessage({ expired: error instanceof SourceError && error.expired,
        error: error instanceof SourceError ? error.message : '连接音乐平台失败，请检查网络并重试' })
    } finally {
      port.close()
    }
  })
}

const workers = new Map()
function getWorker(provider) {
  if (workers.has(provider)) return workers.get(provider)
  const options = { workerData: provider, stdout: true, stderr: true }
  if (provider === 'netease') {
    // The SDK captures os.tmpdir() on import. Keep its fixed filenames private to this app.
    const dir = path.join(require('electron').app.getPath('userData'), 'netease-sdk')
    mkdirSync(dir, { recursive: true, mode: 0o700 })
    options.env = { ...process.env, TMP: dir, TEMP: dir, TMPDIR: dir }
  }
  const worker = new Worker(__filename, options)
  const remove = () => { if (workers.get(provider) === worker) workers.delete(provider) }
  worker.once('error', remove)
  worker.once('exit', remove)
  worker.unref()
  workers.set(provider, worker)
  return worker
}

function desktopSource(provider, session) {
  return source(provider, session, (action, params) => new Promise((resolve, reject) => {
    const worker = getWorker(provider)
    const { port1, port2 } = new MessageChannel()
    const timer = setTimeout(() => port1.close(), 25000)
    const interrupted = () => {
      clearTimeout(timer)
      reject(new SourceError('平台连接中断或超时，请重试'))
    }
    port1.once('close', interrupted)
    port1.once('message', reply => {
      clearTimeout(timer)
      port1.off('close', interrupted)
      port1.close()
      if (reply.error) return reject(new SourceError(reply.error, reply.expired))
      Object.assign(session, reply.session)
      resolve(reply.result)
    })
    worker.postMessage({ session, action, params, port: port2 }, [port2])
  }))
}

module.exports = { desktopSource }
