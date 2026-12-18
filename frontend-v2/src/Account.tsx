import { useState, type FormEvent } from 'react'
import { House } from 'lucide-react'
import { sessionRequest, type Session } from './auth'
import { Modal } from './ui'

type Props = {
  session: Session | null
  change: (next: Session | null) => void
  close: () => void
}

export function Account({ session, change, close }: Props) {
  const [register, setRegister] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const title = session ? '我的账户' : register ? '创建账户' : '登录家庭'
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const data = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      const next = session ? await sessionRequest('logout') :
        await sessionRequest(register ? 'register' : 'login', {
          username: String(data.get('username')).trim(), password: String(data.get('password')),
        })
      change(next)
      close()
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败，请重试')
    } finally {
      setBusy(false)
    }
  }

  return <Modal title={title} close={close}>
    <form onSubmit={submit} className="grid gap-4">
      {session ? <strong className="break-all">{session.username}</strong> : <>
        <label>账号<input className="field mt-1" name="username" autoComplete="username" required autoFocus/></label>
        <label>密码<input className="field mt-1" name="password" type="password"
          autoComplete={register ? 'new-password' : 'current-password'} required/></label>
      </>}
      <p className="text-sm text-slate-600 flex gap-2"><House size={17}/>账号与原版共用。当前为演示家庭，操作不会影响真实设备。</p>
      {error && <p role="alert" className="text-red-700 text-sm">{error}</p>}
      <button disabled={busy} className="primary">{busy ? '请稍候…' : session ? '退出登录' : register ? '注册并登录' : '登录'}</button>
      {!session && <button disabled={busy} type="button" className="text-blue-600"
        onClick={() => { setRegister(!register); setError('') }}>{register ? '已有账号？登录' : '注册新账号'}</button>}
    </form>
  </Modal>
}
