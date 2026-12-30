import { useEffect, useState } from 'react'
import { AudioLines, ChevronRight, ListMusic, RefreshCw } from 'lucide-react'
import { musicApi, type MusicPortrait, type PortraitLabel } from './api'
import type { Cloud } from './Cloud'
import './musicPortrait.css'

type Props = {cloud: Cloud; analyzing: boolean; analyze: (id: string) => void}

function Ranking({title, caption, items, total}: {
  title: string; caption: string; items: PortraitLabel[]; total: number
}) {
  return <section className="portrait-ranking">
    <h3>{title}<small>{caption}</small></h3>
    {items.slice(0, 4).map(({label, count, lists}) =>
      <div className="portrait-rank" key={label} title={label + ' · 分布在 ' + lists + ' 张歌单'}>
        <span>{label}</span><i><b style={{width: (100 * count / total) + '%'}}/></i><small>{count} 首</small>
      </div>)}
    {!items.length && <small>暂时没有可用资料</small>}
  </section>
}

function Overview({data, analyze, cloud}: Props & {data: MusicPortrait}) {
  const {analyzed, pending, unique, stats, empty} = data
  const total = analyzed.length + pending.length
  const [selection, select] = useState('')
  const next = pending.find(item => item.id === selection) ?? pending[0]
  if (!total) return <div className="portrait-callout">
    <p>{empty ? '当前歌单都是空的，添加歌曲后就可以开始分析。' :
      cloud.syncing ? '正在同步歌单目录…' : '还没有歌单资料，请先同步网易云歌单。'}</p>
    <button className="secondary-button" disabled={cloud.syncing} onClick={cloud.refresh}>同步歌单</button>
  </div>

  return <>
    <div className="portrait-coverage">
      <strong>已分析 {analyzed.length} / {total} 张歌单</strong>
      <small>{unique} 首不同歌曲{empty > 0 && ' · 已排除 ' + empty + ' 张空歌单'}</small>
    </div>
    <progress aria-label="歌单分析进度" value={analyzed.length} max={total}/>
    {next ? <div className="portrait-callout">
      <p>{unique ? '当前画像仅基于已分析的歌单。' : '先分析一张歌单，即可生成你的音乐画像。'}
        还有 {pending.length} 张歌单待分析，完成全部分析后，画像能更全面地反映你的音乐偏好。</p>
      <div className="portrait-actions">
        <select aria-label="待分析歌单" value={next.id} onChange={e => select(e.target.value)}>
          {pending.map(item => <option key={item.id} value={item.id}>
            {item.name}{item.count != null && ' · ' + item.count + ' 首'}
          </option>)}
        </select>
        <button className="primary-button" disabled={cloud.syncing} onClick={() => analyze(next.id)}>
          <ListMusic size={15}/>{unique ? '继续分析' : '开始分析'}</button>
      </div>
    </div> : <p className="portrait-done">当前目录中的非空歌单均已分析。</p>}
    {unique > 0 && <>
      <p className="portrait-summary">{data.summary}</p>
      <div className="portrait-grid">
        {([['genre', '常见曲风'], ['mood', '歌曲情绪'], ['language', '歌曲语种']] as const).map(([key, title]) =>
          <Ranking key={key} title={title} caption={stats[key].known + ' 首有标签'}
            items={stats[key].top} total={unique}/>)}
        <Ranking title="常收录的艺人" caption={data.artist_count + ' 组署名'} items={data.artists} total={unique}/>
      </div>
      <small className="portrait-note">条形长度按去重后的全部歌曲计算，同一首歌可有多个标签。标签含推测，歌曲情绪仅描述作品。
        {stats.instrumental.known > 0 && '其中 ' + stats.instrumental.known + ' 首标注为纯音乐。'}</small>
      <details className="portrait-lists">
        <summary>查看歌单摘要 · {analyzed.length}</summary>
        {analyzed.map(item => <button key={item.id} disabled={cloud.syncing} title="重新分析这张歌单"
          onClick={() => analyze(item.id)}>
          <div><strong>{item.name}</strong><small>{[...item.highlights, item.artist].filter(Boolean).join(' · ') || '暂无标签'}</small></div>
          <small>{item.count} 首</small><ChevronRight size={15}/>
        </button>)}
      </details>
    </>}
  </>
}

export function MusicPortraitPanel(props: Props) {
  const {cloud, analyzing} = props
  const [data, setData] = useState<MusicPortrait>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [revision, refresh] = useState(0)
  useEffect(() => {
    if (analyzing) return
    const controller = new AbortController()
    const {signal} = controller
    setLoading(true)
    setError('')
    musicApi.portrait(signal).then(next => { if (!signal.aborted) setData(next) })
      .catch(e => { if (!signal.aborted) setError(e.message) })
      .finally(() => { if (!signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [analyzing, cloud.lists, revision])

  return <section className="portrait" aria-label="音乐画像">
    <header><h2><AudioLines size={21}/>音乐画像</h2>
      <button className="text-button" disabled={loading} onClick={() => refresh(n => n + 1)}>
        <RefreshCw size={13}/>{loading ? '读取中' : '刷新画像'}</button>
    </header>
    {error ? <p role="alert">画像暂时不可用。{error}</p> : data ? <Overview {...props} data={data}/> :
      <p role="status">正在汇总已分析的歌单…</p>}
  </section>
}
