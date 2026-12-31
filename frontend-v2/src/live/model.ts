export const roles = { owner:'所有者', admin:'管理员', member:'普通成员' }
export type Role = keyof typeof roles
type Guard = {since:number|null; detail:string} & (
  | {phase:'守护异常'; level:'重要'; disputed?:boolean}
  | {phase:'等待恢复'; level:'提示'}
  | {phase:'未开启'|'离家确认中'|'守护中'|'守护结束'; level:'提示'; recoveredAt?:number; recovery?:string}
)
export type Home = {
  id:string; name:string; creator:string; city:string; zone:string; cover:string
  layout:number; mode:string; created:number; demo:number
}
export type View = {
  username:string; uid:string; houseId:string|null; role:Role
  demos:Partial<Record<string,string|null>>
  houses:{ houseId:string; name:string; city:string; count:number; role:Role }[]
  home?:Home; plan?:import("./plan/geometry").Plan|null; planRevision?:string
  rooms:Room[]; kinds:string[]
  pending?:{username:string;role:Role}[]
  grants:Record<string,Record<string,number>>
  logs:Entry[]; reports:Report[]; rules:Saved[]
  devices:Device[]; gateway:{id:string;online:boolean}|null; available:{id:string;name:string;kind:string}[]
  departure:DepartureGroup[]
  keeper:{
    guard:Guard
    presence:{uid:string;state:'在家'|'离家'|'未知';revision:number}[]
    confirm:boolean; watch:{started:number}|null; seen:number
    plans:{id:string;name:string;stamp:number;skip:boolean}[]
    preferences:Partial<Record<string,number>>
    learning:boolean
    presets:Partial<Record<string,Record<string,Value>>>
    advice:{key:string;device:string;title:string;why:string;values:Record<string,Value>|null;question?:string|null;ruleId?:string;sceneId?:string;draft?:Rule;goal?:string;hasScene?:boolean}[]
    deferred:{key:string;title:string}[]
    alerts:{id:string;status:string;level:'紧急'|'一般'}[]; reminders:string[]
    allowed:string[]; retained:string[]
  }
  caps:Record<string,Cap>; catalog:Record<string,{name:string;keys:string[];level:number}>
  images:string[]; clock:{stamp:number;speed:number;weather:string;outdoor:number;outdoorHumidity:number}
  environment:Record<string,Record<string,{value:number|null;values:number[];sources:string[]}>>
  members:{uid:string;username:string;role:Role}[]; invite?:{code:string}
}
export type Post = (path:string, data?:object, created?:(id:string)=>void)=>Promise<boolean>
export type Props = {v:View; post:Post}
export type Room={id:string;kind:string;name:string}
export type Device = {
  id:string; name:string; room:string; source:string; issue:string; level:number
  kind:string; keys:string[]; values:Record<string,Value>; sampled:number|null; moving?:Record<string,number>; image:string
  power:boolean; brightness:number|null; temperature:number|null; last:{id:number;result:string}|null
}
export type DepartureGroup = {
  key:'lights'|'locks'|'openings'|'offline'; title:string; summary:string
  items:{id:string;status:string;attention:boolean}[]
}
export const locationName=(v:View,id:string)=>v.rooms.find(r=>r.id===id)?.name||(id==='whole'?'全屋':'未分配')
export const places=(v:View)=>[...v.rooms,{name:'全屋',id:'whole',kind:''},{name:'未分配',id:'unassigned',kind:''}]
export type Value=number|boolean|string
export type Cap={name:string;default:Value;min:number;max:number;unit:string;options:string[]|null;mode:string}
export const display=(cap:Cap,value?:Value)=>value==null?'暂无数据':typeof value==='boolean'?(value?'是':'否'):value+cap.unit
export function local(v:View,stamp:number){
  return new Date(stamp*1000).toLocaleString('sv-SE',{timeZone:v.home?.zone})
}
export type Entry={id:number;name:string;device:string;actor:string;stamp:number;action:string;result:string;run?:number}
export type Report={id:number;rule:string;name:string;actor:string;stamp:number;summary:string;checks:string[];issues:string[];events:Entry[];result:string}
export type Condition={source:string;key:string;op:string;value:Value;upper?:number}
export type Action={adaptive?:boolean;delay?:number;device:string;values:Record<string,Value>}
export type Rule={
  usage?:string
  seasonal?:boolean; name:string; kind:'manual'|'when'|'time'|'event'|'comfort'|'guard'
  trigger?:Condition; conditions:Condition[]; any:boolean; hold:number; wait:number
  at:string; date:string; days:number[]; countdown:number
  actions:Action[]; mode:string|null; priority:number; takeover:'hour'|'clear'
  ac:string; sensor:string; low:number; high:number
}
export type Saved={id:string;name:string;enabled:boolean;rule:Rule|null;skip:boolean;status:string;due?:number;uses?:string[]}
