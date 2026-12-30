import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { Account, Login } from './api'

export function Avatar({ account }: { account: Account }) {
  const [failed, setFailed] = useState('')
  return <div className="avatar">{account.avatar && failed !== account.avatar
    ? <img src={account.avatar} referrerPolicy="no-referrer" alt={account.name + '的头像'} onError={() => setFailed(account.avatar!)} />
    : Array.from(account.name)[0]}</div>
}

export function Access({ children }: { children: (login: Login, logout: () => void) => ReactNode }) {
  const [login, setLogin] = useState<Login>()
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [image, setImage] = useState('')
  const [attempt, retry] = useState(0)
  const reset = () => { sessionStorage.removeItem('session'); setLogin(undefined); retry(n => n + 1) }
  const signingOut = useRef(false)
  const logout = async () => {
    if (signingOut.current) return
    signingOut.current = true
    sessionStorage.removeItem('session')
    setLogin(undefined)
    setNotice('正在退出登录…')
    try {
      const result = await window.desktop?.workspace('logout')
      if (result?.error) throw Error(result.error)
      reset()
    } catch {
      setError('退出登录未完成，请检查系统加密存储后重试')
    } finally { signingOut.current = false }
  }
  useEffect(() => {
    const expired = () => { void logout() }
    window.addEventListener('expired', reset)
    window.addEventListener('cloud-expired', expired)
    return () => {
      window.removeEventListener('expired', reset)
      window.removeEventListener('cloud-expired', expired)
    }
  }, [])
  useEffect(() => {
    const desktop = window.desktop
    if (!desktop) { setError('请使用声线桌面端扫码登录网易云音乐。'); return }
    let alive = true
    let key: string | undefined
    let timer: number
    setError('')
    setImage('')
    setNotice('正在检查网易云登录状态…')
    async function run(action: 'restore' | 'start' | 'check'): Promise<void> {
      const result = await desktop!.workspace(action, key)
      if (!alive) {
        if (result.attempt) void desktop!.workspace('cancel', result.attempt)
        return
      }
      if (result.error) throw Error(result.error)
      if (result.token && result.owner && result.account) {
        key = undefined
        setImage('')
        sessionStorage.setItem('session', result.token)
        setLogin({ owner: result.owner, account: result.account, offline: !!result.offline })
        return
      }
      if (action === 'restore') {
        setNotice('正在获取登录二维码…')
        return run('start')
      }
      if (action === 'start') {
        if (!result.image || !result.attempt) throw Error('获取二维码失败')
        key = result.attempt
        setImage(result.image)
        setNotice('打开网易云音乐 App 扫码登录')
      }
      if (result.state === 'expired') throw Error('二维码已过期，请刷新')
      if (result.state === 'scanned') setNotice('已扫码，请在手机上确认登录')
      timer = window.setTimeout(() => run('check').catch(fail), 2000)
    }
    function fail(e: Error) { if (alive) { setError(e.message); setImage('') } }
    timer = window.setTimeout(() => run('restore').catch(fail), 0)
    return () => {
      alive = false
      window.clearTimeout(timer)
      if (key) void desktop.workspace('cancel', key)
    }
  }, [attempt])
  if (login) return children(login, logout)
  return <main className="access"><section className="access-panel">
    <div className="brand"><img className="brand-mark" src="/ShengXian.png" alt="" />声线</div>
    <span className="eyebrow">网易云音乐</span><h1>扫码登录</h1>
    {image && <img className="platform-qr" src={image} alt="网易云音乐登录二维码" />}
    {error ? <p role="alert">{error}</p> : <p role="status">{notice}</p>}
    <p>登录后同步头像、个人资料、歌单和喜欢的音乐。</p>
    {window.desktop && (image || error) && <button className="secondary-button" onClick={reset}>{error ? '重试' : '刷新二维码'}</button>}
  </section></main>
}
