import { NavLink, useLocation } from 'react-router'
import { ChevronRight, Sparkles, Settings, History, House, LayoutGrid, PanelLeft, PanelsTopLeft } from 'lucide-react'
import { IconButton } from './ui'

type Props = {
  name: string
  toggle: () => void
  account: () => void
  navigate: () => void
}

export function Sidebar({ name, toggle, account, navigate }: Props) {
  const { pathname } = useLocation()
  const nested = pathname === '/favorites' || pathname.startsWith('/room/')
  return <aside>
    <header className="flex items-center gap-3">
      <span className="brand"><House size={23} strokeWidth={2.4}/></span>
      <strong className="text-[23px] tracking-tight">家庭</strong>
      <IconButton label="收起侧边栏" className="fold ml-auto" onClick={toggle}><PanelLeft size={20}/></IconButton>
    </header>
    <nav className="flex-1 overflow-y-auto" onClick={e => { if ((e.target as Element).closest('a')) navigate() }}>
      <NavLink to="/" end><Sparkles/>管家</NavLink>
      <NavLink to="/overview" className={nested ? 'active' : undefined}><House/>概览</NavLink>
      <NavLink to="/layout"><PanelsTopLeft/>户型</NavLink>
      <NavLink to="/scenes"><LayoutGrid/>场景</NavLink>
      <NavLink to="/logs"><History/>日志</NavLink>
      <NavLink to="/settings"><Settings/>设置</NavLink>
    </nav>
    <button className="profile" onClick={account}>
      <span className="avatar">{name.slice(0,1).toUpperCase()}</span>
      <span className="truncate">{name}</span>
      <ChevronRight className="ml-auto" size={17}/>
    </button>
  </aside>
}
