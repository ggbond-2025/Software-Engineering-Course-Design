import {useMemo} from 'react'
import {Camera, Sun, Thermometer, Users, Unplug, Lock, LockOpen, DoorOpen, DoorClosed, Scan, Fan} from 'lucide-react'
import '../../../../演示demo/furniture-art.js'
import {angle,at,extent,lib,rotate,type Point,type Item,type Plan,type Wall,type Opening,type Mode} from './geometry'
import {display,type Device,type View} from '../model'

type Art={catalog:Record<string,{body:string;defaults?:object}>;paint:(ctx:CanvasRenderingContext2D,o:object,key:string,w:number,h:number,values:object)=>void;lampColor:(k:number)=>string}
const art=(globalThis as typeof globalThis&{HabitatFurnitureArt:Art}).HabitatFurnitureArt
const symbols={climate:Thermometer,camera:Camera,people:Users,lux:Sun,plug:Unplug,contact:Scan,smartLock:Lock,smartDoor:DoorClosed,exhaustFan:Fan}
export const layers=['默认','设备','照明','环境','安全']
const focus=[[],[],Object.keys(lib).filter(k=>lib[k].deviceProfile==='lamp'),['climate','airConditioner','purifier','exhaustFan','lux'],['smartLock','smartDoor','contact','people','camera']]
export const palette=['#f7f1e7','#bfc3c3','#555553','#a7b69a','#d8af84','#aa7760']
export function summary(v:View,d:Device){
  if(d.issue)return d.issue
  const a=d.values
  if(d.kind==='camera')return d.image?'演示画面':'暂无画面'
  if(d.kind==='climate')return display(v.caps.air,a.air)+' · '+display(v.caps.humidity,a.humidity)
  if(d.kind==='smartDoor')return (a.open?'门已开':'门已关')+' · '+(a.locked?'已锁':'未锁')
  if(d.kind==='smartLock')return a.locked?'已锁':'未锁'
  if(d.kind==='contact')return a.contact==null?'暂无数据':a.contact?'已打开':'已关闭'
  if('power' in a)return !a.power?'已关闭':'开启'+(a.target?' · '+a.target+'℃':a.brightness!=null?' · '+a.brightness+'%':'')
  const k=d.keys[0]
  return k?(typeof a[k]==='boolean'?v.caps[k].name+' · ':'')+display(v.caps[k],a[k]):'在线'
}

