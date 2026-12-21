import { Live } from "./live/Live"
import { useState, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter, useNavigate } from 'react-router'
import './style.css'
import { Dashboard } from './Dashboard'
import { Account, Login } from './Account'
import { request, type Session } from './auth'

function App() {
  const [session, setSession] = useState<Session | null>()
  const [error, setError] = useState('')
  const navigate = useNavigate()
  useEffect(() => {
    if (session === null) return
    let active = true
    let loading = false
    const end = () => { if (active) setSession(null) }
    async function refresh() {
      if (loading) return
      loading = true
      try {
        const next = await request<Session>('session')
        if (active) setSession(prev => JSON.stringify(prev) === JSON.stringify(next) ? prev : next)
      } catch (err) {
        if (active && !session) setError((err as Error).message)
      } finally { loading = false }
    }
    window.addEventListener('session-ended', end)
    window.addEventListener('focus', refresh)
    const timer = window.setInterval(refresh, 5000)
    if (!session) refresh()
    return () => {
      active = false
      window.clearInterval(timer)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('session-ended', end)
    }
  }, [session])

  function change(next: Session | null) {
    setSession(next)
    navigate('/', { replace: true })
  }
  if (session === undefined) return <main className="empty">{error || '正在连接住宅服务…'}
    {error && <button onClick={() => location.reload()}>重试</button>}</main>
  if (!session) return <Login change={change}/>
  if (!session.houseId) return <main className="access"><h1>家庭账户</h1><Account session={session} change={change}/></main>
  return <Dashboard key={JSON.stringify([session.username, session.houseId, session.role])} session={session} change={change}/>
}
createRoot(document.getElementById('root')!).render(<HashRouter>{import.meta.env.QI_LIVE ? <Live/> : <App/>}</HashRouter>)
