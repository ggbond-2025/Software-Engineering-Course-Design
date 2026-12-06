import React, { useEffect, useRef, useState } from "react";
import { Grid2X2, MousePointer2, Move, Redo2, Undo2 } from "lucide-react";
import { api } from "../api/client";
import { Art, Dialog, ErrorNotice, Field } from "./ui";
import { Control } from "./Devices";
import { containsPoint, nearestWall, outlineBounds, outlineWalls, overlaps, roomShapes } from "./floorGeometry";

const tools = [["select", "选择"], ["wall", "墙体"], ["door", "门"], ["window", "窗"], ["pan", "平移"]];
const shapeTransfer = "application/x-home-room";
const templateTransfer = "application/x-home-template";
const defaultView = { zoom: 1, x: 0, y: 0 };
const gridFloor = (point) => ({ x: Math.max(0, Math.round(point.x)), y: Math.max(0, Math.round(point.y)) });

export function HouseLayout({
  info, devices, onChange, revision, editing, selected, onSelect, types,
  preview, placement, onPlaceTemplate, onPlaceItem, cancelPlacement, busy,
  feedback, navigation, step, onBeginEdit,
  onRoomFocus, focusedRoom,
}) {
  const house = info.houseId;
  const manage = info.role === "admin";
  const drawing = manage && editing && step === "layout";
  const path = "houses/" + house + "/layout";
  const [layout, setLayout] = useState(null);
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [tool, setTool] = useState("select");
  const [start, setStart] = useState(null);
  const [hover, setHover] = useState(null);
  const [room, setRoom] = useState("");
  const [roomName, setRoomName] = useState("");
  const [object, setObject] = useState(null);
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [history, setHistory] = useState({ back: [], forward: [] });
  const [view, setView] = useState(defaultView);
  const [space, setSpace] = useState(false);
  const [moveItem, setMoveItem] = useState(false);
  const map = useRef(null);
  const planFile = useRef(null);
  const version = useRef(null);
  const dragging = useRef(null);
  const changing = useRef(false);

  useEffect(() => {
    let active = true;
    Promise.all([api(path, { house, withVersion: true }), api("furniture", { house })])
      .then(([result, rows]) => {
        if (!active) return;
        if (version.current && version.current !== result.version) setHistory({ back: [], forward: [] });
        version.current = result.version;
        setLayout(result.data);
        setItems(rows.items);
      })
      .catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [house, path, revision]);

  useEffect(() => {
    setTool("select");
    setStart(null);
    setDraft(null);
    setMoveItem(false);
    setHover(null);
    setObject(null);
  }, [drawing, step]);
  useEffect(() => { if (placement) map.current?.focus(); }, [placement]);

  function chooseTool(next) {
    setTool(next);
    setMoveItem(false);
    setStart(null);
    setHover(null);
    map.current?.focus();
  }

  async function save(next, message, after = null) {
    if (changing.current || busy) return false;
    changing.current = true;
    setSaving(true);
    setError("");
    try {
      const result = await api(path, { house, method: "PUT", body: next, etag: version.current, withVersion: true });
      version.current = result.version;
      setLayout(result.data);
      setHistory(after || { back: [...history.back.slice(-29), layout], forward: [] });
      setStatus(message);
      onChange();
      return true;
    } catch (failure) {
      setError(failure.message);
      if (failure.status === 409) onChange();
      return false;
    } finally {
      changing.current = false;
      setSaving(false);
    }
  }

  function undo() {
    const previous = history.back.at(-1);
    if (previous) save(previous, "已撤销户型操作", {
      back: history.back.slice(0, -1), forward: [layout, ...history.forward],
    });
  }
  function redo() {
    const next = history.forward[0];
    if (next) save(next, "已重做户型操作", {
      back: [...history.back, layout], forward: history.forward.slice(1),
    });
  }

  async function exchange(file) {
    if (changing.current) return;
    changing.current = true;
    setSaving(true);
    try {
      const data = JSON.parse(await file.text());
      await api(path + "/import", { house, method: "POST", body: data });
      setHistory({ back: [], forward: [] });
      setStatus("已导入完整布局");
      setError("");
      onChange();
    } catch (failure) {
      setError(failure.message);
    } finally {
      changing.current = false;
      setSaving(false);
    }
  }
  async function download() {
    try {
      const data = await api(path + "/export", { house });
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "住宅布局.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 500);
    } catch (failure) {
      setError(failure.message);
    }
  }

  if (!layout) return <><aside className="library-rail rail">{navigation}</aside><p>{error || "正在读用户型"}</p></>;

  const item = items.find((entry) => entry.itemId === selected);
  const itemType = types.find((type) => type.typeId === item?.typeId);
  const device = devices.find((entry) => entry.itemId === selected);
  const rooms = layout.roomOutlines.map((outline) => ({ ...outline, box: outlineBounds(outline, layout.walls) }));
  const activeRoom = object?.kind === "room" ? rooms.find((entry) => entry.roomId === object.id) : null;
  const activeWall = object?.kind === "wall" ? layout.walls.find((entry) => entry.id === object.id) : null;
  const activeOpening = object?.kind === "opening" ? layout.openings.find((entry) => entry.id === object.id) : null;
  const placing = manage && (placement || moveItem);
  const activeLayout = draft?.layout || layout;
  const positions = new Map(activeLayout.placements.map((row) => [row.itemId, row]));
  const viewportWidth = Math.max(60, ...layout.walls.flatMap((w) => [w.x1 + 5, w.x2 + 5]),
    ...layout.placements.map((row) => row.x + 5)) + 4;
  const viewportHeight = Math.max(36, ...layout.walls.flatMap((w) => [w.y1 + 5, w.y2 + 5]),
    ...layout.placements.map((row) => row.y + 5)) + 4;
  const width = viewportWidth / view.zoom;
  const height = viewportHeight / view.zoom;
  const originX = -2 + view.x + (viewportWidth - width) / 2;
  const originY = -2 + view.y + (viewportHeight - height) / 2;

  function labelForRoom(id) {
    return layout.rooms.find((entry) => entry.roomId === id)?.name || "未分房";
  }
  function localPoint(event, matrix = map.current.getScreenCTM()) {
    return new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
  }
  function pickItem(id) {
    setObject(null);
    onSelect(id);
  }
  function pickGeometry(kind, id) {
    onSelect("");
    setObject(kind ? { kind, id } : null);
  }
  function roomAt(point) {
    return rooms.find((entry) => containsPoint(entry.box, point))?.roomId;
  }

  async function addRoom(shape, point) {
    const size = roomShapes[shape];
    const box = { left: point.x, top: point.y, right: point.x + size.width, bottom: point.y + size.height };
    if (rooms.some((entry) => overlaps(entry.box, box))) {
      setError("新房间与已绘制房间重叠，请换一个位置。");
      return;
    }
    const roomId = room || crypto.randomUUID();
    const record = { roomId, name: roomName.trim() || "房间 " + (layout.rooms.length + 1) };
    const ids = Array.from({ length: 4 }, () => crypto.randomUUID());
    if (await save({
      ...layout,
      rooms: room ? layout.rooms : [...layout.rooms, record],
      walls: [...layout.walls, ...outlineWalls(ids, box)],
      roomOutlines: [...layout.roomOutlines, { roomId, wallIds: ids }],
    }, "已绘制房间")) {
      setTool("select");
      setRoom("");
      setRoomName("");
      pickGeometry("room", roomId);
    }
  }

  async function addOpening(point) {
    const transform = map.current.getScreenCTM();
    const hit = nearestWall(point, layout.walls, 16 / Math.hypot(transform.a, transform.b));
    if (!hit) {
      setError("请在墙体上选择门窗位置。");
      return;
    }
    if (layout.openings.some((entry) => entry.wallId === hit.wallId && Math.abs(entry.offset - hit.offset) < 0.06)) {
      setError("此位置已有门窗。");
      return;
    }
    const opening = { id: crypto.randomUUID(), wallId: hit.wallId, type: tool, offset: hit.offset };
    if (await save({ ...layout, openings: [...layout.openings, opening] }, "已添加" + (tool === "door" ? "门" : "窗"))) {
      setTool("select");
      pickGeometry("opening", opening.id);
    }
  }

  function clickMap(event) {
    if (changing.current || busy || space || tool === "pan" || draft) return;
    const point = gridFloor(localPoint(event));
    if (placing) {
      if (placement?.spec) onPlaceTemplate(placement.spec, { ...point, roomId: roomAt(point) || null });
      else if (item) {
        onPlaceItem(item, { ...point, roomId: roomAt(point) || item.roomId });
        setMoveItem(false);
      }
      return;
    }
    if (!drawing) return;
    if (tool === "wall") {
      if (!start) { setStart(point); return; }
      if (start.x === point.x && start.y === point.y) return;
      const wall = { id: crypto.randomUUID(), x1: start.x, y1: start.y, x2: point.x, y2: point.y };
      save({ ...layout, walls: [...layout.walls, wall] }, "已保存墙段")
        .then((saved) => { if (saved) { setStart(null); setHover(null); } });
    } else if (roomShapes[tool]) {
      addRoom(tool, point);
    } else if (tool === "door" || tool === "window") {
      addOpening(localPoint(event));
    } else if (!event.target.closest("[data-outline]")) {
      pickGeometry("", "");
    }
  }

  function startDrag(event) {
    if (event.button !== 0 || changing.current || busy) return;
    const matrix = map.current.getScreenCTM();
    if (space || tool === "pan") {
      dragging.current = { kind: "pan", matrix, start: localPoint(event, matrix), view };
    } else {
      const group = event.target.closest("[data-outline]");
      if (!drawing || tool !== "select" || placing || !group) return;
      const entry = rooms.find((candidate) => candidate.roomId === group.dataset.outline);
      pickGeometry("room", entry.roomId);
      dragging.current = { kind: "room", entry, edge: event.target.dataset.edge, matrix, start: localPoint(event, matrix) };
    }
    event.target.setPointerCapture(event.pointerId);
  }

  function roomDrag(session, point) {
    const { box } = session.entry;
    const dx = Math.round(point.x - session.start.x);
    const dy = Math.round(point.y - session.start.y);
    if (!dx && !dy) return null;
    const shiftX = session.edge ? 0 : Math.max(-box.left, dx);
    const shiftY = session.edge ? 0 : Math.max(-box.top, dy);
    const next = {
      left: box.left + shiftX, right: box.right + shiftX,
      top: box.top + shiftY, bottom: box.bottom + shiftY,
    };
    if (session.edge === "left") next.left = Math.max(0, Math.min(box.right - 3, box.left + dx));
    if (session.edge === "right") next.right = Math.max(box.left + 3, box.right + dx);
    if (session.edge === "top") next.top = Math.max(0, Math.min(box.bottom - 3, box.top + dy));
    if (session.edge === "bottom") next.bottom = Math.max(box.top + 3, box.bottom + dy);
    const sides = new Map(outlineWalls(session.entry.wallIds, next).map((wall) => [wall.id, wall]));
    const moved = layout.placements.map((row) => {
      if (!containsPoint(box, row) || row.roomId && row.roomId !== session.entry.roomId) return row;
      return {
        ...row, roomId: session.entry.roomId,
        x: Math.min(next.right, Math.max(next.left, row.x + shiftX)),
        y: Math.min(next.bottom, Math.max(next.top, row.y + shiftY)),
      };
    });
    return {
      box: next,
      valid: !rooms.some((entry) => entry.roomId !== session.entry.roomId && overlaps(entry.box, next)),
      layout: { ...layout, walls: layout.walls.map((wall) => sides.get(wall.id) || wall), placements: moved },
    };
  }

  function movePointer(event) {
    const session = dragging.current;
    if (!session) {
      if (drawing && start) setHover(gridFloor(localPoint(event)));
      return;
    }
    const point = localPoint(event, session.matrix);
    if (session.kind === "pan") {
      setView({ ...session.view, x: session.view.x + session.start.x - point.x, y: session.view.y + session.start.y - point.y });
    } else {
      session.target = roomDrag(session, point);
      setDraft(session.target);
    }
  }

  function finishDrag(cancelled) {
    const session = dragging.current;
    if (!session) return;
    dragging.current = null;
    setDraft(null);
    if (cancelled || session.kind === "pan" || !session.target) return;
    if (session.target.valid) {
      save(session.target.layout, session.edge ? "已调整房间尺寸" : "已移动房间");
    } else {
      setError("房间不能与其他已绘制房间重叠。");
    }
  }

  function removeGeometry() {
    const walls = activeRoom?.wallIds || (activeWall ? [activeWall.id] : []);
    save({
      ...layout,
      walls: layout.walls.filter((wall) => !walls.includes(wall.id)),
      openings: layout.openings.filter((entry) => entry.id !== activeOpening?.id && !walls.includes(entry.wallId)),
      roomOutlines: layout.roomOutlines.filter((entry) => entry.roomId !== activeRoom?.roomId),
    }, "已移除图纸中的选中项").then((saved) => { if (saved) pickGeometry("", ""); });
  }

  function bindLock(lockId) {
    const openings = layout.openings.map((entry) => {
      if (entry.id !== activeOpening.id) return entry;
      const { lockItemId, ...door } = entry;
      return lockId ? { ...door, lockItemId: lockId } : door;
    });
    save({ ...layout, openings }, "已保存门锁关联");
  }

  const drawingTool = placing || drawing && tool !== "select" && tool !== "pan";
  let mapHint = "左上原点 · 每格 0.20 米";
  if (placing) mapHint = "点击户型图中的目标位置";
  else if (drawing && tool === "wall") mapHint = start ? "点击墙段终点" : "点击墙段起点";
  else if (drawing && roomShapes[tool]) mapHint = "点击空白网格放置房间";
  else if (drawing && (tool === "door" || tool === "window")) mapHint = "点击墙体放置门窗";
  return (
    <>
      <aside className="library-rail rail" aria-label="房屋工具与家具库">
        {navigation}
        {drawing && (
          <section className="drawing-tools">
            <h2>绘制户型</h2>
            <div className="map-tool-group" role="group" aria-label="画布工具">
              {tools.map(([id, label]) => <button key={id} type="button"
                aria-pressed={tool === id} onClick={() => chooseTool(id)}>{label}</button>)}
            </div>
            <Field label="本次绘制的房间">
              <select value={room} onChange={(event) => setRoom(event.target.value)}>
                <option value="">新建房间</option>
                {layout.rooms.filter((entry) => !rooms.some((shape) => shape.roomId === entry.roomId))
                  .map((entry) => <option key={entry.roomId} value={entry.roomId}>{entry.name}</option>)}
              </select>
            </Field>
            {!room && <Field label="新房间名称">
              <input value={roomName} maxLength={24} onChange={(event) => setRoomName(event.target.value)} placeholder="可在绘制后改名" />
            </Field>}
            <div className="map-tool-group" role="group" aria-label="房间形状">
              {Object.entries(roomShapes).map(([id, shape]) => (
                <button key={id} type="button" draggable aria-pressed={tool === id}
                  onClick={() => chooseTool(id)}
                  onDragStart={(event) => event.dataTransfer.setData(shapeTransfer, id)}>
                  {shape.label}
                </button>
              ))}
            </div>
            <p>拖入房间，或在网格中点击放置。选中房间后可拖动整体和边框。</p>
            <h3>户型文件与重置</h3>
            <div className="service-actions">
              <button onClick={() => planFile.current.click()} disabled={saving}>导入户型</button>
              <button onClick={download}>导出完整布局</button>
              <button onClick={() => setConfirmClear(true)} disabled={saving || !layout.walls.length && !layout.placements.length}>清空户型</button>
            </div>
            <input ref={planFile} type="file" accept=".json,application/json" hidden aria-label="导入完整布局"
              onChange={(event) => {
                const file = event.target.files[0];
                if (file) exchange(file);
                event.target.value = "";
              }} />
          </section>
        )}
      </aside>
      <section className="floor-panel" aria-label="房屋户型">
        <header className="floor-head">
          <span className="floor-icon"><Grid2X2 size={21} /></span>
          <div><h1>房屋平面图</h1><p>{rooms.length} 个已绘制房间</p></div>
          {drawing && <div className="floor-history" aria-label="户型历史">
            <button className="icon" disabled={saving || !history.back.length} aria-label="撤销" onClick={undo}><Undo2 size={18} /></button>
            <button className="icon" disabled={saving || !history.forward.length} aria-label="重做" onClick={redo}><Redo2 size={18} /></button>
          </div>}
        </header>
        <div className="floor-feedback">{feedback}</div>
        <ErrorNotice error={error} />
        <div className="floor-stage">
          <svg ref={map} tabIndex={0} aria-label="本屋二维户型"
            className={drawingTool ? "plan-map drawing" : space || tool === "pan" ? "plan-map panning" : "plan-map"}
            viewBox={`${originX} ${originY} ${width} ${height}`}
            onClick={clickMap}
            onPointerDown={startDrag} onPointerMove={movePointer}
            onPointerUp={() => finishDrag(false)} onPointerCancel={() => finishDrag(true)}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                chooseTool("select");
                if (placement) cancelPlacement();
              }
              if (event.code === "Space") { event.preventDefault(); setSpace(true); }
              if (drawing && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") {
                event.preventDefault();
                if (event.shiftKey) redo();
                else undo();
              }
            }}
            onKeyUp={(event) => { if (event.code === "Space") setSpace(false); }}
            onBlur={() => setSpace(false)}
            onDragOver={(event) => {
              if (manage && event.dataTransfer.types.includes(templateTransfer) ||
                  drawing && event.dataTransfer.types.includes(shapeTransfer)) {
                event.preventDefault();
                event.dataTransfer.dropEffect = "copy";
              }
            }}
            onDrop={(event) => {
              if (!manage || busy || changing.current) return;
              const shape = event.dataTransfer.getData(shapeTransfer);
              const type = types.find((entry) => entry.typeId === event.dataTransfer.getData(templateTransfer));
              const point = gridFloor(localPoint(event));
              if (drawing && roomShapes[shape]) {
                event.preventDefault();
                addRoom(shape, point);
              } else if (type) {
                event.preventDefault();
                onPlaceTemplate(type, { ...point, roomId: roomAt(point) || null });
              }
            }}>
            <defs>
              <pattern id="grid-cell" width="1" height="1" patternUnits="userSpaceOnUse">
                <path d="M1 0H0V1" fill="none" stroke="#dbcbba" strokeWidth=".055" />
              </pattern>
              <pattern id="grid-metre" width="5" height="5" patternUnits="userSpaceOnUse">
                <rect width="5" height="5" fill="url(#grid-cell)" />
                <path d="M5 0H0V5" fill="none" stroke="#bfab97" strokeWidth=".11" />
              </pattern>
            </defs>
            <rect x={originX} y={originY} width={width} height={height} fill="url(#grid-metre)" />
            {rooms.map((entry) => {
              const active = activeRoom?.roomId === entry.roomId || focusedRoom === entry.roomId;
              const box = active && draft ? draft.box : entry.box;
              return (
                <g key={entry.roomId} data-outline={entry.roomId}
                  onClick={onRoomFocus && ((event) => {
                    event.stopPropagation();
                    onRoomFocus(entry.roomId);
                  })}
                  className={active ? "outline active" : "outline"}>
                  <rect x={box.left} y={box.top} width={box.right - box.left} height={box.bottom - box.top} />
                  <text className="room-label" x={(box.left + box.right) / 2} y={box.top + 2.1}>{labelForRoom(entry.roomId)}</text>
                  {drawing && active && [
                    ["top", box.left, box.top, box.right, box.top],
                    ["right", box.right, box.top, box.right, box.bottom],
                    ["bottom", box.left, box.bottom, box.right, box.bottom],
                    ["left", box.left, box.top, box.left, box.bottom],
                  ].map(([edge, x1, y1, x2, y2]) => <line key={edge} data-edge={edge} x1={x1} y1={y1} x2={x2} y2={y2} />)}
                </g>
              );
            })}
            {activeLayout.walls.map((wall) => {
              const belongs = rooms.some((entry) => entry.wallIds.includes(wall.id));
              return <line key={wall.id} data-wall={wall.id} x1={wall.x1} y1={wall.y1} x2={wall.x2} y2={wall.y2}
                className={wall.id === activeWall?.id ? "plan-wall active" : "plan-wall"}
                pointerEvents={belongs ? "none" : undefined}
                onClick={(event) => {
                  if (drawing && tool === "select" && !placing) {
                    event.stopPropagation();
                    pickGeometry("wall", wall.id);
                  }
                }} />;
            })}
            {activeLayout.openings.map((entry) => {
              const wall = activeLayout.walls.find((row) => row.id === entry.wallId);
              if (!wall) return null;
              const dx = wall.x2 - wall.x1, dy = wall.y2 - wall.y1;
              return <g key={entry.id} data-opening={entry.id}
                className={activeOpening?.id === entry.id ? "plan-opening active" : "plan-opening"}
                transform={`translate(${wall.x1 + dx * entry.offset} ${wall.y1 + dy * entry.offset}) rotate(${Math.atan2(dy, dx) * 180 / Math.PI})`}
                onClick={(event) => {
                  if (drawing && tool === "select" && !placing) {
                    event.stopPropagation();
                    pickGeometry("opening", entry.id);
                  }
                }}>
                <title>{entry.type === "door" ? "门" : "窗"}</title>
                {entry.type === "door" ? <><path className="opening-break" d="M-2 0H2" />
                  <path className="door-shape" d="M-2 4V0M-2 4A4 4 0 0 1 2 0" /></>
                  : <path className="window-shape" d="M-2.25 -.3H2.25M-2.25 .3H2.25" />}
              </g>;
            })}
            {items.filter((entry) => positions.has(entry.itemId)).map((entry) => {
              const position = positions.get(entry.itemId);
              const current = devices.find((row) => row.itemId === entry.itemId);
              const type = types.find((row) => row.typeId === entry.typeId);
              return <g className={selected === entry.itemId ? "map-item is-selected" : "map-item"}
                key={entry.itemId} transform={`translate(${position.x} ${position.y})`}
                onClick={(event) => {
                  if (!placing && !space && tool === "select") {
                    event.stopPropagation();
                    pickItem(entry.itemId);
                  }
                }}>
                <circle r="1.8" fill={current?.values?.power ? "#efd49d" : "#f3e5d8"} />
                {type && <image href={"/models/" + type.images[0].replace("builtin/", "") + ".webp"}
                  x="-1.9" y="-1.45" width="3.8" height="2.9" transform={`rotate(${position.angle})`} />}
                <text x="2.2" y=".55" fontSize="1.35">{entry.name}</text>
              </g>;
            })}
            {start && <circle cx={start.x} cy={start.y} r=".65" fill="var(--accent)" />}
            {start && hover && <line className="wall-preview" x1={start.x} y1={start.y} x2={hover.x} y2={hover.y} />}
          </svg>
          {manage && !editing && !layout.walls.length && !layout.placements.length && !placing && !preview && (
            <div className="floor-starter"><button className="primary" onClick={onBeginEdit}>绘制户型</button></div>
          )}
          <div className="map-view-actions" aria-label="画布视图">
            <button className="icon" aria-label="平移画布" aria-pressed={tool === "pan"} onClick={() => chooseTool(tool === "pan" ? "select" : "pan")}><Move size={17} /></button>
            <button className="icon" aria-label="缩小" onClick={() => setView({ ...view, zoom: Math.max(0.5, view.zoom / 1.2) })}>−</button>
            <button className="icon" aria-label="重置缩放" onClick={() => setView(defaultView)}>{Math.round(view.zoom * 100)}%</button>
            <button className="icon" aria-label="放大" onClick={() => setView({ ...view, zoom: Math.min(4, view.zoom * 1.2) })}>＋</button>
            <button aria-label="适应画布" onClick={() => setView(defaultView)}>适应</button>
          </div>
        </div>
        <footer className="floor-foot">
          <MousePointer2 size={16} />
          <span>{mapHint}</span>
          {placement && <button type="button" onClick={cancelPlacement}>取消布放</button>}
          <output role="status">{saving ? "正在保存" : status}</output>
        </footer>
      </section>
      <aside className="inspector rail" aria-label="选中项">
        {preview || <>
          {drawing && activeRoom && <section>
            <h2>房间属性</h2>
            <form className="room-details" key={activeRoom.roomId + labelForRoom(activeRoom.roomId)} onSubmit={(event) => {
              event.preventDefault();
              const name = new FormData(event.currentTarget).get("name").trim();
              if (!name) return;
              save({ ...layout, rooms: layout.rooms.map((row) =>
                row.roomId === activeRoom.roomId ? { ...row, name } : row) }, "已更新房间名称");
            }}>
              <Field label="房间名称"><input name="name" maxLength={24} required defaultValue={labelForRoom(activeRoom.roomId)} /></Field>
              <p>{((activeRoom.box.right - activeRoom.box.left) * (activeRoom.box.bottom - activeRoom.box.top) * 0.04).toFixed(2)} 平方米</p>
              <div className="service-actions">
                <button>保存房间名称</button>
                <button type="button" onClick={removeGeometry}>移除绘制轮廓</button>
              </div>
            </form>
          </section>}
          {drawing && activeWall && <section><h2>墙体属性</h2>
            <p>长度 {(Math.hypot(activeWall.x2 - activeWall.x1, activeWall.y2 - activeWall.y1) * 0.2).toFixed(2)} 米</p>
            <button onClick={removeGeometry}>移除墙段</button>
          </section>}
          {drawing && activeOpening && <section>
            <h2>{activeOpening.type === "door" ? "门" : "窗"}的属性</h2>
            {activeOpening.type === "door" && <Field label="绑定门锁">
              <select value={activeOpening.lockItemId || ""} disabled={saving}
                onChange={(event) => bindLock(event.target.value)}>
                <option value="">无</option>
                {items.filter((entry) =>
                  types.find((type) => type.typeId === entry.typeId)?.capabilities.some((cap) => cap.key === "locked") &&
                  !layout.openings.some((row) => row.id !== activeOpening.id && row.lockItemId === entry.itemId))
                  .map((entry) => <option key={entry.itemId} value={entry.itemId}>{entry.name}</option>)}
              </select>
            </Field>}
            <button onClick={removeGeometry}>移除{activeOpening.type === "door" ? "门" : "窗"}</button>
          </section>}
          {!activeRoom && !activeWall && !activeOpening && <section className="inspector-section">
            <h2>{drawing ? "户型属性" : "选中项"}</h2>
            {drawing && !item && <p className="service-meta">在图中选择房间、墙体或门窗。</p>}
            <Field label="台账物品"><select value={selected} onChange={(event) => pickItem(event.target.value)}>
              <option value="">选择物品</option>
              {items.map((entry) => <option key={entry.itemId} value={entry.itemId}>{entry.name}</option>)}
            </select></Field>
            {item && <div className="map-item-summary">
              {itemType && <div className="preview-art"><Art model id={itemType.images[0]} /></div>}
              <h3>{item.name}</h3>
              <p>{item.placed ? "已布放" : "待布放"} · ({item.x}, {item.y}) · {item.angle}°</p>
            </div>}
            {manage && item && <div className="service-actions">
              <button disabled={busy || saving} onClick={() => { setTool("select"); setMoveItem(!moveItem); map.current?.focus(); }}>
                {moveItem ? "取消布放" : item.placed ? "移动物品" : "布放物品"}
              </button>
              {item.placed && <button disabled={busy || saving}
                onClick={() => save({ ...layout, placements: layout.placements.map((row) =>
                  row.itemId === item.itemId ? { ...row, angle: (row.angle + 45) % 360 } : row) }, "已旋转物品")}>旋转 45°</button>}
            </div>}
            {device && <Control key={device.deviceId} device={device} house={house} />}
          </section>}
        </>}
      </aside>
      {confirmClear && <Dialog title="清空户型" close={() => setConfirmClear(false)}>
        <div className="editor">
          <p>将移除图纸上的墙体和门窗，并把已布放物品收回台账。这次操作可在当前编辑页撤销。</p>
          <footer><button onClick={() => setConfirmClear(false)}>取消</button>
            <button className="danger" disabled={saving} onClick={async () => {
              if (await save({ ...layout, walls: [], openings: [], placements: [], roomOutlines: [] }, "已清空户型")) {
                pickGeometry("", "");
                setConfirmClear(false);
              }
            }}>确认清空</button></footer>
        </div>
      </Dialog>}
    </>
  );
}
