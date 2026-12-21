import { useState } from 'react'
import { BedDouble, Sofa, CookingPot, Bath, Sun, BookOpen, DoorOpen, Trees, Car, Utensils } from 'lucide-react'
import type { Room, Props } from './model'

export function RoomIcon({kind}:{kind:string}){
  const Icon=({卧室:BedDouble,客厅:Sofa,厨房:CookingPot,卫生间:Bath,书房:BookOpen,阳台:Sun,儿童房:BedDouble,庭院:Trees,车库:Car,餐厅:Utensils} as Record<string,typeof Sofa>)[kind]||DoorOpen
  return <Icon size={19}/>
}

export function RoomForm({v,post,r,close}:{r?:Room;close:()=>void}&Props){
  function suggest(type:string){
    let name=type
    for(let n=2;v.rooms.some(a=>a.name===name);n++)name=type+n
    return name
  }
  const [kind,type]=useState(r?.kind||v.kinds[0])
  const [name,set]=useState(r?.name||suggest(kind))
  const [busy,lock]=useState(false)
  const path=r?'rooms/'+r.id:'rooms'
  async function save(remove=false){
    lock(true)
    if(await post(path+(remove?'/remove':''),remove?{}:{kind,name}))close()
    lock(false)
  }
  return <form className="stack" onSubmit={e=>{e.preventDefault();save()}}>
    <label>房间类型<select value={kind} onChange={e=>{type(e.target.value);if(!r&&name===suggest(kind))set(suggest(e.target.value))}}>
      {v.kinds.map(k=><option key={k}>{k}</option>)}</select></label>
    <label>房间名称<input required maxLength={40} value={name} onChange={e=>set(e.target.value)}/></label>
    <button className="accent" disabled={busy}>保存房间</button>
    {r&&<button type="button" className="danger" disabled={busy} onClick={()=>{
      if(confirm('删除「'+r.name+'」？'+v.devices.filter(d=>d.room===r.id).map(d=>d.name).join('、')+' 设备将移至未分配，保留已有权限。'))save(true)
    }}>删除房间</button>}
  </form>
}
