import { Floor } from './plan/Floor'
import { Housekeeper } from './Housekeeper'
import { Care, Effects, type Tracking } from './Care'
import { Automations } from './Automations'
import { Packages } from "./Packages"
import { Logs } from './Journal'
import { Permissions } from "./Permissions"
import { AddDevice, Detail, Overview, Gateway } from './Devices'
import { Members } from './Members'
import { RoomIcon, RoomForm } from './Rooms'
import { useCallback, useEffect, useRef, useState } from 'react'
import { House, History, LayoutGrid, PanelLeft, PanelsTopLeft, Settings, Sparkles, ChevronsUpDown } from 'lucide-react'
import { Login } from '../Account'
import { request } from '../auth'
import { Modal } from '../ui'
import { roles, type Home, type View, type Props, type Post } from './model'
import '../dashboard.css'
import './live.css'

export function Live() {
  const [v,set] = useState<View|null>()
  const [error,fail] = useState('')
  const [connected,setConnected] = useState(false)
  const epoch = useRef(0)
  const load = useCallback(async()=>{
    const i=++epoch.current
    try {
      const data=await request<View>('state')
      if(i===epoch.current)set(data)
    } catch(e){ if(i===epoch.current)fail((e as Error).message) }
  },[])
  useEffect(()=>{
    const end=()=>{epoch.current++;set(null);fail('')}
    window.addEventListener('session-ended',end)
    load()
    return ()=>window.removeEventListener('session-ended',end)
  },[load])
  useEffect(()=>{
    if(!v)return
    let alive=true, timer=0, ws:WebSocket
    function connect(){
      ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws/state')
      ws.onmessage=e=>{
        if(!alive)return
        const data=JSON.parse(e.data)
        if(data.uid!==v?.uid||data.houseId!==v?.houseId){load();return}
        setConnected(true)
        set(data)
      }
      ws.onclose=()=>{
        if(alive){setConnected(false);load();timer=window.setTimeout(connect,1800)}
      }
    }
    connect()
    window.addEventListener('focus',load)
    return ()=>{alive=false;clearTimeout(timer);ws.close();window.removeEventListener('focus',load)}
  },[v?.uid,v?.houseId,load])
  const post:Post=async(path,data={},created)=>{
    fail('')
    try{
      const result=await request<{id?:string}>(path,'POST',data)
      if(path==='logout'){epoch.current++;set(null)}
      else await load()
      if(result?.id)created?.(result.id)
      return true
    }catch(e){fail((e as Error).message);return false}
  }
  if(v===undefined)return <main className="access">{error||'正在连接家庭服务…'}{error&&<button onClick={load}>重试</button>}</main>
  if(!v)return <Login change={load}/>
  return <Workspace key={v.uid+v.houseId+v.role} v={v} connected={connected} post={post} error={error} clear={()=>fail('')}/>
}

const tabs=[['管家',Sparkles],['概览',House],['户型',PanelsTopLeft],['自动化',LayoutGrid],['日志',History],['设置',Settings]] as const

