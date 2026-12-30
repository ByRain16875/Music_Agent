import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ListMusic, RefreshCw } from 'lucide-react'
import { call, coverUrl, musicApi, providerNames, type PlatformList, type PlatformSong, type Provider, type Track } from './api'

type Account = { id: string; name: string }
type Login = { image: string; attempt: string }
type Check = { state: 'waiting' | 'scanned' | 'expired' } | { state: 'confirmed'; account: Account; saved: boolean }
type Page<T> = { items: T[]; next: number | null }
type Props = {
  query: string
  children: (tracks: Track[]) => ReactNode
}

function PlatformAccount({provider, query, children}: Props & {provider: Provider}) {
  const [account, setAccount] = useState<Account | null>(null)
  const [checking, setChecking] = useState(true)
  const [channel, setChannel] = useState('')
  const [qr, setQr] = useState<Login>()
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [selected, select] = useState<PlatformList>()
  const name = providerNames[provider]
  useEffect(() => {
    let cancelled = false
    setChecking(true)
    setError('')
    call<Account | null>(provider, 'status').then(value => {
      if (!cancelled) setAccount(value)
    }).catch(e => { if (!cancelled) { setAccount(null); setError(e.message) } })
      .finally(() => { if (!cancelled) setChecking(false) })
    return () => { cancelled = true }
  }, [provider, retry])

  useEffect(() => {
    if (!channel) return
    let cancelled = false
    let timer: number
    let attempt = ''
    setError('')
    setNotice('正在获取二维码…')
    const fail = (e: Error) => {
      if (!cancelled) { setError(e.message); setChannel(''); setNotice(''); setQr(undefined) }
    }
    async function poll() {
      const result = await call<Check>(provider, 'check', { attempt })
      if (cancelled) return
      if (result.state === 'expired') throw new Error('二维码已过期或已取消，请重新获取')
      if (result.state === 'confirmed') {
        attempt = ''
        setAccount(result.account)
        setChannel('')
        setQr(undefined)
        setNotice(result.saved ? '' : '本机加密存储不可用，关闭应用后需重新连接。')
        return
      }
      if (result.state === 'scanned') setNotice('已扫码，请在手机上确认')
      timer = window.setTimeout(() => poll().catch(fail), 2500)
    }
    const start = async () => {
      const login = await call<Login>(provider, 'start', {channel})
      if (cancelled) {
        await call(provider, 'cancel', {attempt: login.attempt})
        return
      }
      attempt = login.attempt
      setQr(login)
      setNotice('请用' + (channel === 'wechat' ? '微信' : provider === 'qq' ? '手机 QQ' : name + ' App') + ' 扫码')
      timer = window.setTimeout(() => poll().catch(fail), 2000)
    }
    timer = window.setTimeout(() => start().catch(fail), 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
      if (attempt) void call(provider, 'cancel', {attempt}).catch(() => {})
    }
  }, [provider, channel, name])

  const disconnect = async () => {
    try {
      await call(provider, 'disconnect')
      setAccount(null)
      select(undefined)
      setNotice('')
      setError('')
    } catch (e) { setError((e as Error).message) }
  }
  if (checking) return <p role="status">正在检查{name}登录状态…</p>
  const list = query ? undefined : selected
  return <>
    <div className="platform-panel">
      <div className="platform-actions">
        <strong>{account ? account.name + ' · ' + account.id : '连接' + name}</strong>
        {account && <button className="text-button" onClick={() => { select(undefined); setRetry(n => n + 1) }}>
          <RefreshCw size={14} />刷新歌单</button>}
        {(account || error) && !channel && <button className="text-button" onClick={disconnect}>断开连接</button>}
      </div>
      {!account && !channel && <>
        <p>{'在上方搜索平台歌曲，扫码后还可读取自建和收藏的歌单。'}</p>
        <div className="library-actions">
          <button className="secondary-button" onClick={() => setChannel('app')}>{provider === 'qq' ? '手机 QQ 扫码' : '扫码连接'}</button>
          {provider === 'qq' && <button className="secondary-button" onClick={() => setChannel('wechat')}>微信扫码</button>}
          {error && <button className="text-button" onClick={() => setRetry(n => n + 1)}>重新检查</button>}
        </div>
      </>}
      {qr && <img src={qr.image} alt={name + '登录二维码'} className="platform-qr" />}
      {notice && <p role="status">{notice}</p>}
      {channel && <button className="text-button" onClick={() => { setChannel(''); setQr(undefined); setNotice('') }}>取消扫码</button>}
      {error && <p role="alert">{error}</p>}
    </div>
    {(account || query) && <LibraryPages key={JSON.stringify([account?.id, query, list?.id])}
      provider={provider} query={query} list={list} select={select}>{children}</LibraryPages>}
  </>
}

