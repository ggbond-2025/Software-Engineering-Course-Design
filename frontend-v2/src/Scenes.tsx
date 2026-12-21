import { Landscape } from './Landscape'
import { status, scenes, type Scene, type Device } from './home'

import { useState } from 'react'
import { Play } from 'lucide-react'
import { targets, label, type Entry } from './activity'

export function Scenes({ run, selected }: { run: (scene: Scene) => void; selected?: Scene }) {
  return <div className="tiles">
    {scenes.map(s => <button className={'scene ' + s.id} key={s.id} aria-pressed={selected && selected === s.id} onClick={() => run(s.id)}>
      <Landscape scene={s.id}/>
      <span>{s.name}</span>
    </button>)}
  </div>
}

export function SceneList({ devices, entries, run }: { devices: Device[]; entries: Entry[]; run: (id: Scene) => void }) {
  const [selected, select] = useState<Scene>('morning')
  const scene = scenes.find(s => s.id === selected)!
  const actions = targets(selected, devices)
  const last = entries.find(e => e.scene === selected)
  return <section className="group-block">
    <h2>我的场景</h2>
    <Scenes selected={selected} run={select}/>
    <div className="scene-info">
      <div className="flex justify-between gap-3 items-center mb-5">
        <div>
          <h2>{scene.name} · {actions.length} 台设备</h2>
          <span className="subtitle">{last ? '上次运行 ' + new Date(last.at).toLocaleTimeString('zh-CN') : '本次演示尚未运行'}</span>
        </div>
        <button className="run" onClick={() => run(selected)}><Play size={16} fill="currentColor"/>运行</button>
      </div>
      {actions.map(({ device, patch }) => <div className="action-row" key={device.id}>
        <span>{label(device)}</span><span>{status({ ...device, ...patch })}</span>
      </div>)}
    </div>
  </section>
}
