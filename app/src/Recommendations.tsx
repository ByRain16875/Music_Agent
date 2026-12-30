import { useEffect, useRef, useState } from 'react'
import { AudioLines, Ban, BookOpen, Disc3, ListEnd, Moon, Pause, Play, Plus, RefreshCw, Send, Sparkles, Zap } from 'lucide-react'
import { coverUrl, musicApi, type RecoModel, type Track } from './api'
import { context, recommend, requestedCount, type Recommendation } from './recommendationFlow'
import { sameTrack } from './transport'
import './recommendations.css'

type Props = {
  account: string; likes?: Set<string>; recent: Track[]
  turns: Recommendation[]; update: (turns: Recommendation[]) => void
  current: Track | null; playing: boolean; busy: boolean
  play: (track: Track, queue: Track[], restart?: boolean) => void
  append: (track: Track) => void; add: (track: Track) => void
}

const prompts = [
  {Icon: Moon, label: '睡前放松', text: '忙了一天，有点累，想听点舒缓温柔的歌'},
  {Icon: BookOpen, label: '专注学习', text: '准备看书，想听不打扰思路的轻柔纯音乐'},
  {Icon: Zap, label: '跑步提速', text: '跑步需要动力，来几首节奏明快的电子乐'},
]

function Reply({turn, player}: {turn: Recommendation; player: Props}) {
  const tracks = turn.picks.map(p => p.track)
  return <article className="rec-turn">
    <p className="rec-question">{turn.question}</p>
    <div className="rec-meta"><Sparkles size={15}/>{turn.online ? 'AI 选曲' : '本地匹配'}
      {turn.tags.length > 0 && <span>{turn.tags.join(' · ')}</span>}
    </div>
    <p className="rec-answer">{turn.answer}</p>
    {turn.notice && <p className="rec-notice">{turn.notice}本轮使用本地匹配。</p>}
    <div className="rec-meta">
      {tracks.length > 0 && <button className="secondary-button" disabled={player.busy}
        onClick={() => player.play(tracks[0], tracks, true)}><Play size={12} fill="currentColor"/>播放全部 · {tracks.length} 首</button>}
      {tracks.length < turn.count && <span>本轮匹配 {tracks.length} / {turn.count} 首</span>}
      {turn.wiki && <span>{turn.wiki}</span>}
    </div>
    <div className="rec-songs">
      {turn.picks.map(({track, reason, tags, sources}, index) => {
        const current = sameTrack(player.current, track)
        const active = current && player.playing
        const wiki = Object.values(sources).includes('网易云百科')
        const hint = Object.entries(tags).map(([k,v]) => v.join('、') + ' · ' + sources[k as keyof typeof sources]).join('\n')
        return <section key={track.id} className="rec-song">
          <button className="rec-cover" disabled={player.busy} aria-label={(active ? '暂停' : '播放') + track.title}
            onClick={() => player.play(track, tracks)}>
            {track.cover_url ? <img alt="" src={coverUrl(track.cover_url)} loading="lazy" onError={e => {e.currentTarget.hidden = true}}/> : <Disc3/>}
            {active ? <Pause size={17} fill="currentColor"/> : <Play size={16} fill="currentColor"/>}
          </button>
          <div className="rec-name"><strong title={track.title}>{index + 1}. {track.title}</strong>
            <small title={track.artist}>{track.artist}</small></div>
          <button className="text-button" disabled={player.busy || current} title="加入播放队列"
            aria-label={'加入队列 ' + track.title} onClick={() => player.append(track)}><ListEnd size={17}/></button>
          <button className="text-button" title="加入歌单" aria-label={'加入歌单 ' + track.title}
            onClick={() => player.add(track)}><Plus size={17}/></button>
          <p>{reason}</p>
          {hint && <small title={hint}>{wiki && <b>网易云百科</b>}{Object.values(tags).flat().slice(0, 5).join(' · ')}</small>}
        </section>
      })}
    </div>
  </article>
}

