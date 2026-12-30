import { useEffect, useRef, useState } from 'react'
import { Sparkles, Send, X } from 'lucide-react'
import { call, musicApi, type Analysis, type AgentTurn, type AnalysisMode, type CloudList, type TagField,
  type JobAction, type WikiEntry, type TagState } from './api'
import type { Cloud } from './Cloud'
import { refreshWiki } from './playlistWiki'
import './playlistAgent.css'

const fields: Record<TagField, string> = { language: '语种', instrumental: '器乐', genre: '曲风', mood: '情绪', edition: '版本' }
const states: Record<TagState, string> = {pending: '待处理', processing: '处理中', completed: '已完成', unknown: '无法确定', failed: '失败'}
const jobs = {running: '后台补全中', paused: '已暂停', budget: '预算已用完', finished: '任务结束', error: '任务中断'}
const keys = Object.keys(fields) as TagField[]
const pageSize = 30

function Report({data}: {data: Analysis}) {
  const {report, songs, model} = data
  const {counts, unique} = model
  const [filter, setFilter] = useState<{field: TagField; value: string}>()
  const [page, setPage] = useState(0)
  const matches = songs.map((song, index) => ({song, index})).filter(({song}) =>
    !filter || (filter.value ? song[filter.field].includes(filter.value) : !song[filter.field].length))
  const current = Math.min(page, Math.max(0, Math.ceil(matches.length / pageSize) - 1))
  const start = current * pageSize
  return <section className="agent-report">
    <div className="agent-summary">
      <div className="eyebrow">{report.total} 首 · {report.artist_count} 组艺人
        {report.timed > 0 && ` · 约 ${Math.round(report.duration_ms / 60000)} 分钟${report.timed < report.total ? '（部分）' : ''}`}</div>
      <h3>歌单评价</h3>
      {!!report.themes.length && <small>歌单主题 · {report.themes.join(' / ')}</small>}
      <p>{report.review}</p>
      <p className="agent-tip">{report.advice}</p>
    </div>
    <h3>补全进度 · 去重后 {unique} 首</h3>
    <progress aria-label="补全处理进度" max={unique} value={unique - counts.pending - counts.processing} />
    <p>{(Object.keys(states) as TagState[]).map(k => states[k] + ' ' + counts[k]).join(' · ')}</p>
    <small>进度包含已尝试但未确定或失败的歌曲。已完成的歌曲仍可能缺少部分标签。</small>
    <h3>标签分布</h3>
    <small>点击标签筛选歌曲。一首可有多个标签，推测也计入统计，未分析音频。</small>
    {keys.map(field => {
      const {counts, known} = report.stats[field]
      const entries = Object.entries(counts)
      if (known < report.total) entries.push(['', report.total - known])
      return <div className="agent-group" key={field}>
        <strong>{fields[field]}<small>{known} / {report.total}<br/>{(100 * known / report.total).toFixed(1)}%</small></strong>
        <div>{entries.map(([value, count]) => {
          const active = filter?.field === field && filter.value === value
          return <button key={value} aria-pressed={active} onClick={() => {
            setFilter(active ? undefined : {field, value})
            setPage(0)
          }}>{value || '未知'} · {count}</button>
        })}<small>{Object.entries(report.sources[field]).map(([name, count]) => name + ' ' + count).join(' · ')}</small></div>
      </div>
    })}
    <h3>逐曲标签 · {matches.length} 首 {filter && <button className="text-button" onClick={() => {
      setFilter(undefined); setPage(0)
    }}>清除筛选</button>}</h3>
    <table>
      <thead><tr><th>歌曲</th>{keys.map(k => <th key={k}>{fields[k]}</th>)}</tr></thead>
      <tbody>{matches.slice(start, start + pageSize).map(({song, index}) =>
        <tr key={index}><td>{index + 1}. {song.title}<small>{song.artist} · {states[song.state]}</small></td>
          {keys.map(k => {
            const detail = song.details[k]
            const hint = detail && [detail.version, '可信度 ' + detail.confidence, JSON.stringify(detail.evidence),
              new Date(detail.updated_at).toLocaleString()].join('\n')
            return <td key={k} title={hint}>{song[k].join(' / ') || '—'}<small>{song.sources[k]}</small></td>
          })}
        </tr>)}</tbody>
    </table>
    {matches.length > pageSize && <div className="pager">
      <button disabled={!current} onClick={() => setPage(current - 1)}>上一页</button>
      {current + 1} / {Math.ceil(matches.length / pageSize)}
      <button disabled={start + pageSize >= matches.length} onClick={() => setPage(current + 1)}>下一页</button>
    </div>}
  </section>
}

