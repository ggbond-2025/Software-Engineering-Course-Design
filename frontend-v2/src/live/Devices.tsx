import { useEffect, useRef, useState } from 'react'
import { Camera, Droplet, Thermometer, Scan, Lock, Fan, Plug, Lightbulb, Power, Radio, AirVent,
  Users, PanelsLeftRight, DoorClosed, Sun, Wind, Tv, Speaker, Bot, Sofa, Refrigerator,
  CookingPot, PawPrint, Monitor, Blinds, LampFloor, LampDesk, Moon, type LucideIcon } from 'lucide-react'
import { RoomIcon } from './Rooms'
import { request } from '../auth'
import { display, local, type View, places, locationName, type Props, type Device, type Post } from './model'

const symbols:Record<string,LucideIcon>={
  lamp:Lightbulb,floorLamp:LampFloor,readingLamp:LampDesk,night:Moon,
  camera:Camera,people:Users,airConditioner:AirVent,climate:Thermometer,lux:Sun,
  contact:PanelsLeftRight,smartDoor:DoorClosed,smartLock:Lock,purifier:Wind,exhaustFan:Fan,
  tv:Tv,speaker:Speaker,plug:Plug,robotVacuum:Bot,recliner:Sofa,liftDesk:Monitor,curtain:Blinds,
  riceCooker:CookingPot,fridge:Refrigerator,feeder:PawPrint,
}
type Nav={show:(name:string)=>void}
export function Gateway({v,post}:Props){
  return <section className="paper stack"><h2>家庭网关</h2>
    {v.gateway?<div className="row"><Radio/>模拟网关 · {v.gateway.id.slice(0,6)}<strong>{v.gateway.online?'在线':'离线'}</strong></div>:
    <form className="stack" onSubmit={e=>{e.preventDefault();post('pair',{code:new FormData(e.currentTarget).get('code')})}}>
      <label>模拟控制台配对码<input name="code" required placeholder="输入 8 位配对码"/></label><button className="soft">绑定网关</button>
      <small>也可以在概览直接添加虚拟设备，系统会自动创建模拟网关。</small>
    </form>}
  </section>
}

