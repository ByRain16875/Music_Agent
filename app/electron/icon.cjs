const { app, nativeImage } = require('electron')
const { createHash } = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')

// Windows needs a file outside the app archive for pinned taskbar shortcuts.
// Each ICO directory entry points to a PNG at the corresponding display size.
function windowsIcon(png) {
  const hash = createHash('sha256').update(png).digest('hex').slice(0, 12)
  const file = path.join(app.getPath('userData'), `ShengXian-${hash}.ico`)
  if (fs.existsSync(file)) return file

  const logo = nativeImage.createFromBuffer(png)
  const sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
  const header = Buffer.alloc(6 + sizes.length * 16)
  header.writeUInt16LE(1, 2)
  header.writeUInt16LE(sizes.length, 4)
  let offset = header.length
  const images = sizes.map((size, i) => {
    const data = logo.resize({ width: size, height: size, quality: 'best' }).toPNG()
    const entry = 6 + i * 16
    header[entry] = header[entry + 1] = size === 256 ? 0 : size
    header.writeUInt16LE(1, entry + 4)
    header.writeUInt16LE(32, entry + 6)
    header.writeUInt32LE(data.length, entry + 8)
    header.writeUInt32LE(offset, entry + 12)
    offset += data.length
    return data
  })
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, Buffer.concat([header, ...images]))
  return file
}

module.exports = function appIcon() {
  const file = path.join(__dirname, '..', 'public', 'ShengXian.png')
  if (process.platform !== 'win32') return file
  try {
    return windowsIcon(fs.readFileSync(file))
  } catch (error) {
    console.warn('无法缓存 Windows 图标，将使用 PNG', error.message)
    return file
  }
}
