import { useEffect, useRef, useState, type FormEvent } from 'react'
import { House, Eye, EyeOff, ArrowRight } from 'lucide-react'
import { request, type Session, type ChangeSession, type Invitation } from './auth'
import './account.css'

const samples = [
  ['管理员', 'admin', 'HomeAdmin123'],
  ['普通成员', 'member', 'HomeMember123'],
  ['另一屋管理员', 'other', 'OtherAdmin123'],
]

export function Login({ change }: { change: ChangeSession }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [visible, show] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function enter(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    const action = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('value') === 'register' ? 'register' : 'login'
    setBusy(true)
    setError('')
    try {
      change(await request<Session>(action, 'POST', { username, password }))
    } catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }
  return <main className="login-page">
    <div className="login-sheet">
      <section className="cover">
        <div className="flex gap-3 items-center"><span className="brand"><House size={23}/></span>家庭</div>
        <p>欢迎回家</p>
      </section>
      <form onSubmit={enter}>
        <h1>登录住宅</h1>
        <fieldset disabled={busy}>
          <label htmlFor="username">账号</label>
          <input id="username" autoComplete="username" className="field" required placeholder="输入账号" value={username}
            onChange={e => setUsername(e.target.value)}/>
          <label htmlFor="password">密码</label>
          <div className="relative">
            <input id="password" className="field" autoComplete="current-password" type={visible ? 'text' : 'password'}
              placeholder="输入密码" required value={password} onChange={e => setPassword(e.target.value)}/>
            <button className="reveal" type="button" aria-label={visible ? '隐藏密码' : '显示密码'}
              onClick={() => show(!visible)}>{visible ? <EyeOff size={19}/> : <Eye size={19}/>}</button>
          </div>
          {error && <p role="alert">{error}</p>}
          <button className="primary" value="login">登录 <ArrowRight size={18}/></button>
          <button className="register" value="register">注册账号</button>
          <div className="samples">填入本地测试账号
            <div>{samples.map(([name, user, pass]) => <button key={user} type="button"
              onClick={() => { setUsername(user); setPassword(pass); show(false); setError('') }}>{name}</button>)}</div>
          </div>
        </fieldset>
      </form>
    </div>
  </main>
}

export function Account({ session, change }: { session: Session; change: ChangeSession }) {
  const [invites, setInvites] = useState<Invitation[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [inviteError, setInviteError] = useState('')
  const claim = useRef({ signature: '', id: '' })
  useEffect(() => {
    let active = true
    async function load() {
      try {
        const list = await request<Invitation[]>('invitations')
        if (active) { setInvites(list); setInviteError('') }
      } catch (err) { if (active) setInviteError((err as Error).message) }
    }
    load()
    const timer = setInterval(load, 5000)
    return () => { active = false; clearInterval(timer) }
  }, [])
  async function act(path: string, method = 'POST', data?: Record<string, string>) {
    if (busy) return
    setBusy(true)
    setError('')
    try { change(await request<Session | null>(path, method, data)) }
    catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }
  function bind(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const values = { name: String(form.get('name')), pairingCode: String(form.get('pairingCode')) }
    const signature = JSON.stringify(values)
    if (signature !== claim.current.signature) claim.current = { signature, id: crypto.randomUUID() }
    act('houses/claim', 'POST', { ...values, requestId: claim.current.id })
  }
  return <fieldset className="account" disabled={busy}>
    <section className="flex justify-between items-center gap-4">
      <strong className="truncate">{session.username}</strong>
      <button className="shrink-0" onClick={() => act('logout')}>退出登录</button>
    </section>
    {error && <p role="alert">{error}</p>}
    <section><h2>我的房屋</h2>
      {!session.houses.length && <p>尚未加入房屋</p>}
      {session.houses.map(h => <button className="house-row" key={h.houseId} disabled={h.houseId === session.houseId}
        onClick={() => act('session/house', 'PUT', { houseId: h.houseId })}>
        {h.name}<span>{h.houseId === session.houseId ? (session.role === 'admin' ? '管理员' : '普通成员') : '切换'}</span>
      </button>)}
    </section>
    <section><h2>收到的邀请</h2>
      {inviteError || (!invites.length && '暂无邀请')}
      {invites.map(i => <button className="house-row" key={i.id} onClick={() => act('invitations/' + encodeURIComponent(i.id) + '/accept')}>
        {i.name}<span>接受邀请</span></button>)}
    </section>
    <section><h2>接入新房屋</h2>
      <form onSubmit={bind} className="grid gap-4">
        <label>房屋名称<input className="field mt-1" name="name" required/></label>
        <label>现场配对码<input className="field mt-1" name="pairingCode" required/></label>
        <button className="primary">首绑并建屋</button>
      </form>
    </section>
  </fieldset>
}