export function AddDevice({v,post,d,close,created}:Props & {d?:Device;close:()=>void;created?:(id:string,kind:string)=>void}){
  const [hardware,select]=useState(v.available[0]?.id||'')
  const [busy,set]=useState(false)
  const [id]=useState(()=>crypto.randomUUID())
  const [template,pick]=useState('lamp')
  const found=v.available.find(l=>l.id===hardware)
  const kind=d?.kind||found?.kind||template
  return <form className="stack" onSubmit={async e=>{
    e.preventDefault()
    const fields=Object.fromEntries(new FormData(e.currentTarget))
    set(true)
    if(await post(d?'devices/'+d.id:'devices',d?fields:{...fields,kind,hardware,requestId:id},newId=>created?.(newId,kind)))close()
    set(false)
  }}>
    {!d&&<label>设备来源<select value={hardware} onChange={e=>select(e.target.value)}>
      <option value="">直接创建虚拟设备</option>
      {v.available.map(l=><option value={l.id} key={l.id}>发现 · {l.name} · {l.id.slice(0,5)}</option>)}
    </select></label>}
    {!d&&!found&&<label>设备类型<select value={kind} onChange={e=>pick(e.target.value)}>
      {Object.entries(v.catalog).map(([k,t])=><option key={k} value={k}>{t.name}</option>)}
    </select></label>}
    {kind==='camera'&&<label>演示图片<select name="image" defaultValue={d?.image}><option value="">暂无图片</option>
      {v.images.map(n=><option key={n}>{n}</option>)}</select><small>从 examples/camera-images 中选择</small></label>}
    <label>设备名称<input key={hardware+kind} name="name" required defaultValue={d?.name||found?.name||(kind==='lamp'?'智能灯':v.catalog[kind].name)} maxLength={48}/></label>
    <label>所属位置<select key={kind} name="room" defaultValue={d?.room}>{places(v).filter(r=>kind!=="people"||r.id==="whole").map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
    <small>建议选择具体房间或全屋。{!v.gateway?'首次添加会自动创建模拟网关。也可先在「房屋设置」的「家庭网关」中绑定已有网关。':''}</small>
    <button className="accent" disabled={busy||(!d&&!!hardware&&!found)}>{d?'保存设备':'完成添加'}</button>
    {d&&<button className="danger" type="button" onClick={async()=>{
      if(confirm('移出家庭后可重新发现此设备。继续吗？')&&await post('devices/'+d.id+'/remove'))close()
    }}>移出家庭</button>}
  </form>
}

function useControl(d:Device,post:Post){
  const [waiting,set]=useState(false)
  const busy=waiting||d.last?.result==='处理中'
  async function control(values:object){
    if(busy||d.level!==2||d.issue)return
    set(true)
    await post('devices/'+d.id+'/control',{requestId:crypto.randomUUID(),values})
    set(false)
  }
  const status=d.issue||(busy?'处理中…':d.last&&d.last.result!=='成功'?d.last.result:d.power?'已开启'+(d.brightness!=null?' · '+d.brightness+'%':''):'已关闭')
  return {status,control,disabled:!!d.issue||busy||d.level!==2}
}

function Photo({v,d}:{v:View;d:Device}){
  const [failed,fail]=useState(false)
  return <figure className="cameraFrame">
    {d.image&&!failed?<img src={'/api/homes/'+v.houseId+'/devices/'+d.id+'/image?file='+encodeURIComponent(d.image)}
      onError={()=>fail(true)} alt={d.name}/>:<span>{d.issue||'暂无画面'}</span>}
    <figcaption>演示画面 · {local(v,v.clock.stamp)}</figcaption>
  </figure>
}

function Tile({v,d,post,open}:{v:View;d:Device;post:Post;open:()=>void}){
  const {status,control,disabled}=useControl(d,post)
  const [preview,toggle]=useState(false)
  const camera=d.kind==='camera'
  const power=d.keys.includes('power')
  const Icon=symbols[d.kind]||Scan
  const key=d.keys[0]
  const text=d.kind==='people'?'全屋人数探测':!key||key==='lux'?v.catalog[d.kind].name:v.caps[key].name+' '+display(v.caps[key],d.values[key])
  const motion=d.moving&&Object.keys(d.moving).length?(v.clock.speed?'移动中':'模拟时间暂停，等待到位'):''
  const hint=motion&&!d.issue?motion:camera?d.issue||(d.image?'在线':'暂无画面'):power?status+(d.kind==='airConditioner'&&status==='已开启'?' · '+d.values.acMode+' '+d.values.target+'℃':''):d.issue||text
  const timer=useRef(0)
  function cancel(){clearTimeout(timer.current)}
  return <article data-device={d.id} className={'lightTile '+(preview?'preview ':'')+(d.power&&!d.issue?'lit':'')}>
    <button className="info" onClick={open} onPointerDown={e=>{if(e.button===0)timer.current=window.setTimeout(open,550)}}
      onPointerUp={cancel} onPointerLeave={cancel} onPointerCancel={cancel}>
      <span className="bulb"><Icon size={25}/></span>
      <strong>{d.name}{v.devices.some(o=>o.id!==d.id&&o.name===d.name&&o.room===d.room)&&' · '+d.id.slice(-6)}</strong><small aria-live="polite">{hint}</small>
    </button>
    {camera&&<>
      {preview&&<Photo key={d.image} v={v} d={d}/>}
      <button className="cameraToggle" aria-expanded={preview} onClick={event=>{
        const tile=event.currentTarget.parentElement!
        toggle(!preview)
        requestAnimationFrame(()=>tile.scrollIntoView({block:'nearest'}))
      }}>{preview?'关闭显示画面':'显示画面'}</button>
    </>}
    {power&&<button className="switch" disabled={disabled} aria-label={(d.power?'关闭':'开启')+d.name} aria-pressed={d.power} onClick={()=>control({power:!d.power})}><Power size={20}/></button>}
    {d.level===1&&<span className="readOnly">仅查看</span>}
  </article>
}

export function Overview({v,post,show}:Props & Nav){
  const manage=v.role!=='member'
  return <>
    <div className="row homeClimate">
      <small>{v.clock.weather} · 家庭时间 {local(v,v.clock.stamp).slice(0,16)}{v.clock.speed===1?'':v.clock.speed?' · '+v.clock.speed+'×':' · 已暂停'}</small>
    </div>
    {!v.rooms.length&&!v.devices.length&&<p className="hint">{manage?'欢迎回家。添加第一个房间，或者直接接入一盏灯。':'暂无可见设备'}</p>}
    {places(v).map(r=>{
      const lights=v.devices.filter(d=>d.room===r.id)
      if(!lights.length&&!r.kind)return null
      return <section className="group-block" key={r.id}>
        <div className="roomHeading"><h2 className="flex items-center gap-2"><RoomIcon kind={r.kind}/>{r.name}</h2>
        {r.kind&&<div className="roomReadings">{['air','humidity'].map(k=>{
          const item=v.environment[r.id]?.[k],cap=v.caps[k]
          if(!item?.sources.length && item?.value==null && !item?.values.length)return null
          const Icon=k==='air'?Thermometer:Droplet
          const tip='reading-'+r.id+'-'+k
          return <div key={k} className={'reading '+k} tabIndex={0} aria-describedby={tip}>
            <Icon size={17}/><span className="sr-only">{cap.name}</span>
            <b>{item.value!=null?display(cap,item.value):'读数分歧'}</b>
            <span id={tip} role="tooltip">
              {item.sources.map((name,i)=><span key={i}>{name} · {display(cap,item.values[i])}</span>)}
            </span>
          </div>
        })}</div>}
        </div>
        <div className="lights">{lights.map(d=><Tile v={v} d={d} key={d.id} post={post} open={()=>show('详情/'+d.id)}/>)}</div>
        {!lights.length&&<small>暂无可见设备</small>}
      </section>
    })}
  </>
}

export function Detail({v,d,post,show,locate}:Props & Nav & {d:Device;locate?:()=>void}){
  const {status,control,disabled}=useControl(d,post)
  return <div className="stack deviceDetail">
    <small>{locationName(v,d.room)} · 虚拟 · {d.source} · {v.catalog[d.kind].name}</small>
    {d.kind==='camera'&&<Photo key={d.image} d={d} v={v}/>}
    {d.keys.includes('power')?<button className={d.power?'accent':'soft'} disabled={disabled} onClick={()=>control({power:!d.power})}>{status} {d.level===1?'· 仅查看':!disabled?(d.power?'· 点击关闭':'· 点击开启'):''}</button>:
      <small>{d.issue||d.last?.result} {d.level===1?'· 仅查看':''}</small>}
    {d.keys.filter(k=>k!=='power').map(k=>{
      const c=v.caps[k], val=d.values[k]
      if(c.mode==='measure'||c.mode==='read')return <div key={k} className="row"><b>{c.name}</b>{display(c,val)}</div>
      if(c.mode==='action')return <button key={k} className="soft" disabled={disabled} onClick={()=>control({[k]:true})}>{c.name}</button>
      if(c.options)return <label key={k}>{c.name}<select disabled={disabled} value={String(val)} onChange={e=>control({[k]:e.target.value})}>{c.options.map(o=><option key={o}>{o}</option>)}</select></label>
      if(typeof val==='boolean')return <label key={k} className="row">{c.name}<input disabled={disabled} type="checkbox" checked={val} onChange={()=>control({[k]:!val})}/></label>
      return <label key={[k,val,d.last?.id,d.last?.result].join("-")}>{c.name} <output>{display(c,val)}</output>
        <input className="w-full mt-2" type="range" disabled={disabled} min={c.min} max={c.max} defaultValue={val}
          onInput={e=>{e.currentTarget.previousElementSibling!.textContent=e.currentTarget.value+c.unit}}
          onPointerUp={e=>{if(+e.currentTarget.value!==val)control({[k]:+e.currentTarget.value})}}
          onKeyUp={e=>{if(+e.currentTarget.value!==val)control({[k]:+e.currentTarget.value})}}/>
      </label>
    })}
    {locate&&<button className="soft" onClick={locate}>在户型中查看</button>}
    {d.moving&&Object.entries(d.moving).map(([key,goal])=><small key={key} role="status">
      {v.caps[key].name} · 当前 {d.values[key]}% → 目标 {goal}% · {d.issue||(!v.clock.speed?'模拟时间暂停，恢复走时后继续':'移动中，等待到位')}
    </small>)}
    {d.sampled!=null&&<Trend v={v} d={d}/>}
    {v.role!=='member'&&<button className="soft" onClick={()=>show('编辑/'+d.id)}>编辑设备</button>}
  </div>
}

function Trend({d,v}:{d:Device;v:View}){
  const [rows,set]=useState<Record<string,number>[]>([])
  useEffect(()=>{
    let active=true
    const load=()=>request<typeof rows>('homes/'+v.houseId+'/devices/'+d.id+'/history').then(r=>active&&set(r)).catch(()=>set([]))
    load()
    const timer=setInterval(load,5000)
    return ()=>{active=false;clearInterval(timer)}
  },[v.houseId,d.id,d.room,d.last?.result])
  return <div><small>最近采集 · {local(v,d.sampled!)}</small>
    {rows.length===1&&<small> · 已有 1 次采样，变化后显示趋势</small>}
    {d.keys.map(k=>{
      const a=rows.flatMap(r=>typeof r[k]==='boolean'?[Number(r[k])]:Number.isFinite(r[k])?[r[k]]:[])
      if(a.length<2)return null
      const lo=Math.min(...a),hi=Math.max(...a)
      return <div key={k}><small>{v.caps[k].name} · {lo} – {hi}{v.caps[k].unit} · 近 {a.length} 次</small>
        <svg aria-label={v.caps[k].name+"历史曲线"} viewBox="0 0 300 48" className="w-full"><polyline fill="none" stroke="#ad651e" strokeWidth="2" points={a.map((n,i)=>[i*300/(a.length-1),44-40*(n-lo)/(hi-lo||1)].join(',')).join(' ')}/></svg>
      </div>
    })}
  </div>
}
