import library from '../../../../definitions/space.json'

export type Point=[number,number]
export type Wall={id:string;a:Point;b:Point}
export const gates={single:'单开门',double:'双开门',slide:'推拉门',passage:'门洞',window:'窗户'}
export type Opening={id:string;wall:string;t:number;width:number;side:number;flip:boolean;kind:keyof typeof gates}
export type Spec={deviceProfile?:string;name:string;art:string;layer:string;group:string;w:number;h:number;z:number;stack?:boolean;surface?:boolean;resize?:boolean}
export const lib:Record<string,Spec>=library
export type Item={name?:string;note?:string;room?:string|null;status?:"在用"|"闲置"|"待维修";id:string;kind:string;x:number;y:number;r:number;w:number;h:number;z:number;color?:string;device?:string;parent?:string;masked?:boolean}
export type Plan={version:1;floor:string;grid:number;walls:Wall[];openings:Opening[];items:Item[]}
export type Mode='浏览'|'硬装'|'布置'
export const blank=():Plan=>({version:1,floor:'ground',grid:100,walls:[],openings:[],items:[]})
export const uid=()=>crypto.randomUUID()
export const dist=(a:Point,b:Point)=>Math.hypot(a[0]-b[0],a[1]-b[1])
export const center=(i:Item):Point=>[i.x,i.y]
export const clamp=(x:number,a:number,b:number)=>Math.max(a,Math.min(b,x))
export const snap=(p:Point,g:number)=>p.map(x=>Math.round(x/g)*g) as Point
export const angle=(w:Wall)=>Math.round(Math.atan2(w.b[1]-w.a[1],w.b[0]-w.a[0])*180/Math.PI+360)%360
export const rotate=([x,y]:Point,r:number):Point=>{
  const a=r*Math.PI/180
  return [x*Math.cos(a)-y*Math.sin(a),x*Math.sin(a)+y*Math.cos(a)]
}
export const at=(w:Wall,t:number):Point=>{
  const [x,y]=rotate([t,0],angle(w))
  return [Math.round(w.a[0]+x),Math.round(w.a[1]+y)]
}
export function magnet(a:Point,b:Point):Point {
  const dx=b[0]-a[0],dy=b[1]-a[1]
  if(Math.abs(dx)*2.414<Math.abs(dy))return [a[0],b[1]]
  if(Math.abs(dy)*2.414<Math.abs(dx))return [b[0],a[1]]
  const len=Math.max(Math.abs(dx),Math.abs(dy))
  return [a[0]+Math.sign(dx)*len,a[1]+Math.sign(dy)*len]
}
export function nearest(walls:Wall[],p:Point){
  return walls.map(w=>{
    const d=dist(w.a,w.b)
    const t=clamp(Math.round(rotate([p[0]-w.a[0],p[1]-w.a[1]],-angle(w))[0]),0,Math.floor(d))
    return {w,t,d,gap:dist(p,at(w,t))}
  }).sort((a,b)=>a.gap-b.gap)[0]
}
export function extent(p:Plan){
  const pts=p.walls.flatMap(w=>[w.a,w.b]).concat(p.items.flatMap(corners))
  if(!pts.length)pts.push([0,0],[11000,7500])
  const xs=pts.map(a=>a[0]),ys=pts.map(a=>a[1])
  const x=Math.min(...xs),y=Math.min(...ys)
  return {x,y,w:Math.max(...xs)-x,h:Math.max(...ys)-y}
}
const local=(i:Item,p:Point)=>rotate([p[0]-i.x,p[1]-i.y],-i.r)
export function contains(i:Item,p:Point){
  const [x,y]=local(i,p)
  return Math.abs(x)<=i.w/2+1&&Math.abs(y)<=i.h/2+1
}
export function corners(i:Item):Point[]{
  return [[-1,-1],[1,-1],[1,1],[-1,1]].map(([a,b])=>{
    const [x,y]=rotate([a*i.w/2,b*i.h/2],i.r)
    return [i.x+x,i.y+y]
  })
}
function overlaps(a:Point[],b:Point[]){
  for(const poly of [a,b])for(let j=1;j<Math.min(3,poly.length);j++){
    const [x,y]=poly[j-1],[u,v]=poly[j]
    const project=([px,py]:Point)=>(px*(v-y)+py*(x-u))/dist(poly[j-1],poly[j])
    const m=a.map(project),n=b.map(project)
    if(Math.max(...m)<=Math.min(...n)+1||Math.max(...n)<=Math.min(...m)+1)return false
  }
  return true
}
export function newItem(kind:string,device?:string):Item{
  const {w,h,z}=lib[kind]
  return {id:uid(),kind,x:0,y:0,r:0,w,h,z,device}
}
export function anchor(p:Plan,i:Item,point:Point):Item{
  const spec=lib[i.kind],layer=spec.layer
  const result={...i,parent:undefined as string|undefined,x:point[0],y:point[1]}
  if(layer==='wall'){
    const n=nearest(p.walls,point)
    if(n&&n.gap<500){
      const [x,y]=at(n.w,n.t)
      return {...result,x,y,r:angle(n.w),parent:n.w.id}
    }
  }else if(['door','window','opening'].includes(layer)){
    const found=p.openings.filter(o=>o.kind!=='passage'&&(layer==='opening'||(o.kind==='window')===(layer==='window')))
      .map(o=>{const w=p.walls.find(w=>w.id===o.wall)!;const pos=at(w,o.t)
        return {o,w,pos,gap:dist(point,pos)}}).sort((a,b)=>a.gap-b.gap)[0]
    if(found&&found.gap<=found.o.width/2+350){
      const {pos:[x,y],w,o}=found
      return {...result,x,y,r:angle(w),parent:o.id,w:i.kind==='curtain'?o.width:i.w}
    }
  }else if(spec.stack){
    result.parent=p.items.find(t=>lib[t.kind].surface&&contains(t,point))?.id
  }
  return result
}
export function place(plan:Plan,i:Item){
  const old=plan.items.find(a=>a.id===i.id)
  if(!old)return {...plan,items:[...plan.items,i]}
  const items=plan.items.map(a=>{
    if(a.id===i.id)return i
    if(a.parent!==i.id)return a
    const [x,y]=rotate([a.x-old.x,a.y-old.y],i.r-old.r)
    return {...a,x:Math.round(i.x+x),y:Math.round(i.y+y),r:(a.r+i.r-old.r+360)%360}
  })
  return {...plan,items}
}
export function problem(p:Plan){
  for(const o of p.openings){
    const w=p.walls.find(w=>w.id===o.wall)
    if(!w||o.width<200||o.t<o.width/2-1||o.t+o.width/2>dist(w.a,w.b)+1)return '请在足够长的墙上安放门窗'
    if(p.openings.some(h=>o.wall===h.wall&&h.id!==o.id&&Math.abs(h.t-o.t)<(o.width+h.width)/2))return '门窗不能重叠'
  }
  const occupied=new Map<string,Point[][]>()
  const attachments=new Set<string>()
  for(const i of p.items){
    const s=lib[i.kind],poly=corners(i)
    let layer=s.layer
    if(['window','opening','door'].includes(layer)){
      const o=p.openings.find(o=>o.id===i.parent)
      if(!o||o.kind==='passage'||layer!=='opening'&&(o.kind==='window')!==(layer==='window'))return '请拖到'+({door:'门',window:'窗户',opening:'门窗'}[layer])+'上'
      const key=i.parent+'-'+i.kind
      if(attachments.has(key))return '此处已有同类设备'
      attachments.add(key)
      continue
    }
    if(layer==='wall'){
      const w=p.walls.find(w=>w.id===i.parent)
      if(!w)return '请将物品拖到墙面上'
      const t=dist(w.a,center(i))
      if(t<i.w/2-1||t+i.w/2>dist(w.a,w.b)+1||p.openings.some(o=>o.wall===w.id&&Math.abs(o.t-t)<(i.w+o.width)/2-1))return '墙面空间不足'
      layer='wall-'+w.id
    }else{
      if(i.parent){
        const parent=p.items.find(a=>a.id===i.parent)
        if(!parent||!poly.every(c=>contains(parent,c)))return '物品超出台面，请移向台面中央'
        layer='top-'+i.parent
      }
      if(p.walls.some(w=>overlaps(poly,[w.a,w.b])))return s.name+'不能穿过墙体'
    }
    const boxes=occupied.get(layer)||[]
    if(boxes.some(b=>overlaps(poly,b)))return s.name+'与其他物品重叠'
    boxes.push(poly)
    occupied.set(layer,boxes)
  }
  return ''
}

