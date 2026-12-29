import { useState } from 'react'
import { request } from '../auth'
import type { Props } from './model'

export function Packages({v,post}:Props){
  const [busy,set]=useState(false)
  const [error,fail]=useState('')
  const h=v.home, owner=v.role==='owner'
  async function save(){
    try{
      fail('')
      const data=await request('homes/'+h!.id+'/package')
      const link=document.createElement('a')
      link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))
      link.download=h!.name+'.json'
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),5000)
    }catch(e){fail((e as Error).message)}
  }
  async function read(file:File,replace=false){
    fail('')
    set(true)
    try{
      const data=JSON.parse(await file.text())
      if(!data||typeof data!=='object')throw Error()
      if(replace&&!confirm('用 '+file.name+' 重载「'+h!.name+'」？当前设备、成员、日志和待执行指令将被替换。'))return
      await post(replace?'homes/'+h!.id+'/reload':'import',data)
    }catch{fail('无法读取家庭 JSON，请检查文件。')}
    finally{set(false)}
  }
  function upload(label:string,replace=false){
    return <label className={'file '+(replace?'danger':'soft')} onDragOver={e=>e.preventDefault()} onDrop={e=>{
      e.preventDefault()
      if(!busy&&e.dataTransfer.files[0])read(e.dataTransfer.files[0],replace)
    }}>{label}<input type="file" accept=".json,application/json" disabled={busy} onChange={e=>{
      const f=e.target.files?.[0]
      if(f)read(f,replace)
      e.target.value=''
    }}/></label>
  }
  function demo(phase:string,name:string,style:string){
    const id=v.demos[phase]
    const current=v.houses.find(a=>a.houseId===id)
    if(id===null)return <small>「{name}」已创建，请凭邀请码加入。</small>
    const label=current?'进入演示家庭':phase==='phase5'?'新建户型演示家庭':'新建演示家庭'
    return <button className={style} disabled={busy||id===v.houseId} onClick={async()=>{
      set(true)
      await post('demo/'+phase)
      set(false)
    }}>{id===v.houseId?'当前演示家庭':label}「{current?.name??name}」</button>
  }
  async function remove(){
    if(!h)return
    const name=prompt('删除「'+h.name+'」后，所有成员都将失去该家庭的设备、户型、自动化和日志，无法撤销。请输入家庭名称确认。')
    if(name===null)return
    if(name!==h.name){fail('家庭名称不匹配，未删除。');return}
    fail('')
    set(true)
    await post('homes/'+h.id+'/delete',{name})
    set(false)
  }
  return <div className="stack">
    {demo('phase5','栖霞庭 8-1602','accent')}
    <small>三室两厅 · 25 台智能设备 · 7 条规则，含完整户型和家具。</small>
    {demo('phase4','晴川里 11-402','soft')}
    <small>包含 25 台模拟设备和 7 条规则，保留原有家庭。</small>
    {upload('导入家庭 JSON')}
    {h&&owner&&<button className="soft" disabled={busy} onClick={save}>导出家庭 JSON</button>}
    {h?.demo===1&&owner&&upload('重载当前演示家庭',true)}
    <small>选择或拖入文件。导入会新建演示家庭，成员需凭邀请码重新加入。</small>
    {!!v.pending?.length&&owner&&<small>待加入 · {v.pending.map(m=>m.username+(m.role==='admin'?'（加入后请重新任命管理员）':'')).join('、')}</small>}
    {h&&owner&&<button className="danger" disabled={busy} onClick={remove}>删除家庭</button>}
    {error&&<p role="alert">{error}</p>}
  </div>
}
