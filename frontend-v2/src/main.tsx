import { useState, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter } from 'react-router'
import './style.css'
import { Dashboard } from './Dashboard'
import { Account } from './Account'
import { sessionRequest, type Session } from './auth'

function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [accountOpen, setAccountOpen] = useState(false)
  useEffect(() => {
    let active = true
    const refresh = () => {
      sessionRequest('session').then(info => {
        if (active) setSession(info)
      }).catch(() => { /* The demo is usable without the backend. */ })
    }
    if (!accountOpen) {
      refresh()
      window.addEventListener('focus', refresh)
    }
    return () => {
      active = false
      window.removeEventListener('focus', refresh)
    }
  }, [accountOpen])
  return <>
    <Dashboard username={session?.username} account={() => setAccountOpen(true)}/>
    {accountOpen && <Account session={session} change={setSession} close={() => setAccountOpen(false)}/>}
  </>
}

createRoot(document.getElementById('root')!).render(<HashRouter><App/></HashRouter>)