// Reuse the product's plan artwork. Cache by appearance, independent of live clock ticks.
const cache=new Map<string,string>()
function raster(kind:string,w:number,h:number,color?:string,d?:Device){
  const base=art.catalog[kind]
  if(!base)return ''
  const a=d?.values||{}
  const key=JSON.stringify([kind,w,h,color,a])
  const existing=cache.get(key)
  if(existing)return existing
  const canvas=document.createElement('canvas')
  const density=420/Math.max(w,h)
  canvas.width=Math.max(4,w*density);canvas.height=Math.max(4,h*density)
  const ctx=canvas.getContext('2d')!
  ctx.translate(canvas.width/2,canvas.height/2)
  const scale=Math.max(w,h)/62
  ctx.scale(scale*density,scale*density)
  art.paint(ctx,{...base,body:color||base.body},kind,w/scale,h/scale,
    {...base.defaults,...a,power:a.power??false,fanSpeed:a.fan??2,total:a.feeds??0})
  if(color){
    ctx.resetTransform()
    ctx.globalCompositeOperation='source-atop';ctx.fillStyle=color;ctx.globalAlpha=.33
    ctx.fillRect(0,0,canvas.width,canvas.height)
  }
  const url=canvas.toDataURL()
  if(cache.size>=160)cache.delete(cache.keys().next().value!)
  cache.set(key,url)
  return url
}
export function ImageArt({kind,w,h,color,d}:{kind:string;w:number;h:number;color?:string;d?:Device}){
  const key=lib[kind].art
  const a=d?.values||{}
  const Icon=kind==='smartLock'&&a.locked===false?LockOpen:kind==='smartDoor'&&a.open?DoorOpen:symbols[key as keyof typeof symbols]
  if(Icon){
    const size=Math.min(w,h)
    return <g><circle r={size*.48} fill={color||'#fffaf1'} stroke="#877463" strokeWidth={size*.045}/>
      <g className={kind==='exhaustFan'&&a.power?'fanSpin':''}><Icon x={-size*.31} y={-size*.31} width={size*.62} height={size*.62} color="#675445" strokeWidth={2}/></g></g>
  }
  const href=raster(key,w,h,color,d)
  if(href)return <image x={-w/2} y={-h/2} width={w} height={h} href={href} preserveAspectRatio="none"/>
  return <g transform={'scale('+w/100+' '+h/100+')'} stroke="#816f5f" strokeWidth={2} fill={color||'#dac6ac'}>
    {key==='round'||key==='pet'||key==='vase'?<><circle r="48"/><circle r={key==='vase'?17:36} fill={key==='vase'?'#7d9370':'#f4e6d1'}/></>:
    <><rect x="-48" y="-48" width="96" height="96" rx="6"/>
      {key==='stove'?[ -23,23 ].map(x=><circle key={x} cx={x} r={17} fill="#635f59"/>):
       <rect x="-39" y="-39" width="78" height="78" rx="4" fill={['mirror','shower'].includes(key)?'#c6dfe1':'#efdebf'}/>}
      {key==='shower'&&<path d="M-39 -39L39 39M39 -39L-39 39"/>}</>}
  </g>
}
export function Thumb({kind}:{kind:string}){
  const {w,h}=lib[kind],s=Math.max(w,h)*1.09
  return <svg aria-hidden viewBox={[-s/2,-s/2,s,s].join(' ')}><ImageArt kind={kind} w={w} h={h}/></svg>
}

// Flood from the exterior. Openings intentionally remain solid for this visual mask.
function floorImage(walls:Wall[]){
  if(walls.length<3)return null
  const {x,y,w,h}=extent({walls,items:[]} as unknown as Plan)
  if(!w||!h)return null
  const s=1300/Math.max(w,h)
  const canvas=document.createElement('canvas')
  const W=canvas.width=Math.ceil(w*s)+12,H=canvas.height=Math.ceil(h*s)+12
  const c=canvas.getContext('2d',{willReadFrequently:true})!
  c.lineWidth=2;c.lineCap='round'
  c.beginPath()
  for(const {a,b} of walls){c.moveTo((a[0]-x)*s+6,(a[1]-y)*s+6);c.lineTo((b[0]-x)*s+6,(b[1]-y)*s+6)}
  c.stroke()
  const pixels=c.getImageData(0,0,W,H),data=pixels.data
  const work=new Int32Array(W*H)
  let start=0,end=0
  function visit(n:number){
    if(data[n*4+3]<96){data[n*4+3]=255;work[end++]=n}
  }
  visit(0)
  while(start<end){
    const n=work[start++]
    if(n%W)visit(n-1)
    if(n%W<W-1)visit(n+1)
    if(n>=W)visit(n-W)
    if(n<W*(H-1))visit(n+W)
  }
  for(let n=0;n<W*H;n++){
    const i=n*4,row=Math.floor(n/W/s/170),line=Math.floor(n/W/s)%170<13||Math.floor((n%W)/s+row*540)%1850<12
    const tone=line?10:row%3*2
    data[i]=245-tone;data[i+1]=233-tone;data[i+2]=213-tone;data[i+3]=data[i+3]>=96?0:255
  }
  c.putImageData(pixels,0,0)
  return {href:canvas.toDataURL(),x:x-6/s,y:y-6/s,width:W/s,height:H/s}
}
export function Ground({p}:{p:Plan}){
  const image=useMemo(()=>floorImage(p.walls),[JSON.stringify(p.walls)])
  return image?<image {...image} preserveAspectRatio="none" pointerEvents="none"/>:null
}

