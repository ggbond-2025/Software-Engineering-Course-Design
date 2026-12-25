import {useState} from 'react'
import {Armchair,Bath,Bed,BookOpen,Box,CookingPot,DoorOpen,Flower2,Grid2X2,Plus,RotateCw,Trash2,Utensils,X,Zap} from 'lucide-react'
import {locationName,places,type View} from '../model'
import {Thumb,palette} from './Drawing'
import {dist,gates,lib,newItem,type Item,type Opening,type Plan,type Wall} from './geometry'

const groups=[['全部',Grid2X2],['客厅',Armchair],['卧室',Bed],['书房',BookOpen],['厨房',CookingPot],['餐厅',Utensils],['卫浴',Bath],['玄关',DoorOpen],['装饰',Flower2],['其他',Box]] as const
const layerNames:Record<string,string>={floor:'地面',rug:'地面装饰',wall:'吸附墙面',window:'挂载窗户',door:'挂载门扇',opening:'挂载门窗',ceiling:'天花板'}
type ShelfProps={v:View;p:Plan;arm:(i?:Item)=>void;armed?:Item;add:()=>void;focus:(i:Item)=>void;close:()=>void;smart:boolean;switchTab:(smart:boolean)=>void}
export function Shelf({v,p,arm,armed,add,focus,close,smart,switchTab}:ShelfProps){
  const [group,choose]=useState('全部')
  const [q,search]=useState('')
  const [room,filter]=useState('')
  const furniture=Object.entries(lib).filter(([k,s])=>!v.catalog[k]&&(group==='全部'||s.group===group)&&s.name.includes(q.trim()))
  const devices=v.devices.filter(d=>(!room||room===d.room)&&d.name.includes(q.trim()))
  const free=devices.filter(d=>!p.items.some(i=>i.device===d.id))
  const placed=devices.filter(d=>!free.includes(d))
  function tile(k:string,name:string,id?:string){
    return <button draggable key={id||k} className={'sample '+(id?'electric':'')} aria-label={name}
      aria-pressed={!!armed&&armed.kind===k&&armed.device===id} title={name+' · 点击或拖入画布'}
      onClick={()=>arm(newItem(k,id))}
      onDragStart={e=>{e.dataTransfer.effectAllowed='copy';e.dataTransfer.setData('text/plain',name);arm(newItem(k,id))}}
      onDragEnd={()=>arm(undefined)}>
      {id&&<Zap size={13} fill="#da9434"/>}<Thumb kind={k}/><span>{name}</span>
    </button>
  }
  return <section className="shelf planGlass stack">
    <div className="row"><b>资源库</b><button aria-label="收起资源库" onClick={close}><X size={18}/></button></div>
    <div className="switcher">{['普通家具','智能设备'].map((t,i)=><button key={t} aria-pressed={!!i===smart}
      onClick={()=>{switchTab(!!i);search('');arm()}}>{t}</button>)}</div>
    <input type="search" aria-label="搜索资源" placeholder={smart?'搜索已接入设备':'搜索家具'} value={q} onChange={e=>search(e.target.value)}/>
    {smart?<><div className="row"><select aria-label="设备所属房间" value={room} onChange={e=>filter(e.target.value)}><option value="">全部房间</option>
      {places(v).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select>
      <button aria-label="接入新设备" title="接入新设备" className="accent" onClick={add}><Plus size={18}/></button></div>
      <small>未布放 · {free.length}</small></>:
      <div className="furnGroups">{groups.map(([g,Icon])=><button key={g} aria-pressed={g===group} onClick={()=>choose(g)}>
        <Icon size={18}/>{g}</button>)}</div>}
    <div className="shelfScroll">
      <div className="samples">{smart?free.map(d=>tile(d.kind,d.name,d.id)):furniture.map(([k,s])=>tile(k,s.name))}</div>
      {!(smart?free:furniture).length&&<small>{smart?'没有待布放的设备，可点 ＋ 接入。':'没有找到家具'}</small>}
      {smart&&!!placed.length&&<details className="mt-3"><summary>已布放 · {placed.length}</summary>
        {placed.map(d=><button className="row logRow" key={d.id} onClick={()=>focus(p.items.find(i=>i.device===d.id)!)}>{d.name}<small>{locationName(v,d.room)}</small></button>)}</details>}
    </div>
    <small>拖入画布，或选中后点按放置</small>
  </section>
}

function Dimension({title,value,set,min=100}:{title:string;value:number;set:(n:number)=>void;min?:number}){
  return <label>{title}（cm）<input key={value} type="number" min={min/10} max={2000} defaultValue={value/10}
    onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur()}}
    onBlur={e=>{const n=Number(e.target.value)*10;e.target.value=String(value/10);if(n!==value&&n>=min&&n<=20000)set(Math.round(n))}}/></label>
}
type InspectProps={i?:Item;o?:Opening;w?:Wall;v:View;close:()=>void;drop:()=>void;change:(i:Item)=>void;gate:(o:Opening)=>void;show:(s:string)=>void;room:()=>void}
export function Inspector({i,o,w,v,close,drop,change,gate,show,room}:InspectProps){
  const d=v.devices.find(d=>d.id===i?.device)
  const s=i?lib[i.kind]:undefined
  if(!s&&!o&&!w)return null
  return <section className="inspector planGlass stack">
    <div className="row"><b>{d?.name||s?.name||(o?gates[o.kind]:'墙体')}</b><button aria-label="取消选择" onClick={close}><X size={17}/></button></div>
    {i&&s&&<>
      <small>{i.parent&&s.stack?'已放在台面':layerNames[s.layer]} · {i.w/10} × {i.h/10} cm</small>
      {s.resize&&<>
        <div className="row">{([.8,1,1.2]).map((n,j)=><button className="soft" key={n}
          onClick={()=>change({...i,w:Math.round(s.w*n/100)*100,h:Math.round(s.h*n/100)*100,z:s.z})}>{['小','标准','大'][j]}</button>)}</div>
        <div className="row"><Dimension title="宽" value={i.w} set={w=>change({...i,w})}/><Dimension title="深" value={i.h} set={h=>change({...i,h})}/></div>
        <Dimension title="高度" min={10} value={i.z} set={z=>change({...i,z})}/>
      </>}
      {!d&&<div className="swatches">{palette.map((c,j)=><button key={c} aria-label={['米白','浅灰','炭黑','鼠尾草绿','浅棕','焦糖'][j]}
        aria-pressed={i.color===c} style={{background:c}} onClick={()=>change({...i,color:i.color===c?'':c})}/>)}</div>}
      {['floor','ceiling','rug'].includes(s.layer)&&<button className="soft row" onClick={()=>change({...i,r:(i.r+45)%360})}><RotateCw size={16}/>旋转 · {i.r}°</button>}
      {d&&<><button className="soft" onClick={()=>show('详情/'+d.id)}>设备详情</button>
        <button disabled={d.kind==='people'} onClick={room}>所属房间 · {locationName(v,d.room)}</button></>}
    </>}
    {o&&<><Dimension title="宽度" min={200} value={o.width} set={width=>gate({...o,width})}/>
      {['single','double'].includes(o.kind)&&<button className="soft" onClick={()=>gate({...o,side:-o.side})}>反转开启方向</button>}
      {['single','slide'].includes(o.kind)&&<button className="soft" onClick={()=>gate({...o,flip:!o.flip})}>{o.kind==='slide'?'切换推拉方向':'切换铰链侧'}</button>}
      <small>沿墙拖动可调整位置</small></>}
    {w&&<small>长 {(dist(w.a,w.b)/1000).toFixed(2)} m</small>}
    <button className="row danger" onClick={drop}><Trash2 size={16}/>{d?'移除布放':'删除'}</button>
  </section>
}