export function Recommendations(props: Props) {
  const {account, turns, update} = props
  const [model, setModel] = useState<RecoModel>()
  const [online, setOnline] = useState(false)
  const [retry, setRetry] = useState(0)
  const [count, setCount] = useState(turns.at(-1)?.count ?? 6)
  const [text, setText] = useState('')
  const [pending, setPending] = useState('')
  const [progress, setProgress] = useState('')
  const [error, setError] = useState('')
  const [reading, setReading] = useState(false)
  const skip = useRef(false)
  const request = useRef<AbortController | null>(null)
  const log = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const controller = new AbortController()
    musicApi.recommendationSettings(controller.signal).then(config => {
      if (controller.signal.aborted) return
      setModel(config)
      setOnline(config.configured && sessionStorage.getItem('rec-mode:' + account) !== 'local')
    }).catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => {controller.abort(); request.current?.abort()}
  }, [account, retry])
  useEffect(() => {
    const last = log.current?.lastElementChild as HTMLElement | undefined
    if (last && log.current) log.current.scrollTop = last.offsetTop - 8
  }, [turns, pending, error])

  async function submit(message: string) {
    if (request.current || !message.trim()) return
    const controller = new AbortController()
    request.current = controller
    skip.current = false
    setError('')
    setPending(message)
    const size = requestedCount(message, count)
    try {
      const reply = await recommend(account, {
        message, count: size, mode: online ? 'online' : 'local', ...context(turns),
        liked: [...(props.likes ?? [])].slice(0, 500),
        recent: props.recent.flatMap(t => t.netease_id ? [t.netease_id] : []).slice(0, 50),
      }, controller.signal, () => skip.current, (status, wiki) => {
        setProgress(status)
        setReading(!!wiki)
      })
      if (!controller.signal.aborted) {
        update([...turns, reply])
        setText('')
        setCount(size)
      }
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message)
    } finally {
      if (request.current === controller) {
        request.current = null
        setPending('')
        setReading(false)
      }
    }
  }

  return <section className="rec-page" aria-label="智能歌曲推荐">
    <div className="rec-head"><h1><AudioLines size={21}/>智能歌曲推荐</h1>
      {!!turns.length && <button className="text-button" disabled={!!pending}
        onClick={() => { update([]); setError(''); setText(''); input.current?.focus() }}>新对话</button>}
    </div>
    <div ref={log} role="log" className="rec-log">
      {!turns.length && !pending && <div className="rec-welcome">
        <div className="rec-wave" aria-hidden="true">{[6,12,23,16,8,21,44,28,54,34,16,24,10,17,7].map((h,i) =>
          <i key={i} style={{height:h}}/>)}</div>
        <h2>此刻，想听点什么？</h2>
        <p>说说你的心情、场景或喜欢的曲风。我会从你在声线里听过或浏览过的网易云歌曲中挑选。</p>
        <div>{prompts.map(({Icon, label, text}) => <button key={label} className="secondary-button"
          onClick={() => {setText(text); input.current?.focus()}}><Icon size={15}/>{label}</button>)}</div>
      </div>}
      {turns.map((turn, i) => <Reply key={i} turn={turn} player={props}/>)}
      {pending && <div><p className="rec-question">{pending}</p><div role="status" className="rec-meta">
        <Sparkles size={16}/>{progress}
        {reading && <button className="text-button" onClick={() => {skip.current = true; setReading(false)}}>跳过剩余百科</button>}
      </div></div>}
      {error && <p role="alert" className="rec-notice">{error}
        {!model && <button className="text-button" onClick={() => {setError(''); setRetry(n => n + 1)}}>重试</button>}
      </p>}
    </div>
    <form className="rec-compose" onSubmit={e => {e.preventDefault(); void submit(text.trim())}}>
      <div className="rec-controls">
        <select aria-label="推荐模式" value={online ? 'online' : 'local'} disabled={!!pending || !model?.configured}
          onChange={e => {
            setOnline(e.target.value === 'online')
            sessionStorage.setItem('rec-mode:' + account, e.target.value)
          }}>
          <option value="online">AI 选曲</option><option value="local">本地匹配</option>
        </select>
        <select aria-label="推荐数量" value={count} disabled={!!pending} onChange={e => setCount(Number(e.target.value))}>
          {Array.from({length:12},(_,i) => <option key={i} value={i+1}>{i+1} 首</option>)}
        </select>
        {!!turns.length && <button type="button" className="text-button" disabled={!!pending}
          onClick={() => void submit('按刚才的需求换一批')}><RefreshCw size={13}/>换一批</button>}
      </div>
      <div className="rec-input">
        <input ref={input} value={text} maxLength={500} disabled={!!pending} aria-label="描述听歌需求"
          placeholder={turns.length ? '继续调整，如「再轻快一点，换成粤语」' : '比如「下班路上有点疲惫，想听 5 首轻快的民谣」'}
          onChange={e => setText(e.target.value)}/>
        {pending ? <button type="button" onClick={() => request.current?.abort()}><Ban size={14}/>停止</button> :
          <button type="submit" disabled={!text.trim() || !model}><Send size={14}/>{online ? 'AI 推荐' : '推荐'}</button>}
      </div>
      <small>{online ? (model?.provider + ' · ' + model?.name + '　发送需求、最近 4 轮对话和候选曲目资料，每轮最多调用 2 次，可能计费。') :
        (model?.notice || (model && !model.configured ? '未配置模型。' : '')) + '本地匹配不调用大模型。'} 仅补查缺失的网易云百科。</small>
    </form>
  </section>
}
