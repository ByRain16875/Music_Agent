import { call, musicApi, type RecoQuery, type RecoReply, type WikiEntry } from './api'
import { refreshWiki } from './playlistWiki'

export type Recommendation = RecoReply & {question: string; count: number; tags: string[]; wiki: string}

export function requestedCount(message: string, fallback: number) {
  const number = message.match(/(?<!第)(?<!第\s)(?<![\d十])(\d{1,3}|十[一二三四五六七八九]?|[一二两三四五六七八九])\s*首/)
  if (!number) return fallback
  const value = Number(number[1]) || (number[1].startsWith('十') ? 10 : 0) +
    '零一二三四五六七八九'.indexOf(number[1].replace('两','二').replace('十',''))
  return Math.min(12, Math.max(1, value))
}

export function context(turns: Recommendation[]) {
  const history = turns.slice(-4).map(({question, answer, picks}) => ({
    question, answer: [answer, ...picks.map(({track}, i) => (i + 1) + '. ' + track.title + ' · ' + track.artist)]
      .join('\n').slice(0, 2000),
  }))
  const exclude = turns.flatMap(t => t.picks.flatMap(({track}) => track.netease_id ? [track.netease_id] : [])).slice(-120)
  return {history, exclude}
}

export async function recommend(account: string, query: RecoQuery, signal: AbortSignal,
  stopped: () => boolean, progress: (message: string, wiki?: boolean) => void): Promise<Recommendation> {
  progress(query.mode === 'online' ? '正在分析听歌需求…' : '正在匹配曲库…')
  const plan = await musicApi.plan(query, signal)
  signal.throwIfAborted()
  const {saved, total, interrupted} = await refreshWiki(plan.wiki, {
    signal, stopped,
    read: id => call<WikiEntry>('netease', 'wiki', {account, id}),
    save: entries => musicApi.recommendationWiki(entries, signal),
    progress: (i, n) => progress('正在查询网易云百科 · ' + i + ' / ' + n, true),
  })
  signal.throwIfAborted()
  progress(plan.online ? '正在结合曲库和百科挑选歌曲…' : '正在整理推荐…')
  const result = await musicApi.recommend({...query, mode: plan.online ? query.mode : 'local'}, plan, signal)
  signal.throwIfAborted()
  const wiki = total ? '百科查询成功 ' + saved + ' / ' + total +
    (interrupted ? '，连续失败后已停止' : stopped() ? '，已跳过剩余查询' : '') : ''
  return {...result, notice: plan.notice || result.notice, question: query.message,
    count: query.count, tags: plan.intent.tags, wiki}
}
