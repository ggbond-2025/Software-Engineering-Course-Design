import { NavLink } from 'react-router'
import { ChevronRight, CircleUserRound, Heart, House, LayoutGrid, PanelLeft, Settings2 } from 'lucide-react'
import { rooms } from './home'
import { IconButton } from './ui'

type Props = {
  name?: string
  toggle: () => void
  account: () => void
  settings: () => void
  navigate: () => void
}

export function Sidebar({ name, toggle, account, settings, navigate }: Props) {
  return <aside>
    <header className="flex items-center gap-3">
      <span className="brand"><House size={23} strokeWidth={2.4}/></span>
      <strong className="text-[23px] tracking-tight">家庭</strong>
      <IconButton label="收起侧边栏" className="fold ml-auto" onClick={toggle}><PanelLeft size={20}/></IconButton>
    </header>
    <nav className="flex-1 overflow-y-auto" onClick={e => { if ((e.target as Element).closest('a')) navigate() }}>
      <NavLink to="/" end><House/>家庭概览</NavLink>
      <NavLink to="/favorites"><Heart/>我的收藏</NavLink>
      <NavLink to="/scenes"><LayoutGrid/>场景</NavLink>
      <h3>房间</h3>
      {rooms.map(({ id, name, icon: Icon }) =>
        <NavLink to={'/room/' + id} key={id}><Icon/>{name}</NavLink>
      )}
    </nav>
    <button className="prefs" onClick={settings}><Settings2/>外观设置</button>
    <button className="profile" onClick={account}>
      <span className="avatar">{name ? name.slice(0,1).toUpperCase() : <CircleUserRound size={28}/>}</span>
      <span className="truncate">{name || '登录或注册'}</span>
      <ChevronRight className="ml-auto" size={17}/>
    </button>
  </aside>
}
