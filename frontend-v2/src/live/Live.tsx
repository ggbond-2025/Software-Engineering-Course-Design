import { useEffect, useState } from 'react'
import { Login } from '../Account'
import { request, type Session } from '../auth'

export function Live() {
  const [session, set] = useState<Session|null>()
  const [error, fail] = useState('')
  useEffect(() => {
    const end = () => set(null)
    window.addEventListener('session-ended', end)
    request<Session>('session').then(set).catch(e=>fail(e.message))
    return () => window.removeEventListener('session-ended', end)
  }, [])
  if (session === undefined) return <main className="access">{error || '正在连接家庭服务…'}</main>
  if (!session) return <Login change={set}/>
  return <main className="access">{session.username}
    <button onClick={()=>request('logout','POST',{}).then(()=>set(null))}>退出登录</button>
  </main>
}