function Workspace({v,post,error,clear,connected}:Props & {error:string;clear:()=>void;connected:boolean}) {
  const [tab,setTab]=useState('概览')
  const [ruleId,focusRule]=useState('')
  function go(name:string,rule=''){focusRule(rule);setTab(name)}
  const [tracking,observe]=useState<Tracking>()
  const [locate,pin]=useState('')
  const [fold,toggle]=useState(innerWidth<=800)
  const [roomId,room]=useState('')
  const [panel,show]=useState('')
  const close=()=>{clear();show('')}
  const target=v.devices?.find(d=>d.id===panel.split('/')[1])
  const h=v.home
  const manage=v.role!=='member'
  const here:Post=(path,data,created)=>post('homes/'+v.houseId+'/'+path,data,created)
  const warning=error&&<button role="alert" onClick={clear}>{error} ×</button>
  const accounts=<div className="stack">
    {v.houses.map(a=><button className="row choice" key={a.houseId} disabled={a.houseId===v.houseId}
      onClick={()=>post('homes/'+a.houseId+'/select')}>
      <span>{a.name}<small>{a.city||'未设置城市'} · {a.count} 人 · {roles[a.role]}</small></span>
      {a.houseId===v.houseId?'当前':'切换'}</button>)}
    <button className="accent" onClick={()=>show('创建家庭')}>创建家庭</button>
    <button className="soft" onClick={()=>show('加入家庭')}>凭邀请码加入家庭</button>
    <Packages v={v} post={post}/>
    <button className="soft" onClick={()=>post('logout')}>退出登录</button>
  </div>
  return <div className={'live shell '+(fold?'collapsed':'')}>
    {h?<><div className="scrim" onClick={()=>toggle(true)}/>
    <aside>
      <header className="row"><span className="brand"><House/></span><strong className="grow text-xl">栖居</strong><button aria-label="收起侧栏" onClick={()=>toggle(true)}><PanelLeft size={19}/></button></header>
      <button className="choice row" onClick={()=>show('我的家庭')}><b className="truncate">{h.name}</b><ChevronsUpDown size={17}/></button>
      <nav className="grow mt-4">{tabs.map(([name,Icon])=><button key={name} className={tab===name?'selected':''} onClick={()=>{go(name);pin('');clear();if(innerWidth<=800)toggle(true)}}><Icon size={20}/>{name}</button>)}</nav>
      <button className="profile" onClick={()=>show('我的家庭')}><span className="avatar">{v.username.slice(0,1)}</span><span className="truncate">{v.username}</span><small>{roles[v.role]}</small></button>
    </aside>
    <main><div className="content">
      <div className="row">{fold&&<button aria-label="展开侧栏" onClick={()=>toggle(false)}><PanelLeft/></button>}<h1 className="grow">{tab}</h1>
        {tab==='概览'&&<button className="soft ask-entry" onClick={()=>go('管家')}><Sparkles size={17}/>问管家</button>}
      </div>
      {!panel&&tab!=='户型'&&warning}
      {tab==='管家'?<Housekeeper v={v} show={show} connected={connected} post={here} go={go} observe={observe} tracking={tracking}/>:tab==='概览'?<>
        <section className={'welcome '+(h.cover==='暮色'?'evening':h.cover==='松林'?'forest':'')}>
          <h2>{h.name}</h2><p className="mt-3">{h.city||'我的家'} · {h.mode}模式</p>
        </section>
        {connected&&v.keeper&&<><Effects v={v} tracking={tracking}/><Care v={v} post={here} busy={false} openRule={id=>go('自动化',id)}/></>}
        <Overview v={v} post={here} show={show}/>
      </>:tab==="户型"?<Floor v={v} post={here} show={show} locate={locate} error={panel?'':error} clear={clear}/>:tab==="自动化"?<Automations v={v} post={here} show={show} ruleId={ruleId}/>:tab==="日志"?<Logs v={v} show={show}/>:tab==="设置"?<div className="stack mt-6">
        <section className="paper stack"><div className="row"><h2>{h.name}</h2>{manage&&<button className="soft" onClick={()=>show('家庭资料')}>编辑资料</button>}</div>
          <p>{h.city||'未设置城市'} · {h.zone} · {h.mode}模式 · 户型{h.layout?'开启':'关闭'}</p>
          <small>{h.creator} 创建于 {new Date(h.created*1000).toLocaleDateString()}</small></section>
        <section className="paper stack"><div className="row"><h2>房间管理</h2>{manage&&<button className="soft" onClick={()=>show('添加房间')}>添加房间</button>}</div>
          {v.rooms.map(r=><div className="row" key={r.id}><RoomIcon kind={r.kind}/><span className="grow">{r.name}</span><small>{r.kind}</small>
          {manage&&<button className="soft" onClick={()=>{room(r.id);show('编辑房间')}}>编辑</button>}</div>)}</section>
        {manage&&<Gateway v={v} post={here}/>}
        <Members v={v} post={here}/>
        {manage&&<Permissions v={v} post={here}/>}
        <section className="paper stack"><h2>我的家庭</h2>{accounts}</section>
      </div>:<p className="hint">{tab}将在后续阶段开放</p>}
    </div></main></>:<main className="access stack">
      <section className="welcome"><h2>欢迎，{v.username}</h2><p>从一个家开始</p></section>
      <section className="paper stack">{!panel&&warning}{accounts}</section>
    </main>}
    {panel&&<Modal key={panel} title={panel.startsWith('详情/')?target?.name||'设备不可用':panel.startsWith('编辑/')?'编辑设备':panel} close={close}>
      {panel.includes('/')&&!target?<p>设备已移除或不再可见</p>:
      panel.startsWith('详情/')&&target?<Detail v={v} post={here} d={target} show={show} locate={tab!=='户型'&&v.plan?.items.some(a=>a.device===target.id)?()=>{pin(target.id);close();go('户型')}:undefined}/>:
      panel==='添加设备'||panel.startsWith('编辑/')?<AddDevice v={v} post={here} d={target} close={close}/>:
      panel==='我的家庭'?accounts:
      panel==='加入家庭'?<form className="stack" onSubmit={async e=>{e.preventDefault();if(await post('join',{code:new FormData(e.currentTarget).get('code')}))close()}}>
        <label>家庭邀请码<input name="code" required/></label><button className="accent">加入家庭</button></form>:
      panel.endsWith('房间')?<RoomForm v={v} post={here} close={close} r={panel==='编辑房间'?v.rooms.find(r=>r.id===roomId):undefined}/>:
      <HomeForm h={panel==='家庭资料'?h:undefined} submit={async data=>{
        if(await (panel==='家庭资料'?here('edit',data):post('homes',data)))close()
      }}/>}
      {warning}
    </Modal>}
  </div>
}

function HomeForm({h,submit}:{h?:Home;submit:(data:object)=>Promise<void>}){
  const [busy,set]=useState(false)
  return <form className="stack" onSubmit={async e=>{
    e.preventDefault()
    const data=new FormData(e.currentTarget)
    set(true)
    await submit({...Object.fromEntries(data),layout:data.has('layout')})
    set(false)
  }}>
    <label>家庭名称<input name="name" required maxLength={48} defaultValue={h?.name} placeholder="我的家"/></label>
    <label>城市<input name="city" defaultValue={h?.city} placeholder="可选"/></label>
    <details><summary>更多设置</summary><div className="stack mt-3">
      <label>时区<input name="zone" defaultValue={h?.zone||'Asia/Shanghai'}/></label>
      <label>封面<select name="cover" defaultValue={h?.cover}>{['暖阳','松林','暮色'].map(n=><option key={n}>{n}</option>)}</select></label>
      <label>运行模式<select name="mode" defaultValue={h?.mode}>{['日常','离家','夜晚','度假'].map(n=><option key={n}>{n}</option>)}</select></label>
      <label><input type="checkbox" name="layout" defaultChecked={!h||!!h.layout}/> 启用户型</label>
    </div></details>
    {!h&&<small>房间和网关可以稍后添加。</small>}
    <button disabled={busy} className="accent">{h?'保存':'创建并进入'}</button>
  </form>
}
