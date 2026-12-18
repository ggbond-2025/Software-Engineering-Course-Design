import { useState, useEffect, useRef } from 'react'
import { Blinds, Check, ChevronRight, CirclePower, Lightbulb, PanelLeft, Palette, Search, Thermometer } from 'lucide-react'
import { Link, useLocation, useMatch } from 'react-router'
import { rooms, demoDevices, scenes, sceneChanges, type Scene, type Device, type Update } from './home'
import { IconButton, Modal } from './ui'
import { DeviceCard, DeviceDialog } from './DeviceCard'
import { Scenes } from './Scenes'
import { Sidebar } from './Sidebar'
import './dashboard.css'

const themes = ['浅灰', '纯白', '银灰']
const compact = window.matchMedia('(max-width: 800px)')

function Summary({ list }: { list: Device[] }) {
  const active = list.filter(d => d.on)
  const lights = active.filter(d => d.kind === 'light' || d.kind === 'lamp')
  const curtains = active.filter(d => d.kind === 'curtain')
  return <div className="summary">
    <span><Thermometer color="#ec6941"/>24°C · 湿度 52%</span>
    <span><Lightbulb color="#e79304"/>照明 · {lights.length} 盏开启</span>
    <span><Blinds color="#8460db"/>窗帘 · {curtains.length} 扇打开</span>
    <span><CirclePower color="#069e78"/>{active.length} 台运行中</span>
  </div>
}

export function Dashboard({ username, account }: { username?: string; account: () => void }) {
  const { pathname } = useLocation()
  const match = useMatch('/room/:room')
  const room = rooms.find(r => r.id === match?.params.room)
  const favorites = pathname === '/favorites'
  const scenePage = pathname === '/scenes'
  const overview = !favorites && !room && !scenePage
  const title = room?.name ?? (favorites ? '我的收藏' : scenePage ? '场景' : '我的家')
  const [devices, setDevices] = useState(demoDevices)
  const [selected, setSelected] = useState('')
  const [collapsed, setCollapsed] = useState(compact.matches)
  const [theme, setTheme] = useState(() => Number(localStorage.getItem('home-theme')) || 0)
  const [panel, setPanel] = useState<'settings' | 'search' | null>(null)
  const [query, setQuery] = useState('')
  const [notice, setNotice] = useState('')
  const main = useRef<HTMLElement>(null)
  const current = devices.find(d => d.id === selected)
  const visible = devices.filter(d => (!room || d.room === room.id) && (!favorites || d.favorite))

  useEffect(() => {
    const resize = () => setCollapsed(compact.matches)
    compact.addEventListener('change', resize)
    return () => compact.removeEventListener('change', resize)
  }, [])
  useEffect(() => {
    main.current?.scrollTo(0, 0)
    setPanel(null)
    setSelected('')
  }, [pathname])
  useEffect(() => {
    if (!notice) return
    const id = setTimeout(() => setNotice(''), 2200)
    return () => clearTimeout(id)
  }, [notice])

  const update: Update = (id, patch) =>
    setDevices(list => list.map(d => d.id === id ? { ...d, ...patch } : d))
  function run(scene: Scene) {
    setDevices(list => list.map(d => ({ ...d, ...sceneChanges(scene, d) })))
    setNotice('已执行「' + scenes.find(s => s.id === scene)?.name + '」')
  }

  return <div className={'shell theme-' + theme + (collapsed ? ' collapsed' : '')}
    onKeyDown={e => { if (e.key === 'Escape' && compact.matches) setCollapsed(true) }}>
    <Sidebar name={username} account={account} settings={() => setPanel('settings')}
      toggle={() => setCollapsed(true)} navigate={() => { if (compact.matches) setCollapsed(true) }}/>
    <div className="scrim" onClick={() => setCollapsed(true)}/>
    <main ref={main}>
      <div className="content">
        <div className="flex items-center gap-3">
          {collapsed && <IconButton label="展开侧边栏" onClick={() => setCollapsed(false)}><PanelLeft size={20}/></IconButton>}
          <h1>{title}</h1>
          <span className="demo">演示模式</span>
          <IconButton label="搜索设备" className="ml-auto" onClick={() => { setQuery(''); setPanel('search') }}><Search size={21}/></IconButton>
          <IconButton label="更换背景" onClick={() => setPanel('settings')}><Palette size={21}/></IconButton>
        </div>
        {overview && <Summary list={devices}/>}
        {(overview || scenePage) && <section className="group-block">
          {overview && <h2><Link to="/scenes">快捷场景<ChevronRight/></Link></h2>}
          <Scenes run={run}/>
          {scenePage && <div className="scene-info">
            <h2>场景动作</h2>
            {['打开所有窗帘，关闭照明', '关闭所有在线设备', '打开客厅主灯、空调和空气净化器', '床头灯调至 10%，关闭其余设备'].map((text,i) =>
              <p key={text}><strong>{scenes[i].name}</strong>{text}</p>)}
          </div>}
        </section>}
        {!scenePage && rooms.map(r => {
          const list = visible.filter(d => d.room === r.id)
          if (!list.length) return null
          return <section className="group-block" key={r.id}>
            {!room && <h2><Link to={'/room/' + r.id}>{r.name}<ChevronRight/></Link></h2>}
            <div className="tiles">{list.map(d =>
              <DeviceCard key={d.id} device={d} update={update} open={() => setSelected(d.id)}/>
            )}</div>
          </section>
        })}
        {favorites && !visible.length && <p className="mt-10">还没有收藏。在设备详情中选择「加入收藏」，就能在这里找到它。</p>}
      </div>
    </main>
    {notice && <div role="status" className="toast"><Check size={18}/>{notice}</div>}
    {current && <DeviceDialog device={current} update={update} close={() => setSelected('')}/>}
    {panel === 'settings' && <Modal title="页面背景" close={() => setPanel(null)}>
      <div className="grid grid-cols-3 gap-3">
        {themes.map((name, index) => <button key={name} aria-pressed={index === theme}
          onClick={() => { setTheme(index); localStorage.setItem('home-theme', String(index)) }}>
          <span className={'swatch theme-' + index}/>{name}
        </button>)}
      </div>
    </Modal>}
    {panel === 'search' && <Modal title="搜索设备" close={() => setPanel(null)}>
      <input type="search" autoFocus className="field" aria-label="设备名称或房间" placeholder="设备名称或房间"
        value={query} onChange={e => setQuery(e.target.value)}/>
      <div className="results">
        {devices.map(d => {
          const text = rooms.find(r => r.id === d.room)?.name + ' · ' + d.name
          return text.includes(query.trim()) && <button key={d.id}
            onClick={() => { setPanel(null); setSelected(d.id) }}>{text}<ChevronRight size={16}/></button>
        })}
      </div>
    </Modal>}
  </div>
}
