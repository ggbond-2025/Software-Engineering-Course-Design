import { rooms, scenes, sceneChanges, status, type Changes, type Device, type Scene } from './home'

type Action = { scene: Scene } | { id: string; patch: Changes }
type Change = { device: Device; before: string; after: string }
export type Entry = {
  at: number
  scene?: Scene
  changes: Change[]
  adjusting?: string
}
type State = { devices: Device[]; entries: Entry[] }

export function label(d: Device) {
  return rooms.find(r => r.id === d.room)?.name + ' · ' + d.name
}

export function targets(scene: Scene, devices: Device[]) {
  return devices.flatMap(device => {
    const patch = sceneChanges(scene, device)
    return patch.on === undefined ? [] : [{ device, patch }]
  })
}

export function record(state: State, action: Action & { at: number }): State {
  const { devices, entries } = state
  const scene = 'scene' in action ? action.scene : undefined
  const targetsById = new Map(scene ? targets(scene, devices).map(t => [t.device.id, t.patch]) : [])
  if ('id' in action) targetsById.set(action.id, action.patch)
  const changes: Change[] = []
  const next = devices.map(device => {
    const patch = targetsById.get(device.id)
    if (!patch) return device
    const result = { ...device, ...patch }
    if (patch.favorite === undefined) changes.push({ device, before: status(device), after: status(result) })
    return result
  })
  if (!changes.length) return { devices: next, entries }
  const adjusting = 'patch' in action && action.patch.value !== undefined ? action.id : undefined
  const last = entries[0]
  // Consecutive slider events represent a single adjustment.
  const merge = adjusting && last?.adjusting === adjusting && action.at - last.at < 750
  if (merge) changes[0].before = last.changes[0].before
  const entry = { at: action.at, scene, changes, adjusting }
  return { devices: next, entries: [entry, ...entries.slice(merge ? 1 : 0, merge ? 100 : 99)] }
}

export function entryTitle(entry: Entry) {
  return entry.scene ? '运行「' + scenes.find(s => s.id === entry.scene)?.name + '」' : label(entry.changes[0].device)
}
