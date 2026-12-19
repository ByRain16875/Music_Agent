import { useState, type ReactNode } from 'react'
import { ArrowLeft, ArrowUpRight, Disc3, Play } from 'lucide-react'
import { coverUrl, type Detail, type Entry, type EntryRef } from './api'
import { Genres, ListeningStats, Description } from './MusicInfo'
import './directory.css'

type Visit = (entry: EntryRef) => void

function Artwork({ item }: { item: Entry }) {
  const [failed, setFailed] = useState<string[]>([])
  const url = [item.cover_url, item.cover_fallback].find(src => src && !failed.includes(src))
  return <span className={'entry-art ' + item.kind}>
    {url ? <img src={coverUrl(url)} alt="" loading="lazy" onError={() => setFailed(prev => [...prev, url])} />
      : item.kind === 'artist' ? Array.from(item.name)[0] : <Disc3 />}
  </span>
}

export function Entries({ items, visit }: { items: Entry[]; visit: Visit }) {
  return <div className="entry-grid">{items.map(item =>
    <button key={item.id} onClick={() => visit(item)} title={item.name}>
      <Artwork item={item} />
      <span><strong>{item.name}</strong><small>{[
        item.kind === 'artist' ? '歌手' : '专辑', item.artist, item.date?.slice(0, 4), item.total + ' 首'
      ].filter(Boolean).join(' · ')}</small></span>
      <ArrowUpRight size={16} />
    </button>)}</div>
}

const categoryNames: Record<string, string> = { Group: '组合', Person: '个人', Album: '专辑', Soundtrack: '原声带', Live: '现场', Compilation: '合集', Remix: '混音' }

export function DirectoryPage({ detail, visit, back, play, disabled, children }: {
  detail: Detail; visit: Visit; back: () => void; play: () => void; disabled: boolean; children: ReactNode
}) {
  const {item, related, tracks, info} = detail
  const artist = item.kind === 'artist'
  const playable = tracks.filter(t => t.playable).length
  const category = item.category?.split(' + ').map(c => categoryNames[c] ?? c).join(' · ')
  return <section className="directory-page">
    <button className="secondary-button" onClick={back}><ArrowLeft size={15} />返回</button>
    <header className={'entry-hero ' + item.kind}>
      <Artwork key={item.id} item={item} />
      <div>
        <span className="eyebrow">{artist ? '歌手' : '专辑'}</span>
        <h1>{item.name}</h1>
        {!artist && <div className="album-by">{related.length ? related.map(a =>
          <button key={a.id} onClick={() => visit(a)}>{a.name}</button>) : item.artist}</div>}
        <small>{[category, item.date, item.country, info?.language, info?.company, item.total + ' 首', playable + ' 首可播放'].filter(Boolean).join(' · ')}</small>
        {info && <><Genres info={info} /><ListeningStats info={info} album={!artist} /></>}
        <button className="primary-button" disabled={disabled || !playable} onClick={play}>
          <Play size={14} fill="currentColor" />播放可用歌曲
        </button>
      </div>
    </header>
    <Description key={item.id} text={info?.description || item.description}
      source={info?.description_source || 'MusicBrainz'} title={artist ? '歌手简介' : '专辑介绍'} />
    {artist && related.length > 0 && <><h2>相关专辑</h2><Entries items={related} visit={visit} /></>}
    <h2>{artist ? '全部歌曲' : '专辑曲目'}</h2>
    {children}
  </section>
}