function Conversation({list, account, retry}: {list: CloudList; account: string; retry: () => void}) {
  const [data, setData] = useState<Analysis>()
  const [turns, setTurns] = useState<(AgentTurn & {online: boolean})[]>([])
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const [wikiSummary, setWikiSummary] = useState('')
  const [readingWiki, setReadingWiki] = useState(false)
  const skipWiki = useRef(false)
  const [queue, setQueue] = useState<{redis: boolean; celery: boolean} | null>()
  const [online, setOnline] = useState(false)
  const [budget, setBudget] = useState(3)
  const request = useRef<AbortController | null>(null)
  const refresh = useRef<AbortController | null>(null)
  const log = useRef<HTMLDivElement>(null)

  async function ask(text: string, mode: AnalysisMode, initial = false) {
    if (request.current || !text.trim()) return
    refresh.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setPending(text)
    setError('')
    try {
      if (initial) {
        const {signal} = controller
        const {ids, running} = await musicApi.wikiPlan(list, signal)
        signal.throwIfAborted()
        if (running) {
          setWikiSummary('正在继续已授权的补全任务，沿用该任务的百科资料。')
        } else {
          setReadingWiki(true)
          const {saved, total, interrupted} = await refreshWiki(ids, {
            signal, stopped: () => skipWiki.current,
            read: id => call<WikiEntry>('netease', 'wiki', {account, id}),
            save: entries => musicApi.wiki(list, entries, signal),
            progress: (i, n) => setPending(`正在读取网易云百科 · ${i} / ${n}`),
          })
          signal.throwIfAborted()
          const reason = interrupted ? '连续查询失败，已停止。' : skipWiki.current ? '已停止查询。' : ''
          setWikiSummary(`网易云百科已查询成功 ${saved} / ${total} 首。${reason}缺失项沿用已有资料。`)
          setReadingWiki(false)
          setPending('正在整理曲目与标签…')
        }
      }
      const result = await musicApi.analyze(list, text, mode, turns.slice(-4).map(({question, answer}) =>
        ({question, answer: answer.slice(0, 2000)})), controller.signal)
      if (controller.signal.aborted) return
      setData(result)
      if (!data) setBudget(Math.max(1, Math.ceil(result.model.remaining / 20)))
      if (!initial) {
        setTurns(old => [...old, {question: text, answer: result.answer, online: result.online}])
        setQuery('')
      }
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message)
    } finally {
      if (request.current === controller) {
        request.current = null
        setReadingWiki(false)
        setPending('')
      }
    }
  }

  useEffect(() => {
    void ask('分析歌单', 'local', true)
    return () => { request.current?.abort(); request.current = null }
  }, [])
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [turns, pending, error])

  useEffect(() => {
    const controller = new AbortController()
    const {signal} = controller
    let timer: number
    async function check() {
      const status = await musicApi.queueStatus(signal).catch(() => null)
      if (signal.aborted) return
      setQueue(status)
      timer = window.setTimeout(check, status?.celery ? 15000 : 4000)
    }
    void check()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [])

  const job = data?.job
  const running = job?.state === 'running'
  useEffect(() => {
    if (!running && !data?.model.counts.processing) return
    const timer = window.setInterval(async () => {
      if (request.current || refresh.current) return
      const poll = new AbortController()
      refresh.current = poll
      try {
        const next = await musicApi.tagJob(list, poll.signal)
        if (poll.signal.aborted) return
        if (next?.state !== job?.state || next?.calls !== job?.calls || next?.elapsed_ms !== job?.elapsed_ms ||
            data?.model.counts.processing) {
          const result = await musicApi.analyze(list, '分析歌单', 'local', [], poll.signal)
          if (!poll.signal.aborted) setData(result)
        }
      } catch (e) {
        if (!poll.signal.aborted) setError((e as Error).message)
      } finally {
        if (refresh.current === poll) refresh.current = null
      }
    }, 3000)
    return () => { window.clearInterval(timer); refresh.current?.abort() }
  }, [data, list])

  async function update(action: JobAction) {
    if (!data || request.current) return
    refresh.current?.abort()
    const controller = new AbortController()
    const {signal} = controller
    request.current = controller
    setError('')
    setPending('更新标签')
    try {
      await musicApi.tagJob(list, signal, action, action === 'pause' ? 1 : budget)
      const result = await musicApi.analyze(list, '分析歌单', 'local', [], signal)
      if (!signal.aborted) setData(result)
    } catch (e) {
      if (!signal.aborted) setError((e as Error).message)
    } finally {
      if (request.current === controller) {
        request.current = null
        setPending('')
      }
    }
  }

  if (!data) return <div className="agent-empty" role="status">{error || pending || '正在整理曲目与标签…'}
    {readingWiki && <button className="secondary-button" onClick={() => {
      skipWiki.current = true
      setReadingWiki(false)
      setPending('正在保存已查询的资料…')
    }}>停止查询，使用已有资料</button>}
    {error && <button className="secondary-button" onClick={retry}>刷新曲目并重试</button>}</div>
  const {counts, remaining} = data.model
  const invalid = !queue?.celery || !!pending || !Number.isInteger(budget) || budget < 1 || budget > 5000
  const submit = (text: string) => void ask(text.trim(), online ? 'online' : 'local')
  return <div className="agent-body">
    <Report data={data} />
    <section className="agent-chat">
      <h3>聊聊这张歌单</h3>
      <div ref={log} role="log">
        <p>我整理了 {data.report.total} 首歌。可以问我某首的标签、歌手分布，或一起看看怎么调整曲序。</p>
        {turns.map((turn, i) => <div key={i}>
          <p className="agent-question">{turn.question}</p>
          <small>{turn.online ? '模型解读 · 仅供参考' : '本地分析'}</small>
          <p>{turn.answer}</p>
        </div>)}
        {pending && <p role="status">{pending} · 正在分析…</p>}
        {error && <p role="alert">{error}</p>}
      </div>
      {data.model.notice && <small role="alert">{data.model.notice}</small>}
      <div className="agent-model">
        <small>{wikiSummary}</small>
        <small role="status">{queue === undefined ? '正在检查补全队列…' : queue === null ? '无法检查补全队列' :
          !queue.redis ? 'Redis 未连接' : !queue.celery ? 'Redis 已连接，Celery 未就绪' : 'Redis 和 Celery 已就绪'}
          {queue !== undefined && !queue?.celery && '。请启动后台服务，稍后会自动重查。'}</small>
        {job && <small role="status">{jobs[job.state]} · {job.total} 首 · 已调用 {job.calls} / {job.budget} 次 · {(job.elapsed_ms / 1000).toFixed(1)} 秒
          {job.usage_reports > 0 && ` · ${job.tokens} tokens${job.usage_reports < job.calls ? '（部分）' : ''}`}
          {job.notice && <span role="alert">{job.notice}</span>}</small>}
        {running && <button className="secondary-button" disabled={!!pending} onClick={() => void update('pause')}>暂停后续批次</button>}
        {data.model.configured ? <>
          <small>模型服务 · {data.model.provider}（{data.model.name}）。补全会发送曲名、艺人、专辑及已核实标签，每批最多 20 首，关闭窗口后继续，可能产生费用。</small>
          {!running && <>
            <label>调用预算 <input type="number" min={1} max={5000} value={budget || ''}
              onChange={e => setBudget(Number(e.target.value))} /> 次（含重试）</label>
            {job?.can_resume && <button className="secondary-button"
              disabled={invalid} onClick={() => void update('resume')}>
              {job.calls >= job.budget ? '追加预算并继续' : `继续 · 还可调用 ${job.budget - job.calls} 次`}</button>}
            {remaining > 0 && (!job?.can_resume || job.state === 'error') && <button className="secondary-button" disabled={invalid}
              onClick={() => void update('start')}>用模型补全 {remaining} 首的缺失标签 · 预计 {Math.ceil(remaining / 20)} 次</button>}
            {counts.failed > 0 && <button className="text-button" disabled={invalid}
              onClick={() => void update('retry_failed')}>仅重试失败 {counts.failed} 首</button>}
            {counts.unknown > 0 && <button className="text-button" disabled={invalid}
              onClick={() => void update('retry_unknown')}>重试无法确定 {counts.unknown} 首</button>}
          </>}
          <small>在线提问会另行发送统计、示例、问题和最近 4 轮对话，每次单独计费。</small>
          <button className="text-button" disabled={!!pending} onClick={() => {setTurns([]); setOnline(!online)}}>
            {online ? '切回本地问答' : '开启在线问答'}</button>
        </> : <small>本地分析可用。配置 OpenAI 兼容接口或 TokenHub 后可启用模型。</small>}
      </div>
      <div className="agent-prompts">{['语种分布', '情绪分布', '歌手分布', '曲序建议'].map(prompt =>
        <button disabled={!!pending} key={prompt} onClick={() => submit(prompt)}>{prompt}</button>)}</div>
      <form onSubmit={event => { event.preventDefault(); submit(query) }}>
        <input aria-label="向音乐助手提问" placeholder="第 1 首是什么风格？" value={query}
          disabled={!!pending} onChange={e => setQuery(e.target.value)} maxLength={500} />
        <button aria-label="发送问题" disabled={!query.trim() || !!pending}><Send size={16} /></button>
      </form>
    </section>
  </div>
}

