import { useState, useEffect, useRef, useReducer } from 'react'
import { Blinds, Check, ChevronRight, CirclePower, Lightbulb, PanelLeft, Palette, Search, Thermometer } from 'lucide-react'
import { Link, useLocation, useMatch, useNavigate } from 'react-router'
import { rooms, demoDevices, scenes, type Scene, type Device, type Update } from './home'
import { IconButton, Modal } from './ui'
import { DeviceCard, DeviceDialog } from './DeviceCard'
import { record, label } from './activity'
import { Journal } from './Journal'
import { Scenes, SceneList } from './Scenes'
import { Sidebar } from './Sidebar'
import { Account } from './Account'
import type { Session, ChangeSession } from './auth'
import './dashboard.css'

const themes = ['暖白', '纯白', '银灰']
const compact = window.matchMedia('(max-width: 800px)')

function Summary({ list }: { list: Device[] }) {
  const active = list.filter(d => d.on)
  const lights = active.filter(d => d.kind === 'light' || d.kind === 'lamp')
  const curtains = active.filter(d => d.kind === 'curtain')
  const [hour, setHour] = useState(() => new Date().getHours())
  useEffect(() => {
    const timer = window.setInterval(() => setHour(new Date().getHours()), 60000)
    return () => clearInterval(timer)
  }, [])
  const greeting = hour < 5 ? '夜深了，早点休息' : hour < 11 ? '早上好' :
    hour < 14 ? '中午好' : hour < 18 ? '下午好' : '晚上好，欢迎回家'
  return <section className={hour >= 18 || hour < 6 ? 'welcome evening' : 'welcome'}>
    <h2>{greeting}</h2>
    <div className="summary">
      <span><Thermometer/>室内 24°C · 湿度 52%</span>
      <span><CirclePower/>{active.length} 台设备运行中</span>
      <span><Lightbulb/>{lights.length ? lights.length + ' 盏灯亮着' : '灯都关了'}</span>
      <span><Blinds/>{curtains.length ? curtains.length + ' 扇窗帘已打开' : '窗帘都关了'}</span>
    </div>
  </section>
}

export function Dashboard({ session, change }: { session: Session; change: ChangeSession }) {
  const { pathname } = useLocation()
  const match = useMatch('/room/:room')
  const room = rooms.find(r => r.id === match?.params.room)
  const favorites = pathname === '/favorites'
  const scenePage = pathname === '/scenes'
  const logs = pathname === '/logs'
  const layout = pathname === '/layout'
  const settings = pathname === '/settings'
  const manager = pathname === '/'
  const overview = !manager && !settings && !scenePage && !logs && !layout
  const navigate = useNavigate()
  const title = manager ? '管家' : settings ? '设置' : layout ? '户型' : logs ? '日志' : scenePage ? '场景' : '概览'
  const [{ devices, entries }, dispatch] = useReducer(record, { devices: demoDevices, entries: [] })
  const offline = devices.filter(d => d.offline)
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
    dispatch({ id, patch, at: Date.now() })
  function run(scene: Scene) {
    dispatch({ scene, at: Date.now() })
    setNotice('已执行「' + scenes.find(s => s.id === scene)?.name + '」')
  }

  return <div className={'shell theme-' + theme + (collapsed ? ' collapsed' : '')}
    onKeyDown={e => { if (e.key === 'Escape' && compact.matches) setCollapsed(true) }}>
    <Sidebar name={session.username} account={() => { navigate('/settings'); if (compact.matches) setCollapsed(true) }}
      toggle={() => setCollapsed(true)} navigate={() => { if (compact.matches) setCollapsed(true) }}/>
    <div className="scrim" onClick={() => setCollapsed(true)}/>
    <main ref={main}>
      <div className="content">
        <div className="flex items-center gap-3">
          {collapsed && <IconButton label="展开侧边栏" onClick={() => setCollapsed(false)}><PanelLeft size={20}/></IconButton>}
          <h1>{title}</h1>
          {!settings && <span className="demo">演示模式</span>}
          {overview && <IconButton label="搜索设备" className="ml-auto" onClick={() => { setQuery(''); setPanel('search') }}><Search size={21}/></IconButton>}
          <IconButton className={overview ? '' : 'ml-auto'} label="更换背景" onClick={() => setPanel('settings')}><Palette size={21}/></IconButton>
        </div>
        {settings && <Account session={session} change={change}/>}
        {manager && <>
          <Summary list={devices}/>
          <section className="group-block">
            <h2><Link to="/overview">{session.houses.find(h => h.houseId === session.houseId)?.name || '我的家'}<ChevronRight/></Link></h2>
            <div className="scene-info !mt-0">
              <p>{devices.length - offline.length} / {devices.length} 台设备在线</p>
              {offline.map(d => <button className="action-row mt-3" key={d.id} onClick={() => setSelected(d.id)}>
                <span>{label(d)}离线</span><span>查看设备</span>
              </button>)}
            </div>
          </section>
          <section className="group-block">
            <h2><Link to="/scenes">快捷场景<ChevronRight/></Link></h2>
            <Scenes run={run}/>
          </section>
          <section className="group-block">
            <h2><Link to="/favorites">我的收藏<ChevronRight/></Link></h2>
            <div className="tiles">{devices.filter(d => d.favorite).map(d =>
              <DeviceCard key={d.id} device={d} update={update} open={() => setSelected(d.id)}/>
            )}</div>
            {!devices.some(d => d.favorite) && <p>在概览中收藏设备，方便在这里控制。</p>}
          </section>
        </>}
        {scenePage && <SceneList devices={devices} entries={entries} run={run}/>}
        {logs && <Journal entries={entries} open={setSelected}/>}
        {overview && <>
          <Summary list={devices}/>
          <section className="group-block">
            <h2><Link to="/scenes">快捷场景<ChevronRight/></Link></h2>
            <Scenes run={run}/>
          </section>
          <div className="device-bar">
            <h2>家庭设备</h2>
            <span className="subtitle">{devices.length - offline.length} / {devices.length} 台在线</span>
            {offline.map(d => <button key={d.id} onClick={() => setSelected(d.id)}>{label(d)}离线</button>)}
            <select aria-label="查看设备" className="ml-auto" value={room ? '/room/' + room.id : favorites ? '/favorites' : '/overview'}
              onChange={e => navigate(e.target.value)}>
              <option value="/overview">全部房间</option>
              <option value="/favorites">我的收藏</option>
              {rooms.map(r => <option value={'/room/' + r.id} key={r.id}>{r.name}</option>)}
            </select>
          </div>
          {rooms.map(r => {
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
        </>}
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
          const text = label(d)
          return text.includes(query.trim()) && <button key={d.id}
            onClick={() => { setPanel(null); setSelected(d.id) }}>{text}<ChevronRight size={16}/></button>
        })}
      </div>
    </Modal>}
  </div>
}
