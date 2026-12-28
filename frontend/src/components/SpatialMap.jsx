import React, { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { observeVisible } from "../stores/useDevices";
import { outlineShape } from "./floorGeometry";
import { openingCenter, PlanIcon, planFootprint } from "./PlanIcon";

export function marker(layout, item) {
  const opening = layout.openings.find((o) => o.lockItemId === item.itemId);
  const wall = opening && layout.walls.find((w) => w.id === opening.wallId);
  if (wall) return openingCenter(opening, wall);
  return layout.positions.get(item.itemId) ?? null;
}

export function floorModel(layout, allItems, typeById) {
  const placements = new Map(layout?.placements.map((pos) => [pos.itemId, pos]));
  const sampleIds = new Set(Object.values(layout?.referenceSlots ?? {}));
  const icons = layout && allItems.filter((item) => item.placed).map((item) => {
    const stored = placements.get(item.itemId);
    const position = stored?.x === item.x && stored?.y === item.y ? { ...stored, ...item } : item;
    return planFootprint(item, typeById[item.typeId], position, layout, sampleIds);
  });
  return layout && { ...layout, icons, positions: new Map(icons.map(({ position }) => [position.itemId, position])) };
}

export function FloorLayer({ layout, roomName, unit, activeItem, devices, onRoom }) {
  return <>
      {layout.roomOutlines.map((room) => {
        const { points: polygon, box } = outlineShape(room, layout.walls);
        return <g key={room.roomId} onClick={onRoom && (() => onRoom(room.roomId))}>
          <polygon points={polygon.map((p) => `${p.x},${p.y}`).join(' ')} fill={room.roomId === activeItem?.roomId ? '#f6e1c9' : '#eee9df'} />
          {(box.right-box.left) > unit * 70 && <text textAnchor="middle" x={(box.left+box.right)/2} y={box.top+unit*18}
            fontSize={unit*13} fill="#755943">{roomName(room.roomId)}</text>}
        </g>;
      })}
      {layout.walls.map((w) => <line key={w.id} x1={w.x1} y1={w.y1} x2={w.x2} y2={w.y2}
        stroke="#897763" strokeWidth={unit*2.6} strokeLinecap="round" />)}
      {layout.openings.map((o) => {
        const w = layout.walls.find((wall) => wall.id === o.wallId);
        if (!w) return null;
        const { x, y } = openingCenter(o, w);
        const width = o.width ?? 4;
        return <line key={o.id} transform={`translate(${x} ${y}) rotate(${Math.atan2(w.y2-w.y1, w.x2-w.x1)*180/Math.PI})`}
          x1={-width/2} x2={width/2} strokeWidth={unit*3} stroke={o.type === 'door' ? '#fffcf6' : '#94b9c6'} />;
      })}
      {layout.icons.map(({ position: pos, artId, iconWidth, iconHeight }) => (
        <g key={pos.itemId} transform={`translate(${pos.x} ${pos.y}) rotate(${pos.angle})`} opacity={!activeItem || pos.itemId === activeItem.itemId ? 1 : .55}>
          <PlanIcon state={devices?.get(pos.deviceId)?.values ?? (pos.deviceId ? {power:false} : undefined)} typeId={artId} width={iconWidth} height={iconHeight} />
        </g>
      ))}
  </>;
}

const Floor = createContext(null);

// 参考户型可能复用屋内已有的电器，按布放时保留的物品编号定位。
export function useReferenceDevices() {
  const { plan, devices } = useContext(Floor);
  const byItem = new Map(Array.from(devices.values(), device => [device.itemId, device]));
  const result = {};
  for (const [slot, item] of Object.entries(plan?.referenceSlots ?? {})) {
    const device = byItem.get(item);
    if (device?.enabled && device.placed && device.mapping && device.roomId) result[slot] = device;
  }
  return result;
}

export function FloorProvider({ house, items, types, devices, children }) {
  const [layout, setLayout] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const latest = await api("houses/" + encodeURIComponent(house) + "/layout", { house });
        if (active) { setLayout(latest); setError(""); }
      } catch (e) { if (active) setError(e.message); }
    }, 10000);
    return () => { active = false; stop(); };
  }, [house]);
  const plan = useMemo(() => floorModel(layout, items, Object.fromEntries(types.map(t => [t.typeId, t]))), [layout, items, types]);
  return <Floor.Provider value={{plan, error, devices: new Map(devices.map(d => [d.deviceId, d])), items}}>{children}</Floor.Provider>;
}

// Keep the physical pin fixed. Only the labels move to avoid covering a neighbour.
function arrange(pins, width, height) {
  const used = [];
  for (const pin of pins) {
    const w = Math.min(128, width * .44), h = 49;
    for (const dy of [-h-12, 12, -h*2-16, h+16]) {
      const x = Math.max(2, Math.min(width-w-2, pin.x-w/2)), y = pin.y+dy;
      if (y < 2 || y+h > height-2 || used.some(b => Math.abs(x-b.x)<w+4 && Math.abs(y-b.y)<h+4)) continue;
      pin.label = { x,y,w,h };
      used.push(pin.label);
      break;
    }
  }
}

