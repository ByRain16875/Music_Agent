import type { WikiEntry } from './api'

type WikiOptions = {
  signal: AbortSignal
  stopped: () => boolean
  read: (id: string) => Promise<WikiEntry>
  save: (entries: WikiEntry[]) => Promise<{count: number}>
  progress: (current: number, total: number) => void
}

export async function refreshWiki(ids: string[], options: WikiOptions) {
  const {signal, stopped, read, save, progress} = options
  let batch: WikiEntry[] = []
  let saved = 0
  let failures = 0
  for (const [index, id] of ids.entries()) {
    signal.throwIfAborted()
    if (stopped()) break
    progress(index + 1, ids.length)
    try {
      const entry = await read(id)
      if (entry.id !== id) throw new Error('百科歌曲不匹配')
      batch.push(entry)
      failures = 0
    } catch {
      if (++failures >= 3) break
    }
    signal.throwIfAborted()
    if (batch.length === 20) {
      saved += (await save(batch)).count
      batch = []
    }
  }
  signal.throwIfAborted()
  if (batch.length) saved += (await save(batch)).count
  return {saved, total: ids.length, interrupted: failures >= 3}
}