function Gate({w,o,chosen,open}:{w:Wall;o:Opening;chosen:boolean;open?:boolean}){
  const [x,y]=at(w,o.t),l=o.width,r=l/2
  const ink=chosen?'#d37425':'#796856'
  const leaf=(len:number)=><g>
    <path d={'M'+len+' 0 A'+len+' '+len+' 0 0 1 0 '+len} strokeDasharray="45 26" strokeWidth="16" fill="none" opacity=".7"/>
    <g style={{transform:'rotate('+(open===false?0:90)+'deg)',transition:'transform .6s cubic-bezier(.2,.8,.2,1)'}}>
      <rect y="-22" width={len} height="44" rx="10" fill="#d3ad83" strokeWidth={14}/>
    </g>
  </g>
  return <g data-part={o.id} transform={'translate('+x+' '+y+') rotate('+angle(w)+') scale('+(o.flip?-1:1)+' '+o.side+')'} stroke={ink}>
    <rect x={-r} width={l} y="-35" height="70" stroke="none" fill="#faf7f1"/>
    {o.kind==='window'?<><rect x={-r} y="-34" width={l} height="68" fill="#cde2e3" strokeWidth={14}/><path d={'M0 -35V35 M'+(-r)+' 0H'+r} strokeWidth={9}/></>:
      o.kind==='passage'?<rect x={-r+50} y="-25" width={l-100} height="50" opacity=".12" fill={ink}/>:o.kind==='slide'?
      <path d={'M'+(-r)+' -24h'+l+'m'+(-l*.45)+' 50h'+(-l*.55)+' M-70 110h200l-65 -52m65 52l-65 52'} fill="none" strokeWidth="18"/>:
      <><g transform={'translate('+(-r)+' 0)'}>{leaf(o.kind==='double'?r:l)}</g>
      {o.kind==='double'&&<g transform={'translate('+r+' 0) scale(-1 1)'}>{leaf(r)}</g>}</>}
    {[-r,r-50].map(k=><rect key={k} x={k} y="-44" width="50" height="88" fill={ink}/>)}
    <rect x={-r} y="-110" width={l} height="220" fill="transparent" stroke="none"/>
  </g>
}
export function Structure({p,v,selected,scale}:{p:Plan;v:View;selected:string;scale:number}){
  return <g strokeLinecap="round">
    {p.walls.map(w=><g data-part={w.id} key={w.id}>
      <line x1={w.a[0]} y1={w.a[1]} x2={w.b[0]} y2={w.b[1]} stroke={selected===w.id?'#db8128':'#5b554e'} strokeWidth={Math.max(50,3/scale)}/>
      <line x1={w.a[0]} y1={w.a[1]} x2={w.b[0]} y2={w.b[1]} stroke="transparent" strokeWidth={14/scale}/>
    </g>)}
    {p.openings.map(o=>{
      const motor=p.items.find(i=>i.kind==='smartDoor'&&i.parent===o.id)
      const open=v.devices.find(d=>d.id===motor?.device)?.values.open
      return <Gate key={o.id} w={p.walls.find(w=>w.id===o.wall)!} o={o} chosen={selected===o.id} open={open as boolean|undefined}/>
    })}
  </g>
}

