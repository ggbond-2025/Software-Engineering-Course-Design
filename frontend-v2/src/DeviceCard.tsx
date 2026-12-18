import { Blinds, Fan, Flame, Heart, LampFloor, Lightbulb, Plug, Snowflake, Speaker, Tv, Wind } from 'lucide-react'
import { controls, rooms, status, type Device, type Update } from './home'
import { Modal } from './ui'

const icons = {
  light: Lightbulb, lamp: LampFloor, ac: Snowflake, tv: Tv, fan: Fan, curtain: Blinds,
  purifier: Wind, heater: Flame, plug: Plug, speaker: Speaker,
}

type Props = { device: Device; update: Update }

function Power({ device: d, update }: Props) {
  const Icon = icons[d.kind]
  return <button className={'power ' + d.kind} role="switch" aria-checked={d.on}
    aria-label={d.name + '开关'} disabled={d.offline}
    onClick={() => update(d.id, { on: !d.on })}>
    <Icon size={26}/>
  </button>
}

export function DeviceCard({ device: d, update, open }: Props & { open: () => void }) {
  return <div className={'device' + (d.on ? ' on' : '')}>
    <Power device={d} update={update}/>
    <button className="card-body" onClick={open} aria-label={d.name + '详情，' + status(d)}>
      <span className="min-w-0">
        <strong className="block truncate">{d.name}</strong>
        <span className="subtitle">{status(d)}</span>
      </span>
      {d.favorite && <Heart size={14} fill="currentColor" strokeWidth={0}/>}
    </button>
  </div>
}

export function DeviceDialog({ device: d, update, close }: Props & { close: () => void }) {
  const control = controls[d.kind]
  return <Modal title={rooms.find(r => r.id === d.room)?.name + ' · ' + d.name} close={close}>
    <div className="flex gap-4 items-center mb-5">
      <Power device={d} update={update}/>
      <div>
        <strong>{status(d)}</strong>
        <div className="subtitle">{d.offline ? '当前无法控制' : '点击图标' + (d.on ? '关闭' : '开启')}</div>
      </div>
    </div>
    {control && !d.offline && <label className="block mb-5">
      <span className="flex justify-between">{control[0]}<span>{d.value}{control[3]}</span></span>
      <input type="range" className="w-full h-9 accent-blue-500 cursor-pointer" min={control[1]} max={control[2]}
        value={d.value} onChange={e => update(d.id, { on: true, value: e.target.valueAsNumber })}/>
      {!d.on && <span className="subtitle">调整后将开启设备</span>}
    </label>}
    <button className="flex gap-2 items-center text-blue-600 py-2" aria-pressed={d.favorite}
      onClick={() => update(d.id, { favorite: !d.favorite })}>
      <Heart size={20} fill={d.favorite ? 'currentColor' : 'none'}/>{d.favorite ? '取消收藏' : '加入收藏'}
    </button>
  </Modal>
}
