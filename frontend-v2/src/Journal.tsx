import { useState } from 'react'
import { History, LayoutGrid, SlidersHorizontal } from 'lucide-react'
import { entryTitle, label, type Entry } from './activity'
import { rooms } from './home'

export function Journal({ entries, open }: { entries: Entry[]; open: (id: string) => void }) {
  const [kind, setKind] = useState('')
  const [room, setRoom] = useState('')
  const filtered = entries.filter(e => (!kind || (e.scene ? 'scene' : 'device') === kind)
    && (!room || e.changes.some(c => c.device.room === room)))
  return <section className="group-block">
    <div className="flex flex-wrap gap-3 items-center mb-5">
      <select aria-label="操作类型" value={kind} onChange={e => setKind(e.target.value)}>
        <option value="">全部类型</option><option value="device">设备操作</option><option value="scene">场景执行</option>
      </select>
      <select aria-label="房间" value={room} onChange={e => setRoom(e.target.value)}>
        <option value="">全部房间</option>{rooms.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
      </select>
      <span className="subtitle">本次演示 · {filtered.length} 条记录</span>
    </div>
    {!filtered.length && <div className="empty"><History size={34}/>
      {entries.length ? '没有符合条件的记录' : '操作设备或运行场景后，记录会显示在这里。'}
    </div>}
    {filtered.map((entry,i) => {
      const Icon = entry.scene ? LayoutGrid : SlidersHorizontal
      const change = entry.changes[0]
      return <details key={entry.at + '-' + i} className="activity">
        <summary>
          <Icon size={20} color="var(--blue)"/>
          <span className="flex-1"><strong>{entryTitle(entry)}</strong>
            <span className="subtitle">{entry.scene ? '场景执行 · ' + entry.changes.length + ' 台设备' : change.before + ' → ' + change.after}</span>
          </span>
          <time>{new Date(entry.at).toLocaleTimeString('zh-CN',{ hour12: false })}</time>
        </summary>
        {entry.changes.map(c => <button key={c.device.id} className="action-row" onClick={() => open(c.device.id)}>
          <span>{label(c.device)}</span><span>{c.before} → {c.after}</span>
        </button>)}
      </details>
    })}
  </section>
}
