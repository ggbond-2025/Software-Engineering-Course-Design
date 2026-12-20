import { useState, Fragment } from 'react'
import { places, type Props } from './model'

type Cell={uid:string;device:string;before:number;level:number}
const labels=['不可见','仅查看','可控制']
const hints=['设备、状态和记录均隐藏','可查看状态和日志，不能操作','可查看并调节设备']
export function Permissions({v,post}:Props){
  const members=v.members.filter(m=>m.role==='member')
  const [q,search]=useState('')
  const [room,filter]=useState('')
  const [uid,person]=useState('')
  const [last,remember]=useState<Cell[]>([])
  const [busy,set]=useState(false)
  const [tip,hint]=useState('')
  const cols=members.filter(m=>!uid||m.uid===uid)
  const rows=v.devices.filter(d=>(!room||d.room===room)&&d.name.includes(q.trim()))
  const level=(id:string,d:string)=>v.grants[id]?.[d]??2
  async function apply(cells:Cell[],undo=false){
    if(busy||!cells.length)return
    set(true)
    if(await post('permissions',{cells}))remember(undo?[]:cells)
    set(false)
  }
  function batch(all:boolean,to:number){
    const cells:Cell[]=[]
    for(const m of all?members:cols)for(const d of all?v.devices:rows){
      const before=level(m.uid,d.id)
      if(before&&before!==to&&(to!==2||v.catalog[d.kind].level===2))cells.push({uid:m.uid,device:d.id,before,level:to})
    }
    return apply(cells)
  }
  return <section className="paper stack">
    <div className="row"><h2>设备权限</h2>
      <button className="soft" disabled={busy||!last.length} onClick={()=>apply(last.map(c=>({...c,before:c.level,level:c.before})),true)}>撤销上一步</button>
    </div>
    {!members.length||!v.devices.length?<small>添加设备和普通成员后，就能在这里为每个人分配权限。</small>:<>
      <div className="row flex-wrap"><b>全家 · {v.devices.length} 台设备 × {members.length} 人</b><div className="flex flex-wrap gap-2">
        <button className="soft" disabled={busy} onClick={()=>batch(true,2)}>开放可见设备控制</button>
        <button className="danger" disabled={busy} onClick={()=>batch(true,1)}>关闭全部控制</button>
      </div></div>
      <div className="grid gap-3 sm:grid-cols-3">
        <input aria-label="搜索设备" type="search" placeholder="搜索设备" value={q} onChange={e=>search(e.target.value)}/>
        <select aria-label="筛选房间" value={room} onChange={e=>filter(e.target.value)}><option value="">所有房间</option>{places(v).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select>
        <select aria-label="筛选普通成员" value={uid} onChange={e=>person(e.target.value)}><option value="">所有普通成员</option>{members.map(m=><option key={m.uid} value={m.uid}>{m.username}</option>)}</select>
      </div>
      {(q||uid||room)&&<div className="row flex-wrap"><small>筛选 · {rows.length} 台 × {cols.length} 人</small>
        <button onClick={()=>{person('');filter('');search('')}}>清除筛选</button>
        <button className="soft" disabled={busy} onClick={()=>batch(false,2)}>开放筛选内可见设备控制</button>
        <button className="soft" disabled={busy} onClick={()=>batch(false,1)}>关闭筛选内控制</button>
      </div>}
      <small role="status">{tip||'关闭控制后仍可查看。原本不可见的设备需要单独授权。'}</small>
      <div className="matrix"><table aria-label="设备权限"><thead><tr><th>设备名称</th>{cols.map(m=><th key={m.uid}>{m.username}</th>)}</tr></thead>
        <tbody>{places(v).map(r=>{
          const ds=rows.filter(d=>d.room===r.id)
          return ds.length?<Fragment key={r.id}>
            <tr><th className="area" colSpan={cols.length+1}>{r.name}</th></tr>
            {ds.map(d=><tr key={d.id}><th scope="row">{d.name}</th>{cols.map(m=>{
              const n=level(m.uid,d.id)
              const label=[m.username,r.name,d.name].join(' · ')
              const detail=label+' · '+hints[n]
              return <td key={m.uid}><select data-level={n} title={detail} aria-label={label} value={n} disabled={busy}
                onMouseEnter={()=>hint(detail)} onFocus={()=>hint(detail)} onBlur={()=>hint('')} onMouseLeave={()=>hint('')}
                onChange={e=>{hint('');apply([{uid:m.uid,device:d.id,before:n,level:+e.target.value}])}}>
                {labels.map((s,i)=><option key={s} value={i} disabled={i===2&&v.catalog[d.kind].level!==2}>{s}</option>)}
              </select></td>
            })}</tr>)}
          </Fragment>:null
        })}</tbody>
      </table></div>
    </>}
  </section>
}

function formatTime(seconds:number,zone?:string){
  const time=new Date(seconds*1000)
  try{return time.toLocaleString('zh-CN',{timeZone:zone})}
  catch{return time.toLocaleString('zh-CN')}
}

export function Logs({v,show}:{v:Props['v'];show:(panel:string)=>void}){
  return <section className="paper mt-6">
    {!v.logs.length&&<small>还没有可见的操作记录</small>}
    {v.logs.map(l=>{
      const found=v.devices.some(d=>d.id===l.device)
      return <button key={l.id} className="row logRow" disabled={!found} onClick={()=>show('详情/'+l.device)}>
        <div className="grow"><b>{l.name} · {l.action}</b><small>{l.actor} · {formatTime(l.created,v.home?.zone)}{!found?' · 已移出':''}</small></div>
        <span className={l.result==='成功'?'text-green-800':'text-amber-800'}>{l.result}</span>
      </button>
    })}
  </section>
}
