import { Landscape } from './Landscape'
import { scenes, type Scene } from './home'

export function Scenes({ run }: { run: (scene: Scene) => void }) {
  return <div className="tiles">
    {scenes.map(s => <button className={'scene ' + s.id} key={s.id} onClick={() => run(s.id)}>
      <Landscape scene={s.id}/>
      <span>{s.name}</span>
    </button>)}
  </div>
}
