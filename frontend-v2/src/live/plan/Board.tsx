import {useEffect,useRef,useState,useLayoutEffect,type PointerEvent as Pointer,type WheelEvent,type DragEvent} from 'react'
import {Maximize,Minus,Plus} from 'lucide-react'
import type {View} from '../model'
import {ObjectView,Ground,Structure,paintOrder,position,summary,layers} from './Drawing'
import {type Item,type Opening,type Plan,type Point,type Mode,anchor,center,extent,gates,magnet,nearest,place,problem,rectangle,erase,addWall,snap,uid,rotate,install,lib,dist,clamp} from './geometry'

type Drag={start:Point;client:Point;action:string;part?:Item;hole?:Opening;handle?:Point;pan?:Point}
type Camera={x:number;y:number;s:number}
type Edit={plan:Plan;item?:Item;error:string;id?:string}
type Props={
  v:View;p:Plan;mode:Mode;tool:string;choose:(s:string)=>void;selected:string;select:(s:string)=>void
  armed?:Item;arm:(i?:Item)=>void;commit:(p:Plan,sel?:string,moved?:Item)=>boolean
  width:number;flip:boolean;side:number;roomID:string;room:(s:string)=>void;assign:(id:string,r:string)=>void
  focus?:{id:string};show:(s:string)=>void;note:(s:string)=>void;fitKey:number;layer:number;setLayer:(n:number)=>void
}
export function Board({v,p,mode,tool,choose,selected,select,armed,arm,commit,width,flip,side,roomID,room,assign,focus,show,note,fitKey,layer,setLayer}:Props){
  const svg=useRef<SVGSVGElement>(null)
  const [size,resize]=useState<Point>([800,600])
  const [camera,view]=useState<Camera>()
  const [start,line]=useState<Point>()
  const [mouse,point]=useState<Point>()
  const drag=useRef<Drag|undefined>(undefined)
  const [box,frame]=useState<Point>()
  const [edit,preview]=useState<Edit>()
  const [hover,tip]=useState('')
  const timer=useRef(0),over=useRef(''),space=useRef(false)
  const editing=mode!=='浏览',hard=mode==='硬装'
  useLayoutEffect(()=>{
    const el=svg.current!
    const observer=new ResizeObserver(()=>resize([el.clientWidth,el.clientHeight]))
    observer.observe(el);return ()=>observer.disconnect()
  },[])
  const [W,H]=size
  const bounds=extent(p)
  const initial:Camera={x:bounds.x+bounds.w/2,y:bounds.y+bounds.h/2,s:Math.max(.001,Math.min((W-74)/Math.max(3200,bounds.w),(H-(hard?190:120))/Math.max(2600,bounds.h)))}
  const cam=camera||initial
  const scale=cam.s
  const tx=W/2-cam.x*scale,ty=H/2-cam.y*scale+(hard?6:-14)
  const screen=([x,y]:Point):Point=>[x*scale+tx,y*scale+ty]
  function world(e:{clientX:number;clientY:number}):Point{
    const rect=svg.current!.getBoundingClientRect()
    return [(e.clientX-rect.left-tx)/scale,(e.clientY-rect.top-ty)/scale]
  }
  function zoom(f:number,c:Point=[cam.x,cam.y]){
    const s=clamp(scale*f,.0008,.75)
    view({x:c[0]-(c[0]-cam.x)*scale/s,y:c[1]-(c[1]-cam.y)*scale/s,s})
  }
  function leave(){clearTimeout(timer.current);over.current='';tip('')}
  function reset(){line(undefined);frame(undefined);point(undefined);preview(undefined);drag.current=undefined;leave()}
  useEffect(()=>{reset()},[tool,mode,fitKey])
  useEffect(()=>{if(!armed)preview(undefined)},[armed])
  useEffect(()=>{view(undefined)},[mode,fitKey])
  useEffect(()=>{
    const i=p.items.find(i=>i.id===focus?.id)
    if(i){select(i.id);view({x:i.x,y:i.y,s:Math.max(initial.s,.095)})}
  },[focus])
  useEffect(()=>{
    function key(e:KeyboardEvent){
      if((e.target as HTMLElement)?.matches('input,select,textarea')||document.querySelector('dialog[open]'))return
      if(e.code==='Space'&&!(e.target as HTMLElement).closest('button,[role=button]')){e.preventDefault();space.current=true}
      if(e.key==='Escape')reset()
    }
    const up=(e:KeyboardEvent)=>{if(e.code==='Space')space.current=false}
    window.addEventListener('keydown',key);window.addEventListener('keyup',up)
    return ()=>{clearTimeout(timer.current);window.removeEventListener('keydown',key);window.removeEventListener('keyup',up)}
  },[])
  function hoverOn(e:Pointer){
    const id=(e.target as Element).closest('[data-item]')?.getAttribute('data-item')||''
    if(id===over.current)return
    leave()
    if(p.items.some(i=>i.id===id&&i.device)){over.current=id;timer.current=window.setTimeout(()=>tip(id),1500)}
  }
  function moved(i:Item,q:Point){
    const item=anchor(p,i,q),plan=place(p,item)
    return {item,plan,error:problem(plan),id:i.id}
  }
  function opening(q:Point,hole?:Opening):Edit{
    const m=nearest(p.walls,q)
    if(!m||m.gap>Math.max(250,16/scale))return {plan:p,error:'请将门窗放到墙上'}
    const o:Opening={...(hole||{id:uid(),kind:tool as Opening['kind'],width,side,flip}),wall:m.w.id,t:m.t}
    const plan=install(p,o)
    return {plan,error:problem(plan),id:o.id}
  }
  function apply(a:Edit){
    preview(undefined)
    if(a.error){note(a.error);return}
    if(commit(a.plan,a.id,a.item)){arm();if(tool in gates)choose('选择')}
  }
  function down(e:Pointer<SVGSVGElement>){
    if(e.button===2)return
    leave();room('');note('')
    const q=snap(world(e),p.grid)
    const el=e.target as Element
    const hit=p.items.find(i=>i.id===el.closest('[data-item]')?.getAttribute('data-item'))
    const id=el.closest('[data-part]')?.getAttribute('data-part')||hit?.parent||''
    const pan=space.current||e.button===1||tool==='平移'
    if(!camera)view(initial)
    const startDrag=(action:string,extra:Partial<Drag>={})=>{
      e.currentTarget.setPointerCapture(e.pointerId)
      drag.current={action,client:[e.clientX,e.clientY],start:q,...extra}
    }
    if(pan){startDrag('pan',{pan:[cam.x,cam.y]});return}
    if(!editing){
      if(hit?.device){startDrag('open',{part:hit,pan:[cam.x,cam.y]});return}
      select('');startDrag('pan',{pan:[cam.x,cam.y]});return
    }
    if(armed){apply(moved(armed,q));return}
    if(hard){
      if(tool==='墙体'){
        if(start){
          const b=magnet(start,q)
          if(commit(addWall(p,start,b)))line(b)
        }else line(q)
        return
      }
      if(tool==='矩形'||tool==='擦除'){startDrag(tool);frame(q);point(q);return}
      if(tool in gates){apply(opening(q));return}
      select(id)
      const hole=p.openings.find(o=>o.id===id)
      if(hole)startDrag('hole',{hole})
      else if(!id)startDrag('pan',{pan:[cam.x,cam.y]})
      return
    }
    select(hit?.id||'')
    if(!hit){startDrag('pan',{pan:[cam.x,cam.y]});return}
    const handle=el.getAttribute('data-handle')?.split(',').map(Number) as Point|undefined
    startDrag('move',{part:hit,handle})
  }
  function transform(g:Drag,q:Point):Edit{
    if(g.hole)return opening(q,g.hole)
    const i=g.part!
    const [dx,dy]=[q[0]-g.start[0],q[1]-g.start[1]]
    if(g.handle){
      const [u,t]=g.handle,[a,b]=rotate([dx,dy],-i.r)
      const w=clamp(i.w+Math.round(u*a/p.grid)*p.grid,100,20000),h=clamp(i.h+Math.round(t*b/p.grid)*p.grid,100,20000)
      const [x,y]=rotate([(w-i.w)*u/2,(h-i.h)*t/2],i.r)
      const item={...i,w,h,x:i.x+Math.round(x),y:i.y+Math.round(y)}
      const plan=place(p,item)
      return {plan,item,id:i.id,error:problem(plan)}
    }
    return moved(i,[i.x+dx,i.y+dy])
  }
  function move(e:Pointer<SVGSVGElement>){
    const g=drag.current,q=snap(world(e),p.grid)
    if(g?.pan){
      view({...cam,x:g.pan[0]-(e.clientX-g.client[0])/scale,y:g.pan[1]-(e.clientY-g.client[1])/scale})
      return
    }
    if(!g)hoverOn(e)
    if(g?.part||g?.hole)preview(transform(g,q))
    else if(armed)preview(moved(armed,q))
    else if(hard&&tool in gates)preview(opening(q))
    else if(start||g)point(start?magnet(start,q):q)
  }
  function up(e:Pointer<SVGSVGElement>){
    const g=drag.current
    drag.current=undefined
    if(!g)return
    const q=snap(world(e),p.grid)
    const clicked=dist(g.client,[e.clientX,e.clientY])<4
    if(g.action==='open'&&clicked&&g.part?.device)show('详情/'+g.part.device)
    if(g.action==='矩形'||g.action==='擦除'){
      frame(undefined)
      if(!clicked)commit(g.action==='矩形'?rectangle(p,g.start,q):erase(p,g.start,q))
    }else if(!g.pan&&(g.part||g.hole)){
      if(!clicked)apply(transform(g,q))
      else preview(undefined)
    }
  }
  function drop(e:DragEvent<SVGSVGElement>,done:boolean){
    e.preventDefault()
    if(!armed)return
    const a=moved(armed,snap(world(e),p.grid))
    if(done)apply(a)
    else preview(a)
  }
  const current=edit?.plan||p
  const hoverItem=p.items.find(i=>i.id===(roomID||hover)),device=hoverItem&&v.devices.find(d=>d.id===hoverItem.device)
  const [hx,hy]=hoverItem?screen(position(p,hoverItem)):[0,0]
  const picked=p.items.find(a=>a.id===selected)
  const pickedOpening=p.openings.find(a=>a.id===selected)
  const pickedWall=p.walls.find(a=>a.id===(pickedOpening?.wall||selected))
  const selectedX=picked?picked.x:pickedWall?pickedWall.a[0]+(pickedWall.b[0]-pickedWall.a[0])*(pickedOpening?pickedOpening.t/dist(pickedWall.a,pickedWall.b):.5):0
  const leftInspector=editing&&selectedX*scale+tx>W-275
  const invalid=edit?.error
  const ordered=[...current.items].sort((a,b)=>paintOrder(a)-paintOrder(b))
  const hint=armed?'点按放置 '+lib[armed.kind].name:tool==='墙体'?'逐点连线 · 右键结束':tool==='矩形'?'拖动对角线绘制四面墙':tool==='擦除'?'拖出矩形擦除框内墙段':tool in gates?'点按墙体安装':''
  return <div className={'drawing '+(leftInspector?'clearRight':'')}>
    <svg ref={svg} className={'plot '+(tool==='平移'?'panning':armed||hard&&tool!=='选择'?'placing':'')}
      aria-label="二维户型画布" onPointerDown={down} onPointerMove={move} onPointerUp={up}
      onPointerCancel={reset} onPointerLeave={()=>{leave();if(!drag.current)preview(undefined)}}
      onWheel={(e:WheelEvent)=>{leave();zoom(Math.exp(-clamp(e.deltaY,-200,200)*.0025),world(e))}}
      onContextMenu={e=>{e.preventDefault();reset();choose('选择');arm()}}
      onDragOver={e=>drop(e,false)} onDrop={e=>drop(e,true)} onDragLeave={()=>preview(undefined)}>
      <defs>

        {[p.grid,1000].map(g=><pattern key={g} id={'mesh'+g} width={g} height={g} patternUnits="userSpaceOnUse">
          <path d={'M0 '+g+'V0H'+g} fill="none" stroke="#8f826f" opacity={g===1000?.36:.19} strokeWidth={1.4/scale}/>
        </pattern>)}
      </defs>
      <g transform={'translate('+tx+' '+ty+') scale('+scale+')'} data-world="">
        <Ground p={p}/>
        {editing&&[p.grid,1000].map(g=>g*scale>4&&<rect key={g} x={-tx/scale} y={-ty/scale} width={W/scale} height={H/scale} fill={'url(#mesh'+g+')'}/>)}
        <Structure p={current} v={v} selected={edit?.id||selected} scale={scale}/>
        <g opacity={hard?.45:1}>{ordered.map(i=><ObjectView key={i.id} i={i} d={v.devices.find(d=>d.id===i.device)} v={v} p={current}
          mode={mode} layer={editing?0:layer} selected={selected===i.id||edit?.id===i.id} scale={scale}
          invalid={!!invalid&&edit?.id===i.id} onOpen={()=>show('详情/'+i.device)}/>)}</g>
        {box&&mouse&&<rect x={Math.min(box[0],mouse[0])} y={Math.min(box[1],mouse[1])} width={Math.abs(mouse[0]-box[0])} height={Math.abs(mouse[1]-box[1])}
          stroke={tool==='擦除'?'#cd5444':'#be712d'} strokeWidth={2/scale} fill={tool==='擦除'?'#cd544425':'#db872325'}/>}
        {start&&<g stroke="#b55b21" strokeWidth={3/scale} pointerEvents="none">
          <circle cx={start[0]} cy={start[1]} r={4/scale} fill="white"/>
          {mouse&&<><line x1={start[0]} y1={start[1]} x2={mouse[0]} y2={mouse[1]}/>
            <text x={mouse[0]} y={mouse[1]-16/scale} stroke="none" fill="#995425" fontSize={14/scale}>{(dist(start,mouse)/1000).toFixed(2)} m</text></>}
        </g>}
      </g>
    </svg>
    {(invalid||hint)&&<span className={'boardHint '+(invalid?'invalid':'')}>{invalid||hint}</span>}
    {device&&hoverItem&&<div className={'planGlass placeTip '+(roomID?'prompt':'')} style={{left:clamp(hx,110,W-110),top:clamp(hy-25,roomID?152:90,H-20)}}>
      <b>{device.name}</b>
      {roomID?<><label>所属房间<select value={device.room} onChange={e=>assign(device.id,e.target.value)}>
        {v.rooms.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}<option value="whole">全屋</option><option value="unassigned">未分配</option>
      </select></label><button onClick={()=>room('')}>保持不变</button></>:<small><i className={device.issue?'bad':''}/>{summary(v,device)}</small>}
    </div>}
    {!editing&&<div className="planGlass mapLayers">{layers.map((name,i)=><button aria-pressed={layer===i} key={name} onClick={()=>setLayer(i)}>{name}</button>)}</div>}
    <div className="planGlass zoomTools"><button aria-label="缩小" onClick={()=>zoom(.8)}><Minus size={16}/></button><button onClick={()=>view(undefined)}>{Math.round(scale/initial.s*100)}%</button>
      <button aria-label="放大" onClick={()=>zoom(1.25)}><Plus size={16}/></button><button title="适合窗口" aria-label="适合窗口" onClick={()=>view(undefined)}><Maximize size={16}/></button></div>
  </div>
}
