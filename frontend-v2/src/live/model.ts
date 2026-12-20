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
  members:{uid:string;username:string;role:Role}[]; invite?:{code:string}
}
export type Post = (path:string, data?:object)=>Promise<boolean>
export type Props = {v:View; post:Post}
export type Room={id:string;kind:string;name:string}
