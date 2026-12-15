import { useEffect, useState, type ReactNode } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import { musicApi, type Profile } from './api'

export function Access({ children }: {
  children: (user: Profile, logout: () => void) => ReactNode
}) {
  const [signed, setSigned] = useState(!!sessionStorage.getItem('session'))
  const [user, setUser] = useState<Profile>()
  const [register, setRegister] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [qr, setQr] = useState('')
  const [attempt, setAttempt] = useState(0)

  function reset() {
    sessionStorage.removeItem('session')
    setUser(undefined)
    setSigned(false)
    setRegister(false)
    setQr('')
  }

  async function logout() {
    try {
      await musicApi.logout()
      reset()
      setError('')
    } catch (e) {
      if (sessionStorage.getItem('session')) window.alert('退出失败，请检查服务并重试')
    }
  }

  useEffect(() => {
    const expired = () => { reset(); setError('会话已过期，请重新登录') }
    const retry = () => { setUser(undefined); setAttempt(n => n + 1) }
    window.addEventListener('expired', expired)
    window.addEventListener('reauthorize', retry)
    return () => {
      window.removeEventListener('expired', expired)
      window.removeEventListener('reauthorize', retry)
    }
  }, [])

  useEffect(() => {
    if (!signed) return
    let cancelled = false
    let timer: number
    let expires = 0
    setError('')
    setQr('')
    async function check() {
      try {
        const result = await musicApi.netease(!expires)
        if (cancelled) return
        if (result.authorized) {
          const profile = await musicApi.profile()
          if (!cancelled) setUser(profile)
          return
        }
        if (result.qr) {
          setQr(result.qr)
          expires = Date.now() + 120000
        }
        if (Date.now() >= expires) throw new Error('扫码超时，请重新获取二维码')
        timer = window.setTimeout(check, 3000)
      } catch (e) {
        if (!cancelled) { setQr(''); setError((e as Error).message) }
      }
    }
    timer = window.setTimeout(check, 0)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [signed, attempt])

  if (user) return children(user, logout)
  return <main className="access">
    <section className="access-panel">
      <div className="brand"><img className="brand-mark" src="/ShengXian.gif" alt="" />声线</div>
      <span className="eyebrow">{signed ? '02 / 02　播放授权' : '01 / 02　个人空间'}</span>
      <h1>{signed ? '连接网易云音乐' : register ? '创建声线账号' : '登录声线'}</h1>
      {signed ? <>
        <p>播放使用本机网易云授权，同一系统用户下的声线账号共用该授权。收藏与歌单按声线账号保存。</p>
        {qr ? <div className="scan"><QRCodeSVG value={qr} size={196} marginSize={4} />
          <p>请使用网易云音乐 App 扫码并确认</p></div>
          : !error && <p role="status">正在检查本机授权…</p>}
        {error && <button className="secondary-button" onClick={() => setAttempt(n => n + 1)}>重新检查</button>}
        <button className="text-button" onClick={logout}>退出登录</button>
      </> : <form onSubmit={async event => {
        event.preventDefault()
        const data = new FormData(event.currentTarget)
        setBusy(true)
        setError('')
        try {
          const { token } = await musicApi.authenticate(register, String(data.get('name')).trim(), String(data.get('password')))
          sessionStorage.setItem('session', token)
          setSigned(true)
        } catch (e) { setError((e as Error).message) }
        finally { setBusy(false) }
      }}>
        <label>用户名<input required name="name" autoComplete="username" minLength={2} maxLength={40}
          placeholder="2–40 位，支持中文、字母、数字及 _ . -" /></label>
        <label>密码<input required name="password" type="password" minLength={8} maxLength={128}
          autoComplete={register ? 'new-password' : 'current-password'} placeholder="至少 8 位" /></label>
        <button className="primary-button" disabled={busy}>{busy ? '请稍候…' : register ? '注册并登录' : '登录'}</button>
        <button type="button" className="text-button" disabled={busy}
          onClick={() => { setRegister(!register); setError('') }}>{register ? '已有账号？返回登录' : '还没有账号？立即注册'}</button>
      </form>}
      {error && <p role="alert">{error}</p>}
    </section>
  </main>
}
