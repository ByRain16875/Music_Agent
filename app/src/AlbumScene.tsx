import { memo, useEffect, useRef, useState } from 'react'
import { coverUrl, type Track } from './api'

// Render only the reflected part of the sleeve. A small fixed texture keeps
// the cost independent of window size, display scale and original image size.
function Reflection({ image }: { image: HTMLImageElement }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx) return
    const size = 400
    const pad = (canvas.width - size) / 2
    const texture = document.createElement('canvas')
    texture.width = texture.height = size
    const source = texture.getContext('2d')
    if (!source) return
    const side = Math.min(image.naturalWidth, image.naturalHeight)
    source.translate(0, size)
    source.scale(1, -1)
    source.drawImage(image, (image.naturalWidth - side) / 2, (image.naturalHeight - side) / 2,
      side, side, 0, 0, size, size)

    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)')
    let frame = 0
    let last = -Infinity
    const draw = (now: number) => {
      if (!reduce.matches) frame = requestAnimationFrame(draw)
      if (now - last < 1000 / 24) return
      last = now
      const t = now / 1000
      ctx.clearRect(0, 0, canvas.width, canvas.height)
      // The water is almost still at the contact edge. Ripples
      // stretch and break up the reflected image towards the foreground.
      for (let y = 0; y < canvas.height; y++) {
        const depth = y / canvas.height
        const swell = Math.sin(y * .17 - t * 1.7) + .6 * Math.sin(y * .37 + t * 1.2)
        const ripple = Math.sin(y * .89 + swell * 2 - t * 2.4)
        const x = pad + depth * (8 * swell + 5 * ripple)
        const v = y * 1.32 + depth * (13 * ripple + 9 * swell)
        ctx.drawImage(texture, 0, v, size, 2, x, y, size, 1)
      }
    }
    function start() {
      cancelAnimationFrame(frame)
      last = -Infinity
      draw(performance.now())
    }
    start()
    reduce.addEventListener('change', start)
    return () => {
      cancelAnimationFrame(frame)
      reduce.removeEventListener('change', start)
    }
  }, [image])
  return <canvas ref={ref} className="water-reflection" width={448} height={180} />
}

export const AlbumScene = memo(function AlbumScene({ track }: { track: Track }) {
  const [failed, setFailed] = useState<string[]>([])
  const [image, setImage] = useState<HTMLImageElement>()
  const path = [track.cover_url, track.cover_fallback].find(src => src && !failed.includes(src))
  return <>
    <div className="album-backdrop" aria-hidden="true" style={{ backgroundColor: track.color }}>
      {image && <img src={image.src} alt="" referrerPolicy="no-referrer" />}
    </div>
    <div className="album-stage" aria-hidden="true">
      <div className="album-sleeve">
        <div className="album-front">
          {path ? <img src={coverUrl(path)} alt="" draggable={false} referrerPolicy="no-referrer"
            onLoad={e => setImage(e.currentTarget)} onError={() => setFailed(prev => [...prev, path])} />
            : <div className="album-placeholder" style={{ backgroundColor: track.color }} />}
        </div>
        {image && <Reflection image={image} />}
        {!path && <div className="album-placeholder reflected" style={{ backgroundColor: track.color }} />}
      </div>
    </div>
  </>
})