function LibraryPages({provider, query, list, select, children}: Props & {
  provider: Provider; list?: PlatformList; select: (item?: PlatformList) => void
}) {
  const [lists, setLists] = useState<PlatformList[]>([])
  const [tracks, setTracks] = useState<Track[]>([])
  const [next, setNext] = useState<number | null>(0)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const alive = useRef(false)
  const songs = !!list || !!query

  async function load(offset: number | null) {
    setBusy(true)
    setError('')
    try {
      if (!songs && offset != null) {
        const page = await call<Page<PlatformList>>(provider, 'playlists', {offset})
        if (!alive.current) return
        setLists(old => [...new Map([...old, ...page.items].map(p => [p.id, p])).values()])
        setNext(page.next)
        return
      }
      if (offset == null) return
      const page = await call<Page<PlatformSong>>(provider, query ? 'search' : 'tracks', {list, query, offset})
      if (!alive.current) return
      if (page.next != null && page.next <= offset) throw new Error('平台返回的分页位置无效，请重新打开歌单')
      const rows = page.items.length ? await musicApi.platformTracks(provider, page.items) : []
      if (!alive.current) return
      setTracks(old => [...new Map([...old, ...rows].map(t => [t.id, t])).values()])
      setNext(page.next)
    } catch (e) {
      if (alive.current) setError((e as Error).message)
    } finally {
      if (alive.current) setBusy(false)
    }
  }

  useEffect(() => {
    alive.current = true
    const timer = window.setTimeout(() => void load(0), query ? 400 : 0)
    return () => { alive.current = false; window.clearTimeout(timer) }
  }, [])

  return <>
    <div className="platform-actions">
      {list && <button className="text-button" onClick={() => select()}>返回歌单</button>}
      <h3>{query ? '搜索结果 · ' + query : list?.name ?? '我的平台歌单'}</h3>
    </div>
    {songs ? <>
      <p className="platform-hint">已读取 {tracks.length} 首{list && '，跳过重复和无法读取的曲目'}。此处仅浏览歌曲资料。</p>
      {!!tracks.length && children(tracks)}
    </> : <div className="playlist-grid">{lists.map(item =>
      <button className="playlist-card" key={item.id} onClick={() => select(item)}>
        <span className="playlist-art"><ListMusic size={22} />
          {item.cover && <img src={item.cover} alt="" loading="lazy" referrerPolicy="no-referrer"
            onError={e => { e.currentTarget.hidden = true }} />}</span>
        <strong>{item.name}</strong><small>{item.owned ? '自建' : '收藏'}{item.count != null && ' · ' + item.count + ' 首'}</small>
      </button>)}</div>}
    {busy && <div className="empty-state" role="status">正在读取{songs ? '歌曲' : '歌单'}…</div>}
    {!busy && !error && !(songs ? tracks : lists).length && <div className="empty-state">{songs ? '没有找到歌曲' : '本页没有歌单'}</div>}
    {error && <p role="alert">{error}</p>}
    {!busy && next != null && <button className="secondary-button" onClick={() => load(next)}>{error ? '重试' : '加载更多'}</button>}
  </>
}

export function PlatformLibrary(props: Props) {
  const [provider, setProvider] = useState<Provider>('qq')
  if (!window.desktop?.music) return <p>请在声线桌面端连接音乐平台。</p>
  return <div className="platform-library">
    <div className="library-actions">
      {(['qq', 'kugou'] as const).map(id =>
        <button className="secondary-button" key={id} aria-pressed={provider === id}
          onClick={() => setProvider(id)}>{providerNames[id]}</button>)}
    </div>
    <PlatformAccount key={provider} provider={provider} {...props} />
  </div>
}
