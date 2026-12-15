import React, { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, MapPinOff, Minus, Pencil, Plus } from "lucide-react";
import { api } from "../api/client";
import { Art } from "./ui";
import { FloorLayer, floorModel, marker } from "./SpatialMap";

function Preview({ layout, rows, activeItem, select, roomName }) {
  const [whole, setWhole] = useState(false);
  const [zoom, setZoom] = useState(1);
  const target = marker(layout, activeItem);
  const points = rows.map((item) => ({ item, point: marker(layout, item) })).filter((row) => row.point);
  const bounds = [...layout.positions.values(), ...points.map((row) => row.point),
    ...layout.walls.flatMap((w) => [{ x: w.x1, y: w.y1 }, { x: w.x2, y: w.y2 }])];
  if (!target) return <div className="ledger-no-map"><MapPinOff size={32} />这件物品尚未布放，暂无地图位置</div>;
  const xs = bounds.map((p) => p.x), ys = bounds.map((p) => p.y);
  const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
  const overview = Math.max(18, right - left + 10, (bottom - top + 10) * 1.8);
  const width = whole ? overview : 42 / zoom;
  const height = width / 1.8;
  const cx = whole ? (left + right) / 2 : target.x, cy = whole ? (top + bottom) / 2 : target.y;
  const unit = width / 540;
  function resize(factor) {
    setWhole(false);
    setZoom(Math.min(5, Math.max(.35, (whole ? 42 / overview : zoom) * factor)));
  }
  return <>
    <div className="ledger-map-tools">
      <div className="tabs">
        <button className={!whole ? "selected" : ""} aria-pressed={!whole} onClick={() => { setWhole(false); setZoom(1); }}>设备附近</button>
        <button className={whole ? "selected" : ""} aria-pressed={whole} onClick={() => setWhole(true)}>全屋</button>
      </div>
      <div className="inline">
        <button aria-label="缩小预览" disabled={whole || zoom <= .35} onClick={() => resize(.67)}><Minus size={16} /></button>
        <button aria-label="放大预览" disabled={!whole && zoom >= 5} onClick={() => resize(1.5)}><Plus size={16} /></button>
      </div>
    </div>
    <svg className="ledger-map" aria-label="台账物品位置" viewBox={`${cx-width/2} ${cy-height/2} ${width} ${height}`}>
      <FloorLayer {...{ layout, roomName, unit, activeItem }} />
      {points.filter(({ point }) => Math.abs(point.x-cx) <= width/2 && Math.abs(point.y-cy) <= height/2).map(({ item, point }) => {
        const current = item.itemId === activeItem.itemId;
        const label = [item.name, roomName(item.roomId), item.note, (item.deviceId || item.itemId).slice(-6)].filter(Boolean).join(' · ');
        return <g key={item.itemId} transform={`translate(${point.x} ${point.y}) scale(${unit})`}
          className="ledger-point" role="button" tabIndex={-1} aria-label={label} aria-pressed={current}
          onClick={() => select(item.itemId)}>
          <title>{label}</title><circle r="11" fill="transparent" />
          <circle r={current ? 8 : 5} stroke="white" strokeWidth="2" fill={current ? '#b5441c' : '#645448'} />
        </g>;
      })}
      <g transform={`translate(${target.x} ${target.y}) scale(${unit})`} pointerEvents="none">
        <circle r="15" fill="none" stroke="#bc461d" strokeWidth="2.4" />
        <circle r="6" fill="#bc461d" stroke="white" strokeWidth="2" />
      </g>
    </svg>
  </>;
}

export function LedgerMap({ house, rows, allItems, typeById, roomName, activeItem, select, manage, onRename, onDetail, onLocate }) {
  const [layout, setLayout] = useState(null);
  const [error, setError] = useState("");
  const currentButton = useRef(null);
  const index = rows.indexOf(activeItem);
  const spec = typeById[activeItem.typeId];
  useEffect(() => {
    let active = true;
    api(`houses/${encodeURIComponent(house)}/layout`, { house }).then((result) => {
      if (active) setLayout(result);
    }).catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [house]);
  useEffect(() => {
    currentButton.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [activeItem.itemId, index]);
  const plan = floorModel(layout, allItems, typeById);
  const counts = new Map();
  for (const item of rows) counts.set(item.name, (counts.get(item.name) ?? 0) + 1);
  return <div className="ledger-split">
    <div className="ledger-picker" role="group" aria-label="物品位置列表">
      {rows.map((item) => <button key={item.itemId} ref={item === activeItem ? currentButton : null}
        aria-pressed={item === activeItem} onClick={() => select(item.itemId)}>
        {typeById[item.typeId] && <Art model id={typeById[item.typeId].images[0]} />}
        <span><strong>{item.name}</strong><small>{roomName(item.roomId)} · {item.note || (item.placed ? `(${item.x}, ${item.y})` : '待布放')}
          {counts.get(item.name) > 1 && ` · 尾号 ${(item.deviceId || item.itemId).slice(-6)}`}</small></span>
      </button>)}
    </div>
    <section className="ledger-focus" aria-label="位置预览">
      <div className="ledger-selection">
        <div aria-live="polite"><h3>{activeItem.name}</h3><small>{roomName(activeItem.roomId)} · {spec?.name} · 尾号 {(activeItem.deviceId || activeItem.itemId).slice(-6)}</small></div>
        <div className="inline">
          {manage && <button className="primary" disabled={!spec} onClick={() => onRename(activeItem, spec)}><Pencil size={15} />改名与备注</button>}
          <button aria-label="上一件" disabled={index === 0} onClick={() => select(rows[index-1].itemId)}><ChevronLeft size={17} /></button>
          <small>{index+1} / {rows.length}</small>
          <button aria-label="下一件" disabled={index === rows.length-1} onClick={() => select(rows[index+1].itemId)}><ChevronRight size={17} /></button>
        </div>
      </div>
      {activeItem.note && <p className="ledger-note">{activeItem.note}</p>}
      {error ? <p role="alert">{error}</p> : plan ? <Preview layout={plan} {...{ rows, activeItem, select, roomName }} /> : <p>正在加载户型…</p>}
      <div className="inline ledger-map-actions">
        <button disabled={!spec} onClick={() => onDetail(activeItem, spec)}>查看详情</button>
        {(activeItem.placed || manage) && <button onClick={() => onLocate(activeItem)}>{activeItem.placed ? '在户型中定位' : '布放'}</button>}
      </div>
    </section>
  </div>;
}
