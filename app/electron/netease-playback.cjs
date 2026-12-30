const { randomUUID } = require('node:crypto')
const fs = require('node:fs/promises')
const { tmpdir } = require('node:os')
const path = require('node:path')

// The library entry point skips the SDK server's public-key setup. Only
// song_url_v1 needs it. The SDK itself caches this file for the worker's lifetime.
async function register() {
  const { generateDeviceId } = require('@neteasecloudmusicapienhanced/api/util')
  const { getXeapiPublicKey } = require('@neteasecloudmusicapienhanced/api/util/xeapiKey')
  return getXeapiPublicKey({}, generateDeviceId())
}

function usable(config) {
  return ['deviceId', 'publicKey', 'sk', 'version'].every(name =>
    typeof config?.[name] === 'string' && config[name].trim()) &&
    Number.isFinite(config.nextUpdateTime) && config.nextUpdateTime > Date.now()
}

function playbackSetup(directory = tmpdir(), request = register) {
  const file = path.join(directory, 'xeapi_public_key')
  let ready
  async function initialize() {
    try {
      const cached = JSON.parse(await fs.readFile(file, 'utf8'))
      if (usable(cached)) return cached.deviceId
    } catch (error) {
      if (error.code !== 'ENOENT' && !(error instanceof SyntaxError)) throw error
    }

    // Registration has no SDK timeout. Leave time for playback within the 25s IPC deadline.
    let timer
    const temp = file + '.' + randomUUID()
    try {
      const config = await Promise.race([
        request(),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('SDK setup timeout')), 10000) }),
      ])
      if (!usable(config)) throw new Error('Incomplete SDK playback configuration')
      const { deviceId, publicKey, sk, version, nextUpdateTime } = config
      await fs.writeFile(temp, JSON.stringify({ deviceId, publicKey, sk, version, nextUpdateTime }),
        { flag: 'wx', mode: 0o600 })
      await fs.rename(temp, file)
      return deviceId
    } finally {
      clearTimeout(timer)
      await fs.rm(temp, { force: true })
    }
  }
  return () => {
    ready ??= initialize().catch(error => {
      ready = undefined
      throw error
    })
    return ready
  }
}

module.exports = { playbackSetup }
