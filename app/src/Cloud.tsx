import { createContext, useEffect, useRef, useState } from 'react'
import type { AudioSource } from './audioSources'
import { call, media, musicApi, type Account, type Login, type CloudList, type MediaInfo, type PlatformList, type PlatformSong, type Track } from './api'

type Page<T> = { items: T[]; next: number | null; tags?: string[] }
type Change = {
  op: 'create' | 'rename' | 'delete' | 'add' | 'remove' | 'subscribe' | 'unsubscribe' | 'like' | 'unlike'
  id?: string; song?: string; name?: string
}
export const MediaContext = createContext<{info?: MediaInfo; sourceFor: (t: Track) => AudioSource; open: (t: Track) => void}>({open: () => {}, sourceFor: () => 'none'})

export function useCloud(login: Login, id: string, show: (tracks: Track[]) => void, pauseAutoRefresh = false) {
  const profileId = login.account.id
  const [account, setAccount] = useState<Account>(login.account)
  const [likes, setLikes] = useState<Set<string>>()
  const [likesError, setLikesError] = useState('')
  const likesVersion = useRef(0)
  const changing = useRef(false)
  const refreshList = useRef('')
  const [progress, setProgress] = useState('')
  const [reading, setReading] = useState(false)
  const [online, setOnline] = useState(false)
  const [lists, setLists] = useState<CloudList[]>([])
  const [refresh, setRefresh] = useState(0)
  const [revision, setRevision] = useState(0)
  const loaded = useRef(false)
  const lastProfileRefresh = useRef(login.offline ? -1 : 0)
  const [message, setMessage] = useState('')
  const [writing, setWriting] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [error, setError] = useState('')
  const [invalid, setInvalid] = useState('')
  useEffect(() => {
    if (!window.desktop?.music) return
    let cancelled = false
    const token = sessionStorage.getItem('session')
    const active = () => !cancelled && token === sessionStorage.getItem('session')
    async function sync() {
      setSyncing(true)
      setMessage('')
      setError('')
      const account = profileId
      if (!loaded.current) {
        const cached = await musicApi.cloudLists(account)
        if (!active()) return
        setLists(cached)
        loaded.current = true
      }
      if (refresh !== lastProfileRefresh.current) {
        const profile = await call<Account>('netease', 'status')
        if (!active()) return
        if (profile?.id !== account) throw new Error('网易云账号已切换')
        setAccount(profile)
        lastProfileRefresh.current = refresh
      }
      const remote = new Map<string, PlatformList>()
      let offset: number | null = 0
      while (active() && offset !== null) {
        const page: Page<PlatformList> = await call('netease', 'playlists', {account, offset})
        if (page.next != null && page.next <= offset) throw new Error('歌单分页异常')
        for (const list of page.items) remote.set(list.id, list)
        offset = page.next
      }
      if (!active()) return
      const lists = await musicApi.index(account, [...remote.values()], invalid)
      if (!active()) return
      setLists(lists)
      setOnline(true)
      setMessage('已更新 ' + lists.length + ' 个歌单目录，打开时读取曲目')
      setInvalid('')
    }
    const timer = window.setTimeout(() => void sync().catch(e => {
      if (active()) { setOnline(false); setMessage('本次同步未完成，仍可查看已保存的歌单'); setError(e.message) }
    }).finally(() => { if (active()) setSyncing(false) }), 100)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [refresh, profileId, revision])

  useEffect(() => {
    const version = ++likesVersion.current
    void call<string[]>('netease', 'likes', { account: profileId }).then(ids => {
      if (version !== likesVersion.current) return
      setLikes(previous => {
        const old = previous && [...previous]
        return old?.length === ids.length && ids.every((id, i) => old[i] === id) ? previous : new Set(ids)
      })
      setLikesError('')
    }).catch(() => {
      if (version === likesVersion.current) setLikesError('网易云喜欢列表同步失败，请重新同步')
    })
    return () => { likesVersion.current++ }
  }, [refresh, profileId])

  useEffect(() => {
    let last = Date.now()
    const onFocus = () => {
      if (pauseAutoRefresh || Date.now() - last < 30000 || changing.current || reading || syncing) return
      last = Date.now()
      setRefresh(n => n + 1)
    }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [reading, syncing, pauseAutoRefresh])

  const selected = lists.find(p => p.id === id)
  useEffect(() => {
    if (!id || !selected || syncing) { setReading(false); return }
    const session = sessionStorage.getItem('session')
    let cancelled = false
    const active = () => !cancelled && session === sessionStorage.getItem('session')
    async function load(list: CloudList) {
      setReading(true)
      setProgress('正在读取歌单…')
      show([])
      const old = await musicApi.snapshot(profileId, list.id)
      if (!active()) return
      let notice = online ? '' : '平台离线，已显示上次保存的曲目'
      const force = refreshList.current === list.id
      refreshList.current = ''
      if (online && (force || !old || old.tags == null || !list.version || old.version !== list.version ||
          (list.count != null && old.track_ids.length !== list.count))) {
        try {
          const tracks: Track[] = []
          let tags: string[] = []
          let offset: number | null = 0
          while (active() && offset != null) {
            setProgress('正在读取歌曲 · ' + tracks.length + ' 首')
            const page: Page<PlatformSong> = await call('netease', 'tracks', {account: profileId, list, offset})
            if (!active()) return
            if (page.next != null && page.next <= offset) throw new Error('歌曲分页异常')
            if (page.tags) tags = page.tags
            if (page.items.length) tracks.push(...await musicApi.platformTracks('netease', page.items))
            offset = page.next
          }
          if (!active()) return
          if (list.count != null && list.count !== tracks.length) throw new Error('平台返回的歌曲不完整')
          await musicApi.sync(profileId, list, tracks.map(t => t.id), tags)
          if (active()) { show(tracks); setProgress(tracks.length ? '' : '歌单暂无歌曲') }
          return
        } catch (error) {
          if (!old) throw error
          notice = (error as Error).message + '，已显示上次保存的曲目'
        }
      }
      if (!active()) return
      if (!old) throw new Error('本机尚未保存此歌单，请联网后重试')
      const tracks = await musicApi.resolve(old.track_ids)
      if (active()) { show(tracks); setProgress(notice || (tracks.length ? '' : '歌单暂无歌曲')) }
    }
    void load(selected).catch(e => { if (active()) setProgress(e.message) })
      .finally(() => { if (active()) setReading(false) })
    return () => { cancelled = true }
  }, [id, selected, profileId, online, syncing, show])
  useEffect(() => { if (!id) { refreshList.current = ''; setReading(false); setProgress('') } }, [id])

  async function change(label: string, change: Change) {
    const like = change.op === 'like' || change.op === 'unlike'
    if (like ? !likes || likesError : !online) throw Error('网易云未连接，请先重新同步')
    if (changing.current || !window.confirm('确认在网易云账号「' + account.name + '」' + label + '？')) return
    changing.current = true
    setWriting(true)
    setError('')
    try {
      const result = await call<true | string>('netease', 'change', {account: account.id, ...change})
      if (like) {
        likesVersion.current++
        setLikesError('')
        setLikes(previous => {
          const ids = new Set(previous)
          if (change.op === 'like') return new Set([change.song!, ...ids])
          ids.delete(change.song!)
          return ids
        })
      }
      if (change.op === 'create' && change.song) {
        if (typeof result !== 'string') throw Error('未收到新歌单编号')
        try { await call('netease', 'change', { account: account.id, op: 'add', id: result, song: change.song }) }
        catch { setRevision(n => n + 1); throw Error('歌单已创建，歌曲添加未确认') }
      }
      if (change.op === 'add' || change.op === 'remove') {
        setInvalid(old => old && old !== change.id ? '*' : change.id!)
      }
      setRevision(n => n + 1)
      return true
    } catch (e) { setError((e as Error).message + '。请刷新网易云歌单确认结果后再操作。'); throw e }
    finally { changing.current = false; setWriting(false) }
  }
  return { account, lists, likes, likesError, online, change, message, writing, syncing, error, reading, progress,
    retry: () => { refreshList.current = id; setSyncing(true); setRefresh(n => n + 1) },
    refresh: () => setRefresh(n => n + 1) }
}

export type Cloud = ReturnType<typeof useCloud>

export function CloudPanel({cloud, open}: {cloud: Cloud; open: (list: CloudList) => void}) {
  const [name, setName] = useState('')
  const [id, setId] = useState('')
  const [selected, select] = useState('')
  const list = cloud.lists.find(p => p.id === selected)
  const submit = async (label: string, payload: Change) => {
    if (await cloud.change(label, payload).catch(() => false)) { setName(''); setId(''); select('') }
  }
  return <section className="platform-panel">
    <div className="platform-actions">
      <strong>网易云 · 歌单同步</strong>
      <button className="text-button" disabled={cloud.syncing || cloud.writing} onClick={cloud.refresh}>重新同步</button>
    </div>
    {cloud.message && <p role="status">{cloud.message}</p>}
    {cloud.error && <p role="alert">{cloud.error}</p>}
    {cloud.account && <fieldset className="cloud-edit" disabled={cloud.writing || cloud.syncing || !cloud.online}>
      <div className="create-list">
        <select value={selected} aria-label="管理网易云歌单" onChange={e => select(e.target.value)}>
          <option value="">新建 / 收藏网易云歌单</option>
          {cloud.lists.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        {list && <button className="text-button" onClick={() => open(list)}>查看歌曲</button>}
        {(!list || list.editable) && <>
          <input aria-label="网易云歌单名" placeholder="歌单名" maxLength={40} value={name} onChange={e => setName(e.target.value)} />
          <button className="text-button" disabled={!name.trim()} onClick={() => submit(list ?
            '将「' + list.name + '」改为「' + name + '」' : '新建私密歌单「' + name + '」',
            {op: list ? 'rename' : 'create', id: list?.id, name: name.trim()})}>{list ? '改名' : '新建私密歌单'}</button>
        </>}
        {list?.editable && <button className="text-button danger" onClick={() =>
          submit('删除歌单「' + list.name + '」，此操作可能无法撤销', {op:'delete', id:list.id})}>删除歌单</button>}
        {list && !list.owned && <button className="text-button" onClick={() =>
          submit('取消收藏「' + list.name + '」', {op:'unsubscribe', id:list.id})}>取消收藏</button>}
      </div>
      {!list && <div className="create-list">
        <input aria-label="歌单 ID" placeholder="网易云歌单 ID" maxLength={20} value={id} onChange={e => setId(e.target.value)} />
        <button className="text-button" disabled={!/^[1-9][0-9]*$/.test(id)} onClick={() =>
          submit('收藏歌单 ' + id, {op:'subscribe', id})}>收藏歌单</button>
      </div>}
    </fieldset>}
  </section>
}

type Options = {info?: MediaInfo; update: (v: MediaInfo) => void}
export function CachePanel({info, update}: Options) {
  const [message, setMessage] = useState('')
  if (!info) return <p>请在声线桌面端管理媒体缓存。</p>
  async function run(action: string, params?: object) {
    setMessage('')
    try {
      const result = await media(action, null, params)
      if (result) { update(result); setMessage('缓存设置已更新') }
    } catch (e) { setMessage((e as Error).message) }
  }
  return <section className="platform-panel">
    <strong>本机媒体缓存 · {(info.bytes / 1048576).toFixed(2)} MB</strong>
    <p>{info.root}　<button className="text-button" onClick={() => run('choose')}>选择目录</button></p>
    <p>新副本和歌词写入所选目录，旧副本继续受管。超出容量时先清理最近最少使用的内容。歌曲资料和公共封面单独保存。</p>
    <form className="create-list" key={info.capacity + '-' + info.days} onSubmit={e => {
      e.preventDefault()
      const form = new FormData(e.currentTarget)
      void run('configure', { capacity: Number(form.get('capacity')), days: Number(form.get('days')) })
    }}>
      <label>容量 GB <input name="capacity" type="number" required min={1} max={500} defaultValue={info.capacity} /></label>
      <label>保留天数 <input name="days" type="number" required min={1} max={365} defaultValue={info.days} /></label>
      <button className="secondary-button">保存并清理</button>
      <button type="button" className="text-button" onClick={() => {
        if (confirm('清除本账号的受管音频副本和歌词？原始文件及其关联将保留。')) void run('clear')
      }}>清空缓存</button>
    </form>
    <p role="status">{message}</p>
  </section>
}

export function SourceDialog({ track, route, info, update, cloud, close, play, next }: Options & {
  track: Track; route: AudioSource; cloud: Cloud; close: () => void; play: () => void; next?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [copy, setCopy] = useState(false)
  const [list, setList] = useState('')
  const id = track.netease_id!
  const source = info?.sources[id]
  const selected = cloud.lists.find(p => p.id === list)
  async function run(action: string) {
    setBusy(true)
    setMessage('')
    try {
      if (action === 'open' || action === 'web') {
        await media(action, id)
        close()
        return
      }
      const result = await media(action, id, {copy, track: track.id})
      if (result) update(result)
    } catch (e) { setMessage((e as Error).message) }
    finally { setBusy(false) }
  }
  function write(label: string, change: Change) {
    void cloud.change(label, change).then(done => { if (done) close() }).catch(e => setMessage(e.message))
  }
  return <dialog className="list-dialog source-dialog" ref={el => { if (el && !el.open) el.showModal() }} onCancel={close}>
    <span className="eyebrow">网易云音乐 · {id}</span><h3>{track.title} · {track.artist}</h3>
    <p>{source?.available ? source.format.toUpperCase() + (source.cached ? ' · 已缓存离线副本' : ' · 已关联本地文件') :
      route === 'netease' ? '将使用已连接的网易云账号播放，完整播放或试听由平台决定。' :
      '请检查网易云连接，或关联有权播放的本地音频。'}</p>
    {route === 'none' && next && <button className="primary-button" onClick={next}>跳过，播放可用歌曲</button>}
    {route !== 'none' && <button className="primary-button" onClick={play}>{route === 'local' ? '在声线播放' : '使用网易云播放'}</button>}
    <div className="platform-actions">
      <button className="text-button" onClick={() => run('open')}>打开网易云客户端</button>
      <button className="text-button" onClick={() => run('web')}>官方网页</button>
    </div>
    <label><input type="checkbox" checked={copy} onChange={e => setCopy(e.target.checked)} /> 我有权复制此文件，保存离线副本</label>
    <button className="secondary-button" disabled={busy} onClick={() => run('bind')}>{source ? '更换' : '关联'}本地音频 · 最大 128 MB</button>
    {source && <button className="text-button" disabled={busy} onClick={() => {
      if (window.confirm('解除关联并清理这首歌的缓存副本？源文件将保留。')) void run('forget')
    }}>解除关联</button>}
    {cloud.account && <fieldset className="cloud-edit" disabled={busy || cloud.writing || !cloud.online}>
      <p>网易云账号 · {cloud.account.name}</p>
      <div className="create-list">
        <select value={list} aria-label="目标网易云歌单" onChange={e => setList(e.target.value)}>
          <option value="">选择自建歌单</option>
          {cloud.lists.filter(p => p.editable).map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        {selected && [false, true].map(remove => <button key={String(remove)} className="text-button" onClick={() =>
          write((remove ? '从' : '向') + '「' + selected.name + '」' + (remove ? '移除' : '添加') + '《' + track.title + '》',
            { op: remove ? 'remove' : 'add', id: list, song: id })}>{remove ? '移除歌曲' : '添加歌曲'}</button>)}
      </div>
      {cloud.likes && !cloud.likesError && <button className="text-button" onClick={() => {
        const liked = cloud.likes!.has(id)
        write((liked ? '取消喜欢' : '喜欢') + '《' + track.title + '》', {op:liked ? 'unlike' : 'like', song:id})
      }}>{cloud.likes.has(id) ? '取消喜欢' : '网易云喜欢'}</button>}
    </fieldset>}
    {message && <p role="alert">{message}</p>}
    <button className="text-button" onClick={close}>关闭</button>
  </dialog>
}
