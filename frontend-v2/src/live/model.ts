export const roles = { owner:'所有者', admin:'管理员', member:'普通成员' }
export type Role = keyof typeof roles
export type Home = {
  id:string; name:string; creator:string; city:string; zone:string; cover:string
  layout:number; mode:string; created:number; demo:number
}
export type View = {
  username:string; uid:string; houseId:string|null; role:Role
  houses:{ houseId:string; name:string; city:string; count:number; role:Role }[]
  home?:Home
  rooms:Room[]; kinds:string[]
  pending?:{username:string;role:Role}[]
  grants:Record<string,Record<string,number>>
  logs:{id:number;name:string;device:string;actor:string;created:number;action:string;result:string}[]
  devices:Lamp[]; gateway:{id:string;online:boolean}|null; available:{id:string;name:string}[]
  definition:{name:string;capabilities:Record<string,{name:string;min:number;max:number;unit:string}>}
  members:{uid:string;username:string;role:Role}[]; invite?:{code:string}
}
export type Post = (path:string, data?:object)=>Promise<boolean>
export type Props = {v:View; post:Post}
export type Room={id:string;kind:string;name:string}
export type Lamp = {
  id:string; name:string; room:string; source:string; issue:string; level:number
  power:boolean; brightness:number|null; temperature:number|null; last:{id:number;result:string}|null
}
export const locationName=(v:View,id:string)=>v.rooms.find(r=>r.id===id)?.name||(id==='whole'?'全屋':'未分配')
export const places=(v:View)=>[...v.rooms,{name:'全屋',id:'whole',kind:''},{name:'未分配',id:'unassigned',kind:''}]
