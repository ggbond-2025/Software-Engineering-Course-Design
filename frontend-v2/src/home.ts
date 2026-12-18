import { Armchair, Bath, BedDouble, BookOpen, CookingPot, Flower2 } from 'lucide-react'

export const rooms = [
  { id: 'living', name: '客厅', icon: Armchair },
  { id: 'bedroom', name: '主卧', icon: BedDouble },
  { id: 'study', name: '书房', icon: BookOpen },
  { id: 'kitchen', name: '厨房', icon: CookingPot },
  { id: 'bathroom', name: '卫生间', icon: Bath },
  { id: 'balcony', name: '阳台', icon: Flower2 },
] as const

export const scenes = [
  { id: 'morning', name: '早安' },
  { id: 'away', name: '离家' },
  { id: 'home', name: '回家' },
  { id: 'night', name: '晚安' },
] as const

export const controls = {
  light: ['亮度', 1, 100, '%'],
  lamp: ['亮度', 1, 100, '%'],
  ac: ['制冷', 16, 30, '°C'],
  curtain: ['开合度', 1, 100, '%'],
  tv: ['音量', 0, 100, '%'],
  speaker: ['音量', 0, 100, '%'],
  fan: ['风速', 1, 3, ' 档'],
  purifier: ['风速', 1, 3, ' 档'],
  heater: ['水温', 35, 60, '°C'],
  plug: null,
} as const

export type Room = typeof rooms[number]['id']
export type Scene = typeof scenes[number]['id']
export type Device = {
  id: string
  room: Room
  name: string
  kind: keyof typeof controls
  on: boolean
  value: number
  favorite: boolean
  offline: boolean
}
export type Changes = Partial<Pick<Device, 'on' | 'value' | 'favorite'>>
export type Update = (id: string, patch: Changes) => void

function device(room: Room, name: string, kind: Device['kind'], on = false, value = 0, favorite = false, offline = false): Device {
  return { id: room + '-' + kind, room, name, kind, on, value, favorite, offline }
}

export const demoDevices = [
  device('living','主灯','light',true,80,true),
  device('living','空调','ac',true,24,true),
  device('living','窗帘','curtain',true,60),
  device('living','电视','tv',false,30),
  device('living','落地灯','lamp',false,65),
  device('living','智能音箱','speaker',true,35,true),
  device('living','空气净化器','purifier',true,1),
  device('living','风扇','fan',false,2),
  device('bedroom','床头灯','lamp',true,40,true),
  device('bedroom','空调','ac',false,26),
  device('bedroom','窗帘','curtain',false,100),
  device('bedroom','加湿器插座','plug'),
  device('study','书桌灯','lamp',true,75),
  device('study','空调','ac',false,25),
  device('study','智能音箱','speaker',false,40),
  device('study','窗帘','curtain',true,100),
  device('kitchen','吸顶灯','light',false,90),
  device('kitchen','排气扇','fan',false,2),
  device('bathroom','镜前灯','light',false,70),
  device('bathroom','热水器','heater',true,42),
  device('balcony','吸顶灯','light',false,80),
  device('balcony','智能插座','plug',false,0,false,true),
]

export function status(d: Device) {
  if (d.offline) return '离线'
  if (!d.on) return '已关闭'
  const config = controls[d.kind]
  if (!config) return '已开启'
  return (d.kind === 'curtain' ? '已打开' : config[0]) + ' ' + d.value + config[3]
}

export function sceneChanges(scene: Scene, d: Device): Changes {
  if (d.offline) return {}
  switch (scene) {
    case 'morning':
      if (d.kind === 'curtain') return { on: true, value: 100 }
      if (d.kind === 'lamp' || d.kind === 'light') return { on: false }
      return {}
    case 'away': return { on: false }
    case 'home':
      if (d.room === 'living' && ['light','ac','purifier'].includes(d.kind)) return { on: true }
      return {}
    case 'night':
      if (d.room === 'bedroom' && d.kind === 'lamp') return { on: true, value: 10 }
      return { on: false }
  }
}
