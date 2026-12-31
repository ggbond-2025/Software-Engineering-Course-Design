import {useEffect,useRef,useState} from 'react'
import {ChevronDown,Download,Eraser,Hand,LayoutTemplate,MousePointer2,PanelLeft,Plus,Redo2,Square,Trash2,Undo2,Upload,Waypoints} from 'lucide-react'
import {request} from '../../auth'
import {Modal} from '../../ui'
import type {Props} from '../model'
import {AddDevice} from '../Devices'
import {Board} from './Board'
import {Inspector,Shelf} from './Panels'
import {blank,doorWarning,newItem,lib,remove,install,place,gates,problem,uid,type Mode,type Plan,type Item,type Opening} from './geometry'
import one from '../../../../examples/plans/one.json'
import two from '../../../../examples/plans/two.json'
import './plan.css'

type Options=Props&{show:(name:string)=>void;locate?:string;error:string;clear:()=>void}
type Session={plan:Plan;revision:string;back:Plan[];next:Plan[]}
const tools=[['选择',MousePointer2],['平移',Hand],['墙体',Waypoints],['矩形',Square],['擦除',Eraser]] as const
export function Floor({v,post,show,locate,error,clear}:Options){
  const manage=v.role!=='member'
  const [mode,setMode]=useState<Mode>('浏览')
  const [session,set]=useState<Session>()
  const [tool,choose]=useState('选择')
  const [selected,select]=useState('')
  const [armed,arm]=useState<Item>()
  const [roomID,room]=useState('')
  const [width,wide]=useState(900),[side,direction]=useState(-1),[flip,reverse]=useState(false)
  const [layer,setLayer]=useState(0)
  const [shelf,expand]=useState(true),[smart,switchTab]=useState(false)
  const [message,note]=useState('')
  const [focus,focusOn]=useState<{id:string}>()
  const [fitKey,fit]=useState(0)
  const [busy,lock]=useState(false)
  const [dialog,panel]=useState('')
  const copy=useRef<Item|undefined>(undefined)
  const file=useRef<HTMLInputElement>(null)
  const p=session?.plan||v.plan||blank()
  const editing=!!session,hard=mode==='硬装'
  const i=p.items.find(a=>a.id===selected)
  const o=p.openings.find(a=>a.id===selected)
  const w=p.walls.find(a=>a.id===selected)
  const empty=!p.items.length&&!p.walls.length
  const changed=session&&JSON.stringify(p)!==JSON.stringify(v.plan||blank())
  function clearSelection(){select('');room('');arm(undefined);choose('选择');note('');clear()}
  function start(m:Mode){
    clearSelection();expand(true);setMode(m);setLayer(0)
    if(m==='浏览')set(undefined)
    else if(!session)set({plan:p,revision:v.planRevision||'',back:[],next:[]})
  }
  useEffect(()=>{
    const item=v.plan?.items.find(a=>a.device===locate)
    if(item)focusOn({id:item.id})
  },[locate])
  useEffect(()=>{
    if(!message)return
    const t=setTimeout(()=>note(''),4200)
    return ()=>clearTimeout(t)
  },[message])
  useEffect(()=>{
    if(!changed)return
    const warn=(e:BeforeUnloadEvent)=>{e.preventDefault();e.returnValue=true}
    window.addEventListener('beforeunload',warn)
    return ()=>window.removeEventListener('beforeunload',warn)
  },[changed])
  function commit(plan:Plan,sel='',moved?:Item){
    if(!session||busy)return false
    const msg=problem(plan)
    if(msg){note(msg);return false}
    const warning=doorWarning(plan)
    if(warning&&warning!==doorWarning(p))note(warning)
    const removed=p.items.filter(a=>a.device&&!plan.items.some(b=>b.device===a.device))
    if(removed.length)note(removed.length+' 台设备已返回未布放列表')
    if(JSON.stringify(plan)!==JSON.stringify(p)){
      set({...session,plan,back:[...session.back.slice(-59),p],next:[]})
      if(moved?.device&&moved.kind!=='people')room(moved.id)
      else room('')
    }
    select(sel);return true
  }
  function undo(forward=false){
    if(!session||busy)return
    const {back,next}=session
    const plan=(forward?next:back).at(-1)
    if(!plan)return
    clearSelection()
    set({...session,plan,back:forward?[...back,p]:back.slice(0,-1),next:forward?next.slice(0,-1):[...next,p]})
  }
  function drop(){
    if(!selected)return
    const n=remove(p,selected)
    if(p.items.length-n.items.length>Number(!!i)&&!confirm('同时移除关联的布置？智能设备仍会保留在家庭中。'))return
    commit(n)
  }
  function change(item:Item){commit(place(p,item),item.id)}
  function gate(opening:Opening){commit(install(p,opening),opening.id)}
  async function save(){
    if(!session||busy)return
    lock(true)
    if(!changed||await post('plan',{revision:session.revision,plan:p})){
      start('浏览');note('户型已保存')
    }
    lock(false)
  }
  async function assign(id:string,r:string){
    const d=v.devices.find(d=>d.id===id)
    if(d&&await post('devices/'+id,{room:r,name:d.name})){
      room('');note('设备所属房间已更新，取消布置不会撤回此修改')
    }
  }
  async function load(data:unknown){
    try{
      const plan=await request<Plan>('homes/'+v.houseId+'/plan/preview','POST',data as object)
      if(!empty&&!confirm('用此户型替换当前图纸？已接入设备会保留，点击完成后生效。'))return
      clearSelection();panel('')
      if(session)commit(plan)
      else {setMode('硬装');set({plan,revision:v.planRevision||'',back:[p],next:[]})}
      fit(n=>n+1)
    }catch(e){panel('');note((e as Error).message)}
  }
  function download(){
    const link=document.createElement('a')
    const ids=new Set(p.items.filter(i=>i.device).map(i=>i.id))
    const items=p.items.filter(i=>!i.device).map(({room,...i})=>
      i.parent&&ids.has(i.parent)?{...i,parent:null}:i)
    link.href=URL.createObjectURL(new Blob([JSON.stringify({...p,items},null,2)],{type:'application/json'}))
    link.download=v.home?.name+'-户型.json';link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),3000)
  }
  function focusItem(item:Item){clearSelection();select(item.id);focusOn({id:item.id})}
  useEffect(()=>{
    if(!editing||!manage)return
    function key(e:KeyboardEvent){
      if(document.querySelector('dialog[open]')||(e.target as HTMLElement)?.matches('input,select,textarea'))return
      const cmd=e.metaKey||e.ctrlKey,k=e.key.toLowerCase()
      if(cmd&&k==='z')undo(e.shiftKey)
      else if(cmd&&k==='s')save()
      else if(cmd&&k==='c'&&i&&!i.device)copy.current=i
      else if(cmd&&k==='v'&&copy.current&&!hard){choose('选择');arm({...copy.current,id:uid(),parent:undefined})}
      else if(k==='escape')clearSelection()
      else if(k==='delete'||k==='backspace')drop()
      else if(k==='r'&&!cmd&&(i||armed)){
        const item=(armed||i)!
        if(['floor','ceiling','rug'].includes(lib[item.kind].layer)){
          const turned={...item,r:(item.r+45)%360}
          if(armed)arm(turned);else change(turned)
        }
      }else return
      e.preventDefault()
    }
    window.addEventListener('keydown',key)
    return ()=>window.removeEventListener('keydown',key)
  })
  if(!v.home?.layout)return <section className="paper stack mt-6"><h2>户型已关闭</h2>
    <p>已保存的图纸仍然保留，设备和自动化可照常使用。</p>
    {manage&&<button className="accent self-start" onClick={()=>show('家庭资料')}>前往家庭资料启用</button>}</section>
  if(editing&&!manage)return null
  const menu=<label className="modeSelect"><select aria-label="户型模式" value={mode} onChange={e=>start(e.target.value as Mode)}>
    {!editing&&<option value="浏览">浏览</option>}<option value="硬装">编辑硬装</option><option value="布置">布置家具</option>
  </select><ChevronDown size={14}/></label>
  const files=<>
    <button aria-label="户型模板" title="户型模板" onClick={()=>panel('户型模板')}><LayoutTemplate size={18}/></button>
    <button aria-label="导入户型" title="导入独立户型 JSON" onClick={()=>file.current?.click()}><Upload size={18}/></button>
    <input type="file" hidden ref={file} aria-label="户型 JSON" accept=".json,application/json" onChange={async e=>{
      const f=e.target.files?.[0];e.target.value=''
      if(f)try{await load(JSON.parse(await f.text()))}catch{note('无法读取户型文件')}
    }}/>
    <button aria-label="导出户型" title="仅导出建筑和普通家具" disabled={empty} onClick={download}><Download size={18}/></button>
  </>
  return <div className={'floorPage '+(editing?'editing':'')}>
    <div className="planTop">
      {editing?<><button className="soft" disabled={busy} onClick={()=>{if(!changed||confirm('放弃本次未保存的户型修改？'))start('浏览')}}>取消</button>
        <button title="撤销" aria-label="撤销" disabled={!session.back.length||busy} onClick={()=>undo()}><Undo2 size={18}/></button>
        <button title="重做" aria-label="重做" disabled={!session.next.length||busy} onClick={()=>undo(true)}><Redo2 size={18}/></button>
        {menu}<span className="grow"/><label className="gridPick"><select aria-label="网格间距" value={p.grid} onChange={e=>commit({...p,grid:+e.target.value})}>
          <option value={100}>10 cm</option><option value={200}>20 cm</option></select></label>
        {hard&&<>{files}<button title="清空户型" aria-label="清空户型" onClick={()=>{if(confirm('清空建筑与家具？所有智能设备仍保留在家庭中。')){clearSelection();commit(blank());fit(n=>n+1)}}}><Trash2 size={18}/></button></>}
        <button className="accent" disabled={busy} onClick={save}>{busy?'保存中…':'完成'}</button></>:
        <>{manage&&menu}<small className="grow">{v.home.name}　·　{p.items.filter(a=>a.device).length} 台设备已布放</small>{manage&&files}</>}
    </div>
    <div className="boardArea">
      {mode==='布置'&&(shelf?<Shelf v={v} p={p} arm={a=>{arm(a);if(a){room('');select('');choose('选择')}}} armed={armed}
        smart={smart} switchTab={switchTab} focus={focusItem} close={()=>expand(false)} add={()=>panel('接入新设备')}/>:
        <button className="planGlass openShelf" aria-label="展开资源库" onClick={()=>expand(true)}><PanelLeft size={20}/></button>)}
      <Board {...{v,p,mode,tool,choose,selected,select,armed,arm,commit,width,flip,side,roomID,room,assign,focus,show,note,fitKey,layer,setLayer}}/>
      {hard&&<div className="planGlass buildTools">
        {tools.map(([name,Icon])=><button key={name} aria-pressed={tool===name} onClick={()=>{clearSelection();choose(name)}}><Icon size={17}/>{name}</button>)}
        <select aria-label="添加门窗" value={tool in gates?tool:''} onChange={e=>{clearSelection();choose(e.target.value);wide(e.target.value==='window'?1500:e.target.value==='double'?1600:e.target.value==='passage'?500:900)}}>
          <option disabled value="">门窗</option>{Object.entries(gates).map(([key,t])=><option key={key} value={key}>{t}</option>)}</select>
        {tool in gates&&<>
          <label>宽 cm<input type="number" aria-label="门窗宽度" min="20" max="2000" value={width/10} onChange={e=>wide(Math.round(+e.target.value*10))}/></label>
          {['single','double'].includes(tool)&&<button onClick={()=>direction(-side)}>{side===1?'向内':'向外'}</button>}
          {['single','slide'].includes(tool)&&<button onClick={()=>reverse(!flip)}>{flip?'向左':'向右'}</button>}
        </>}
      </div>}
      {editing&&<Inspector {...{i,o,w,v,drop,change,gate,show}} close={()=>select('')} room={()=>room(selected)}/>}
      {!editing&&empty&&<div className="planEmpty stack"><LayoutTemplate size={44}/><h2>从一张户型图开始</h2>
        {manage?<><p>绘制墙体，或选一个模板再调整。房间与设备会保留。</p>
          <div className="options"><button className="accent" onClick={()=>start('硬装')}>绘制户型</button><button onClick={()=>panel('户型模板')}>选择模板</button>
          <button onClick={()=>file.current?.click()}>导入 JSON</button></div></>:<p>等待管理员添加户型</p>}</div>}
      {(message||error)&&!dialog&&<button role="status" className="planMessage" onClick={()=>{clear();note('')}}>{error||message}　×</button>}
    </div>
    {dialog&&<Modal title={dialog} close={()=>{panel('');clear()}}>
      {dialog==='户型模板'?<div className="stack">
        <small>模板仅包含建筑结构，可编辑后再保存。完整演示住宅请从「房屋设置 → 家庭数据」新建「栖霞庭 8-1602」。</small>
        {[one,two].map((template,index)=><button className="choice row" key={index} onClick={()=>load(template)}>
          <svg width="136" viewBox="-200 -200 9400 7400">{template.walls.map(w=><line key={w.id} x1={w.a[0]} y1={w.a[1]} x2={w.b[0]} y2={w.b[1]} stroke="#84654e" strokeWidth="140"/>)}</svg>
          <b>{index?'两室一厅':'一室一厅'}</b><Plus size={18}/></button>)}</div>:
        <AddDevice v={v} post={post} created={(device,kind)=>{clearSelection();arm(newItem(kind,device))}}
          close={()=>{panel('');switchTab(true);note('设备已接入，点按画布放置，按 Esc 可稍后布放')}}/>}
      {error&&<p role="alert">{error}</p>}
    </Modal>}
  </div>
}