export const paintOrder=(i:Item)=>i.parent?3:lib[i.kind].layer==='rug'?0:lib[i.kind].layer==='ceiling'?4:1
export function position(p:Plan,i:Item):Point{
  const o=p.openings.find(o=>o.id===i.parent)
  const [dx,dy]=rotate(o?[i.kind==='smartLock'?o.width*.34:i.kind==='contact'?-o.width*.34:0,i.kind==='curtain'?140*o.side:0]:[0,0],i.r)
  return [i.x+dx,i.y+dy]
}
export function ObjectView({p,i,d,v,mode,layer,selected,scale,onOpen,invalid}:{
  p:Plan;i:Item;d?:Device;v:View;mode:Mode;layer:number;selected:boolean;scale:number;onOpen:()=>void;invalid?:boolean
}){
  const spec=lib[i.kind],focusDevice=!!d&&(layer===1||focus[layer].includes(i.kind))
  const dim=layer>0&&!focusDevice
  const [x,y]=position(p,i)
  const symbol=spec.art in symbols
  const w=symbol?Math.max(22/scale,Math.min(380,i.w)):i.w- Math.min(i.w*.12,56)
  const h=symbol?w:i.h-Math.min(i.h*.12,56)
  const a=d?.values||{},lit=d?.power&&!d.issue&&d.brightness!=null
  const color=lit?'rgb('+art.lampColor(Number(a.kelvin))+')':'#f4cb80'
  const glowId='light-'+i.id
  const active=a.power||a.cleaning||a.open||a.contact
  const label=focusDevice&&(layer===3||layer===4||layer===2&&!!a.power)
  const text=d?summary(v,d):''
  const sx=Math.max(i.w,24/scale),sy=Math.max(i.h,24/scale)
  const show=!!d&&mode==='浏览'
  const name=d?.name||spec.name
  return <g transform={'translate('+x+' '+y+')'} data-item={i.id} data-parent={i.parent} aria-label={show?name+' · '+text:undefined}
    role={show?'button':undefined} tabIndex={show?0:undefined} className={'planObject '+(show?'interactive':'')}
    onKeyDown={e=>{if(show&&['Enter',' '].includes(e.key)){e.preventDefault();onOpen()}}}
    opacity={dim?.28:1} pointerEvents={((mode==='硬装'||mode==='浏览')&&!d)?'none':'auto'}>
    <g transform={'rotate('+i.r+')'}>
      {lit&&<>
        <defs><radialGradient id={glowId}><stop stopColor={color}/><stop offset=".48" stopColor={color} stopOpacity=".56"/><stop offset="1" stopColor={color} stopOpacity="0"/></radialGradient></defs>
        <circle pointerEvents="none" r={550+Number(a.brightness)*10} fill={'url(#'+glowId+')'} opacity={.25+Number(a.brightness)*.007} style={{transition:'r .5s,opacity .55s'}}/>
      </>}
      <g className={i.kind==='robotVacuum'&&a.cleaning?'cleaning':''}>
        <ImageArt kind={i.kind} color={i.color} w={w} h={h} d={d}/>
      </g>
      {a.power===true&&['airConditioner','purifier'].includes(i.kind)&&<g className="breeze" stroke={a.acMode==='制热'?'#d87f41':'#4e9cba'} strokeWidth={24} fill="none" pointerEvents="none">
        {[-135,0,135].map(n=><path key={n} d={'M'+n+' '+(h/2)+'q80 120 0 240t0 240'}/>)}</g>}
      {a.power===true&&a.playing===true&&<circle className="soundwave" r={250} fill="none" stroke="#c17a38" strokeWidth={18}/>}
      <rect x={-sx/2} y={-sy/2} width={sx} height={sy} fill="transparent"/>
      {(selected||invalid)&&<rect x={-i.w/2} y={-i.h/2} width={i.w} height={i.h} strokeWidth={2/scale}
        fill={invalid?'#ef444434':'#ffb34217'} stroke={invalid?'#d3402e':'#ce7629'}/>}
      {selected&&spec.resize&&[-1,0,1].flatMap(u=>[-1,0,1].map(t=>(u||t)?<circle data-handle={[u,t].join(',')} key={u+','+t}
        cx={i.w*u/2} cy={i.h*t/2} r={5/scale} fill="#fff" stroke="#be6a2e" strokeWidth={1.5/scale} style={{cursor:'nwse-resize'}}/>:null))}
    </g>
    {d&&<g transform={'scale('+1/scale+')'} pointerEvents="none">
      {(focusDevice||d.issue||active)&&<circle cx={9} cy={-9} r={4.6} fill={d.issue?'#c65735':active?'#339268':'#99918b'} stroke="white" strokeWidth="1.5"/>}
      {label&&<g transform="translate(0 -30)"><rect x={-55} y={-11} width={110} height={22} rx={11} fill="#fff" opacity=".96"/>
        <text fill="#4f4031" fontSize="11" y={4} textAnchor="middle">{text}</text></g>}
    </g>}
  </g>
}