type Props = {cloud: Cloud; selected?: CloudList; loaded: boolean; choose: (list: CloudList) => void; close: () => void}

export function PlaylistAgent({cloud, selected, loaded, choose, close}: Props) {
  const waiting = cloud.syncing || cloud.reading
  return <dialog className="playlist-agent" aria-label="AI 歌单分析" onCancel={close}
    ref={node => { if (node && !node.open) node.showModal() }}>
    <header><Sparkles size={19} /><strong>歌单分析</strong>
      <select aria-label="选择分析歌单" value={selected?.id ?? ''} onChange={e => {
        const list = cloud.lists.find(p => p.id === e.target.value)
        if (list) choose(list)
      }}>
        <option value="" disabled>选择一张网易云歌单</option>
        {cloud.lists.map(list => <option key={list.id} value={list.id}>
          {list.liked_list ? '我喜欢的音乐' : list.name} · {list.count ?? '—'} 首</option>)}
      </select>
      <button aria-label="关闭歌单分析" className="text-button" onClick={close}><X size={20} /></button>
    </header>
    {!selected ? <div className="agent-empty">
      <h2>从一张歌单开始</h2>
      <p>{cloud.lists.length ? '选好歌单后，我会先查询网易云百科，再整理标签和建议。你可以自行决定是否用模型补全。' :
        cloud.syncing ? '正在同步歌单目录…' : '还没有可分析的歌单，请先同步网易云歌单。'}</p>
      {!cloud.lists.length && <button className="secondary-button" disabled={waiting} onClick={cloud.refresh}>重新同步</button>}
    </div> : !loaded || waiting ? <div className="agent-empty" role="status">
      {cloud.progress || '正在读取歌单…'}
      {!waiting && <button className="secondary-button" onClick={cloud.retry}>刷新曲目</button>}
    </div> : <>
      {cloud.progress && <small>{cloud.progress}</small>}
      <Conversation key={cloud.account.id + '/' + selected.id + '/' + selected.version}
        account={cloud.account.id} list={selected} retry={cloud.retry} />
    </>}
  </dialog>
}
