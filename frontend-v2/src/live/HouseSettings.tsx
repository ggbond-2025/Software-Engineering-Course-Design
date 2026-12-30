import { useState, type ReactNode } from 'react'
import { House, DoorOpen, Router, Users, ShieldCheck, Database, Houses } from 'lucide-react'
import { Gateway } from './Devices'
import { Members } from './Members'
import { Permissions } from './Permissions'
import { RoomIcon } from './Rooms'
import type { Props } from './model'

const sections = [
  ['家庭资料', House],
  ['房间管理', DoorOpen],
  ['家庭网关', Router],
  ['家庭成员', Users],
  ['设备权限', ShieldCheck],
  ['家庭数据', Database],
  ['我的家庭', Houses],
] as const

type SettingsProps = Props & {
  show: (panel: string) => void
  editRoom: (id: string) => void
  accounts: ReactNode
  packages: ReactNode
}

export function HouseSettings({v,post,show,editRoom,accounts,packages}:SettingsProps) {
  const [section,select] = useState<typeof sections[number][0]>('家庭资料')
  const manage = v.role !== 'member'
  const h = v.home!
  return <div className="houseSettings mt-6">
    <nav aria-label="房屋设置分类">
      {sections.map(([name,Icon])=>{
        if (!manage && (name==='家庭网关'||name==='设备权限')) return null
        return <button key={name} aria-current={section===name?'page':undefined}
          onClick={()=>select(name)}>
          <Icon size={18}/>{name}
        </button>
      })}
    </nav>
    <div className="settingsDetail" role="region" aria-label={section}>
      {section==='家庭资料'&&<section className="paper stack">
        <div className="row">
          <div className="houseIdentity"><span className="brand"><House/></span><h2>{h.name}</h2></div>
          {manage&&<button className="soft" onClick={()=>show('家庭资料')}>编辑资料</button>}
        </div>
        <dl>
          <div><dt>城市</dt><dd>{h.city||'未设置城市'}</dd></div>
          <div><dt>时区</dt><dd>{h.zone}</dd></div>
          <div><dt>封面</dt><dd>{h.cover}</dd></div>
          <div><dt>运行模式</dt><dd>{h.mode}</dd></div>
          <div><dt>二维户型</dt><dd>{h.layout?'开启':'关闭'}</dd></div>
        </dl>
      </section>}
      {section==='房间管理'&&<section className="paper stack">
        <div className="row"><h2>房间管理</h2>{manage&&<button className="soft" onClick={()=>show('添加房间')}>添加房间</button>}</div>
        {!v.rooms.length&&<small>暂无房间</small>}
        {v.rooms.map(r=><div className="row" key={r.id}>
          <RoomIcon kind={r.kind}/><span className="grow">{r.name}</span><small>{r.kind}</small>
          {manage&&<button className="soft" onClick={()=>editRoom(r.id)}>编辑</button>}
        </div>)}
      </section>}
      {manage&&section==='家庭网关'&&<Gateway v={v} post={post}/>}
      {section==='家庭成员'&&<Members v={v} post={post}/>}
      {manage&&section==='设备权限'&&<Permissions v={v} post={post}/>}
      {section==='家庭数据'&&<section className="paper stack"><h2>家庭数据</h2>{packages}</section>}
      {section==='我的家庭'&&<section className="paper stack"><h2>我的家庭</h2>{accounts}</section>}
    </div>
  </div>
}