export function SpatialMap({ entries, title, onPick, focus, roomMode = false, compact = false }) {
  const context = useContext(Floor);
  const [selected, setSelected] = useState(null);
  const [near, setNear] = useState(false);
  const [room, setRoom] = useState("");
  const node = useRef(null);
  const [width, setWidth] = useState(520);
  const layout = context?.plan;
  useEffect(() => {
    if (!node.current) return;
    const observer = new ResizeObserver(([v]) => setWidth(Math.max(1, v.contentRect.width)));
    observer.observe(node.current);
    return () => observer.disconnect();
  }, [!!layout, !!entries.length, !!context?.error]);
  if (!context || !entries.length) return null;
  if (context.error || !layout) return <p>{context.error || '正在加载户型…'}</p>;
  const roomName = id => layout.rooms.find(r => r.roomId === id)?.name ?? '未分房';
  const rows = entries.map((entry, index) => {
    const item = context.items.find(i => i.deviceId === entry.deviceId && entry.deviceId);
    const roomId = entry.roomId ?? item?.roomId;
    const shape = roomMode && layout.roomOutlines.find(o => o.roomId === roomId);
    const box = shape && outlineShape(shape,layout.walls).box;
    const point = box ? {x:(box.left+box.right)/2, y:(box.top+box.bottom)/2} : item && marker(layout,item);
    return { ...entry, index, item, point, roomId, name:entry.name ?? item?.name ?? roomName(roomId) };
  });
  const activeRoom = room && rows.some(r=>r.roomId===room) ? room : '';
  const filtered = activeRoom ? rows.filter(r => r.roomId === activeRoom) : rows;
  const current = filtered.find(r => r.id === (focus ?? selected)) ?? filtered.find(r => r.warn) ?? filtered[0];
  function choose(r) { setSelected(r.id); onPick?.(r); }
  const groups = [...new Set(rows.map(r => r.roomId).filter(Boolean))];
  const local = near && current.point;
  const points = filtered.filter(r => r.point);
  const bounds = [...points.map(r => r.point), ...(!activeRoom ? [...layout.positions.values(), ...layout.walls.flatMap(w=>[{x:w.x1,y:w.y1},{x:w.x2,y:w.y2}])] : [])];
  const xs = bounds.map(p=>p.x), ys = bounds.map(p=>p.y);
  const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
  const height = Math.min(compact ? 258 : 374, Math.max(230, width * .57));
  const scale = local ? Math.min(width/32,height/20) : Math.min(width/Math.max(16,right-left+10),height/Math.max(14,bottom-top+10));
  const x0 = (local ? local.x : (left+right)/2) - width/scale/2;
  const y0 = (local ? local.y : (top+bottom)/2) - height/scale/2;
  const pins = points.map(r=>({...r,x:(r.point.x-x0)*scale,y:(r.point.y-y0)*scale}))
    .filter(p=>p.x>=0 && p.x<=width && p.y>=0 && p.y<=height)
    .sort((a,b)=>Number(b.id===current.id)-Number(a.id===current.id) || Number(!!b.warn)-Number(!!a.warn));
  arrange(pins.filter((p,i)=>i===0 || p.warn || pins.length<=5 || roomMode),width,height);
  return <section className="spatial" aria-label={title}>
    <div className="spatial-tools"><strong>{title}</strong>
      {!roomMode && groups.length>1 && <select aria-label="按房间聚焦" value={activeRoom} onChange={e=>{setRoom(e.target.value);setNear(false);}}><option value="">全部房间</option>
        {groups.map(id=><option key={id} value={id}>{roomName(id)} · {rows.filter(r=>r.roomId===id).length} 项</option>)}</select>}
      {!roomMode && <button type="button" disabled={!current.point} onClick={()=>setNear(!near)}>{local?'返回总览':'设备附近'}</button>}
    </div>
    <div ref={node} className="spatial-map" style={{height:points.length ? height : 'auto'}}>
      {!points.length ? <p>暂无可定位的目标，可在下方查看详情。</p> : <>
        <svg width="100%" height="100%" aria-label="户型与设备位置">
          <g transform={'scale('+scale+') translate('+(-x0)+' '+(-y0)+')'}>
            <FloorLayer layout={layout} devices={context.devices} activeItem={current.item || {roomId:current.roomId}} unit={1/scale} roomName={roomName}
              onRoom={roomMode ? id=>{const r=rows.find(v=>v.id===id);if(r) choose(r);} : undefined}/>
          </g>
          {pins.map(p=>p.label && <line key={p.id} x1={p.x} y1={p.y} x2={p.label.x+p.label.w/2} y2={p.label.y+p.label.h/2} stroke="var(--accent)"/>)}
        </svg>
        {pins.reverse().map(p=><React.Fragment key={p.id}>
          <button type="button" className="spatial-dot" aria-label={'定位 '+p.name+' '+(p.index+1)} aria-pressed={p.id===current.id} style={{left:p.x,top:p.y}} onClick={()=>choose(p)}>{p.index+1}</button>
          {p.label && <button type="button" className={'spatial-tag '+(p.warn?'warn':p.ok?'ok':'')} aria-pressed={p.id===current.id} style={{left:p.label.x,top:p.label.y,width:p.label.w,height:p.label.h}} onClick={()=>choose(p)}>
            <b>{p.name}</b><span>{p.short ?? p.text}</span></button>}
        </React.Fragment>)}
      </>}
    </div>
    <div className="spatial-list">{filtered.map(r=><button type="button" key={r.id} aria-pressed={r.id===current.id} onClick={()=>choose(r)}>
      {r.index+1} · {r.name}{r.warn?' · 需核对':''}{!r.point?' · 未布放':''}</button>)}</div>
    <div className="spatial-detail">{[!roomMode && roomName(current.roomId),current.name,current.item?.note,current.deviceId && '尾号 '+current.deviceId.slice(-6),current.text].filter(Boolean).join(' · ')}</div>
  </section>;
}
