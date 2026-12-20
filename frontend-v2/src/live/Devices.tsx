import { useRef, useState } from 'react'
import { Lightbulb, Plus, Power, Radio } from 'lucide-react'
import { RoomIcon } from './Rooms'
import { places, locationName, type Props, type Lamp, type Post } from './model'

type Nav={show:(name:string)=>void}
export function Gateway({v,post}:Props){
  return <section className="paper stack"><h2>家庭网关</h2>
    {v.gateway?<div className="row"><Radio/>模拟网关 · {v.gateway.id.slice(0,6)}<strong>{v.gateway.online?'在线':'离线'}</strong></div>:
    <form className="stack" onSubmit={e=>{e.preventDefault();post('pair',{code:new FormData(e.currentTarget).get('code')})}}>
      <label>模拟控制台配对码<input name="code" required placeholder="输入 8 位配对码"/></label><button className="soft">绑定网关</button>
      <small>也可以在概览直接添加虚拟灯，系统会自动创建模拟网关。</small>
    </form>}
  </section>
}

export function AddDevice({v,post,d,close}:Props & {d?:Lamp;close:()=>void}){
  const [hardware,select]=useState(v.available[0]?.id||'')
  const [busy,set]=useState(false)
  const [id]=useState(()=>crypto.randomUUID())
  const found=v.available.find(l=>l.id===hardware)
  return <form className="stack" onSubmit={async e=>{
    e.preventDefault()
    const fields=Object.fromEntries(new FormData(e.currentTarget))
    set(true)
    if(await post(d?'devices/'+d.id:'devices',d?fields:{...fields,hardware,requestId:id}))close()
    set(false)
  }}>
    {!d&&<label>设备来源<select value={hardware} onChange={e=>select(e.target.value)}>
      <option value="">直接创建虚拟灯</option>
      {v.available.map(l=><option value={l.id} key={l.id}>发现 · {l.name} · {l.id.slice(0,5)}</option>)}
    </select></label>}
    <label>设备名称<input key={hardware} name="name" required defaultValue={d?.name||found?.name||'智能灯'} maxLength={48}/></label>
    <label>所属位置<select name="room" defaultValue={d?.room}>{places(v).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
    <small>建议选择具体房间或全屋。{!v.gateway?'首次添加会自动创建模拟网关。也可先在设置绑定已有网关。':''}</small>
    <button className="accent" disabled={busy||(!d&&!!hardware&&!found)}>{d?'保存设备':'完成添加'}</button>
    {d&&<button className="danger" type="button" onClick={async()=>{
      if(confirm('移出家庭后可重新发现这盏模拟灯。继续吗？')&&await post('devices/'+d.id+'/remove'))close()
    }}>移出家庭</button>}
  </form>
}

function useLight(d:Lamp,post:Post){
  const [waiting,set]=useState(false)
  const busy=waiting||d.last?.result==='处理中'
  async function control(values:object){
    if(busy||d.level!==2||d.issue)return
    set(true)
    await post('devices/'+d.id+'/control',{requestId:crypto.randomUUID(),values})
    set(false)
  }
  const status=d.issue||(busy?'处理中…':d.last&&d.last.result!=='成功'?d.last.result:d.power?'已开启 · '+d.brightness+'%':'已关闭')
  return {status,control,disabled:!!d.issue||busy||d.level!==2}
}

function Tile({d,post,open}:{d:Lamp;post:Post;open:()=>void}){
  const {status,control,disabled}=useLight(d,post)
  const timer=useRef(0)
  function cancel(){clearTimeout(timer.current)}
  return <article className={'lightTile '+(d.power&&!d.issue?'lit':'')}>
    <button className="info" onClick={open} onPointerDown={e=>{if(e.button===0)timer.current=window.setTimeout(open,550)}}
      onPointerUp={cancel} onPointerLeave={cancel} onPointerCancel={cancel}>
      <span className="bulb"><Lightbulb size={25}/></span>
      <strong>{d.name}</strong><small aria-live="polite">{status}</small>
    </button>
    <button className="switch" disabled={disabled} aria-label={(d.power?'关闭':'开启')+d.name} aria-pressed={d.power} onClick={()=>control({power:!d.power})}><Power size={20}/></button>
    <span className="virtual">虚拟{d.level===1?' · 仅查看':''}</span>
  </article>
}

export function Overview({v,post,show}:Props & Nav){
  const manage=v.role!=='member'
  return <>
    {manage&&<div className="row mt-6"><button className="soft" onClick={()=>show('添加房间')}>添加房间</button>
      <button className="accent flex items-center gap-1" onClick={()=>show('添加设备')}><Plus size={18}/>添加设备</button></div>}
    {!v.rooms.length&&!v.devices.length&&<p className="hint">{manage?'欢迎回家。添加第一个房间，或者直接接入一盏灯。':'暂无可见设备'}</p>}
    {places(v).map(r=>{
      const lights=v.devices.filter(d=>d.room===r.id)
      if(!lights.length&&!r.kind)return null
      return <section className="group-block" key={r.id}>
        <h2 className="flex items-center gap-2"><RoomIcon kind={r.kind}/>{r.name}</h2>
        <div className="lights">{lights.map(d=><Tile d={d} key={d.id} post={post} open={()=>show('详情/'+d.id)}/>)}</div>
        {!lights.length&&<small>暂无可见设备</small>}
      </section>
    })}
  </>
}

export function Detail({v,d,post,show}:Props & Nav & {d:Lamp}){
  const {status,control,disabled}=useLight(d,post)
  return <div className="stack">
    <small>{locationName(v,d.room)} · 虚拟 · {d.source} · {v.definition.name}</small>
    <button className={d.power?'accent':'soft'} disabled={disabled} onClick={()=>control({power:!d.power})}>{status} {d.level===1?'· 仅查看':!disabled?(d.power?'· 点击关闭':'· 点击开启'):''}</button>
    {(['brightness','temperature'] as const).map(k=>{
      const cap=v.definition.capabilities[k]
      return d[k]!=null&&<label key={[k,d[k],d.last?.id,d.last?.result].join("-")}>{cap.name} <output>{d[k]}{cap.unit}</output>
        <input className="w-full mt-2" type="range" disabled={disabled} min={cap.min} max={cap.max} defaultValue={d[k]}
          onInput={e=>{e.currentTarget.previousElementSibling!.textContent=e.currentTarget.value+cap.unit}}
          onPointerUp={e=>{if(+e.currentTarget.value!==d[k])control({[k]:+e.currentTarget.value})}}
          onKeyUp={e=>{if(+e.currentTarget.value!==d[k])control({[k]:+e.currentTarget.value})}}/>
      </label>
    })}
    {v.role!=='member'&&<button className="soft" onClick={()=>show('编辑/'+d.id)}>编辑设备</button>}
  </div>
}