// Remap all attachments by physical position when an interval is split or merged.
function replaceWalls(p:Plan,old:Wall[],parts:Wall[]):Plan{
  const walls=p.walls.filter(w=>!old.includes(w)).concat(parts)
  const openings=p.openings.flatMap(o=>{
    const original=old.find(w=>w.id===o.wall)
    if(!original)return [o]
    const point=at(original,o.t),n=nearest(parts,point)
    if(!n||n.gap>2||n.t<o.width/2-1||n.t+o.width/2>n.d+1)return []
    const reverse=angle(original)!==angle(n.w)
    return [{...o,wall:n.w.id,t:n.t,side:reverse?-o.side:o.side,flip:reverse?!o.flip:o.flip}]
  })
  const next={...p,walls,openings}
  next.items=p.items.flatMap(i=>{
    if(!i.parent)return [i]
    if(old.some(w=>w.id===i.parent)){
      const n=nearest(parts,center(i))
      if(!n||n.gap>2||n.t<i.w/2-1||n.t+i.w/2>n.d+1)return []
      return [{...i,parent:n.w.id,r:angle(n.w)}]
    }
    if(p.openings.some(o=>o.id===i.parent)){
      const o=openings.find(o=>o.id===i.parent)
      if(!o)return []
      const w=walls.find(w=>w.id===o.wall)!
      const [x,y]=at(w,o.t)
      return [{...i,x,y,r:angle(w)}]
    }
    return [i]
  })
  return next
}
export function addWall(p:Plan,a:Point,b:Point){
  if(!dist(a,b))return p
  const axis=a[0]===b[0]?1:0
  const on=([x,y]:Point)=>(x-a[0])*(b[1]-a[1])===(y-a[1])*(b[0]-a[0])
  let ends=[a,b].sort((x,y)=>x[axis]-y[axis])
  const old:Wall[]=[]
  for(const w of p.walls)if(on(w.a)&&on(w.b)&&Math.min(w.a[axis],w.b[axis])<ends[1][axis]&&Math.max(w.a[axis],w.b[axis])>ends[0][axis]){
    old.push(w)
    const sorted=[...ends,w.a,w.b].sort((x,y)=>x[axis]-y[axis])
    ends=[sorted[0],sorted[3]]
  }
  return replaceWalls(p,old,[{id:uid(),a:ends[0],b:ends[1]}])
}
export function rectangle(p:Plan,a:Point,b:Point){
  if(a[0]===b[0]||a[1]===b[1])return p
  const c:Point=[a[0],b[1]],d:Point=[b[0],a[1]]
  return addWall(addWall(addWall(addWall(p,a,c),c,b),b,d),d,a)
}
export function erase(p:Plan,a:Point,b:Point){
  let result=p
  for(const w of p.walls){
    let lo=0,hi=1
    for(let k=0;k<2;k++){
      const d=w.b[k]-w.a[k]
      if(!d){
        if((a[k]-w.a[k])*(b[k]-w.a[k])>0)hi=-1
      }else{
        const m=(a[k]-w.a[k])/d,n=(b[k]-w.a[k])/d
        lo=Math.max(lo,Math.min(m,n));hi=Math.min(hi,Math.max(m,n))
      }
    }
    if(hi<=lo)continue
    const cut=(t:number)=>w.a.map((x,j)=>Math.round(x+t*(w.b[j]-x))) as Point
    const parts:Wall[]=[]
    if(lo>0)parts.push({id:uid(),a:w.a,b:cut(lo)})
    if(hi<1)parts.push({id:uid(),a:cut(hi),b:w.b})
    result=replaceWalls(result,[w],parts)
  }
  return result
}
export function remove(p:Plan,id:string){
  const w=p.walls.find(w=>w.id===id)
  if(w)return replaceWalls(p,[w],[])
  return {...p,openings:p.openings.filter(o=>o.id!==id),items:p.items.filter(i=>i.id!==id&&i.parent!==id)}
}
export function install(p:Plan,o:Opening){
  const wall=p.walls.find(w=>w.id===o.wall)!
  const [x,y]=at(wall,o.t)
  return {...p,openings:p.openings.filter(a=>a.id!==o.id).concat(o),items:p.items.map(i=>
    i.parent===o.id?{...i,x,y,r:angle(wall),w:i.kind==='curtain'?o.width:i.w}:i)}
}

// Sample the swept door leaf for a non-blocking clearance hint, not a construction measurement.
export function doorWarning(p:Plan){
  const boxes=p.items.filter(i=>!i.parent&&lib[i.kind].layer==='floor').map(i=>({i,poly:corners(i)}))
  for(const o of p.openings){
    if(o.kind!=='single'&&o.kind!=='double')continue
    const w=p.walls.find(w=>w.id===o.wall)!
    const [x,y]=at(w,o.t)
    const len=o.kind==='double'?o.width/2:o.width
    for(const dir of o.kind==='double'?[1,-1]:[o.flip?-1:1]){
      const start=rotate([-dir*o.width/2,0],angle(w))
      const hinge:Point=[x+start[0],y+start[1]]
      for(let deg=5;deg<=90;deg+=5){
        const [u,v]=rotate([len,0],deg)
        const [dx,dy]=rotate([u*dir,v*o.side],angle(w))
        const path:Point[]=[hinge,[hinge[0]+dx,hinge[1]+dy]]
        const blocked=boxes.find(b=>overlaps(b.poly,path))
        if(blocked)return lib[blocked.i.kind].name+'可能挡住开门，请留意门扇范围'
      }
    }
  }
  return ''
}
