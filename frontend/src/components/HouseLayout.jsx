import React, { useEffect, useRef, useState } from "react";
import { Grid2X2, MousePointer2, Move, Redo2, Undo2 } from "lucide-react";
import { api, requestId } from "../api/client";
import { Art, Dialog, ErrorNotice, Field } from "./ui";
import { Control } from "./Devices";
import { connectionLabel } from "./DeviceIdentification";
import { closedPoints, containsPoint, nearestWall, outlineShape, outlineWalls, overlaps, roomShapes } from "./floorGeometry";
import { lampGlowColor, openingCenter, PlanIcon, planFootprint, planVisual } from "./PlanIcon";

const tools = [["select", "选择"], ["wall", "墙体"], ["door", "门"], ["window", "窗"], ["pan", "平移"]];
const shapeTransfer = "application/x-home-room";
const templateTransfer = "application/x-home-template";
const defaultView = { zoom: 1, x: 0, y: 0 };
const gridFloor = (point) => ({ x: Math.max(0, Math.round(point.x)), y: Math.max(0, Math.round(point.y)) });
const roomColors = ["#f3e8d8", "#eee7d9", "#f5e8da", "#e9ede0"];
const labelShifts = [[0, 0], [0, 2], [0, -2], [-3, 0], [3, 0], [0, 4], [0, -4],
  [-4, 2], [4, 2], [-4, -2], [4, -2], [-6, 0], [6, 0], [0, 6], [0, -6],
  [-7, -4], [7, -4], [-7, 4], [7, 4]];
const labelMeasure = document.createElement("canvas").getContext("2d");
labelMeasure.font = "650 11px system-ui, sans-serif";

function sampleLabel(shape, text, items) {
  const center = shape.tiles.reduce((point, tile) => {
    const weight = (tile.right - tile.left) * (tile.bottom - tile.top) / shape.area;
    return { x: point.x + (tile.left + tile.right) / 2 * weight, y: point.y + (tile.top + tile.bottom) / 2 * weight };
  }, { x: 0, y: 0 });
  const halfWidth = labelMeasure.measureText(text).width / 20 + 0.65;
  const halfHeight = 0.95;
  const anchor = labelShifts.map(([x, y]) => ({ x: center.x + x, y: center.y + y })).find((point) => {
    const corners = [-1, 1].flatMap((x) => [-1, 1].map((y) => ({ x: point.x + x * halfWidth, y: point.y + y * halfHeight })));
    return corners.every((corner) => shape.tiles.some((tile) => containsPoint(tile, corner)))
      && !items.some(({ position, extentX, extentY }) => Math.abs(position.x - point.x) < halfWidth + extentX
        && Math.abs(position.y - point.y) < halfHeight + extentY);
  }) ?? center;
  return { ...anchor, halfWidth, halfHeight };
}

function ReferenceOptions({ preview, choices, change, rooms, placements }) {
  const used = new Set(Object.values(choices).map((choice) => choice.itemId));
  const retained = new Set(preview.items.map((row) => choices[row.sampleId]?.itemId ?? row.itemId).filter(Boolean));
  const returned = placements.filter((position) => !retained.has(position.itemId)).length;
  const missing = preview.items.filter((row) => !row.templateAvailable && !retained.has(choices[row.sampleId]?.itemId ?? row.itemId));
  const configurable = preview.items.filter((row) => row.kind === "device");
  return <>
    <dl className="reference-summary">
      <div><dt>房间</dt><dd>{preview.counts.rooms}</dd></div>
      <div><dt>门窗</dt><dd>{preview.counts.openings}</dd></div>
      <div><dt>布置</dt><dd>{preview.counts.items}</dd></div>
      <div><dt>复用台账</dt><dd>{retained.size}</dd></div>
      <div><dt>新建台账</dt><dd>{preview.counts.items - retained.size}</dd></div>
      <div><dt>收回台账</dt><dd>{returned}</dd></div>
    </dl>
    <p>原图纸将被替换，未选用的物品收回台账。撤销图纸变更后，本次新增记录留在台账待布放。</p>
    {missing.length > 0 && <ErrorNotice error={"缺少可用模板：" + missing.map((row) => row.name).join("、")} />}
    <details className="reference-devices" open={configurable.some((row) => row.candidates.length > 0)}>
      <summary>智能电器与已有设备</summary>
      <div className="reference-options">
        {configurable.map((row) => <div className="reference-option" key={row.sampleId}>
          {row.candidates.length ? <Field label={row.name}>
            <select value={choices[row.sampleId]?.itemId ?? ""} onChange={(event) => {
              const candidate = row.candidates.find((entry) => entry.itemId === event.target.value);
              const next = { ...choices };
              if (candidate) next[row.sampleId] = { itemId: candidate.itemId, mapping: candidate.mapping };
              else delete next[row.sampleId];
              change(next);
            }}>
              <option value="">{row.itemId ? "沿用未接入条目" : "新建未接入条目"}</option>
              {row.candidates.map((entry) => {
                const duplicate = row.candidates.some((other) => other.itemId !== entry.itemId &&
                  other.name === entry.name && other.roomId === entry.roomId &&
                  other.gatewayDeviceName === entry.gatewayDeviceName);
                return <option value={entry.itemId} key={entry.itemId}
                  disabled={used.has(entry.itemId) && choices[row.sampleId]?.itemId !== entry.itemId}>
                  {entry.name} · {rooms.find((room) => room.roomId === entry.roomId)?.name ?? "未分房"}
                  {entry.gatewayDeviceName && entry.gatewayDeviceName !== entry.name && " · " + entry.gatewayDeviceName}
                  {duplicate && " · " + (entry.childId || entry.itemId).slice(-6)}
                </option>;
              })}
            </select>
          </Field> : <>
            <strong>{row.name}</strong>
            <small>{row.connected ? "沿用已接入 · " + row.existingName : row.itemId ? "沿用未接入条目" : "新建未接入条目"}</small>
          </>}
        </div>)}
      </div>
    </details>
  </>;
}

export function HouseLayout({
  info, devices, onChange, revision, editing, selected, onSelect, types, registry,
  preview, placement, onPlaceTemplate, onPlaceItem, cancelPlacement, busy,
  feedback, navigation, step, renderIdentification,
  onRoomFocus, focusedRoom, onLayoutRoomsChange,
}) {
  const house = info.houseId;
  const manage = info.role === "admin";
  const drawing = manage && editing && step === "layout";
  const furnitureEditing = manage && editing && (step === "layout" || step === "library");
  const path = "houses/" + house + "/layout";
  const [layout, setLayout] = useState(null);
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [tool, setTool] = useState("select");
  const [start, setStart] = useState(null);
  const [hover, setHover] = useState(null);
  const [wallChain, setWallChain] = useState([]);
  const [room, setRoom] = useState("");
  const [roomName, setRoomName] = useState("");
  const [naming, setNaming] = useState(null);
  const [chooseExistingRoom, setChooseExistingRoom] = useState(false);
  const [object, setObject] = useState(null);
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [confirmReference, setConfirmReference] = useState(false);
  const [referencePreview, setReferencePreview] = useState(null);
  const [referenceChoices, setReferenceChoices] = useState({});
  const [referenceError, setReferenceError] = useState("");
  const [referenceReload, setReferenceReload] = useState(0);
  const [simulateImport, setSimulateImport] = useState(true);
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
    if (layout && onLayoutRoomsChange) onLayoutRoomsChange(layout.rooms.filter((room) =>
      layout.roomOutlines.some((outline) => outline.roomId === room.roomId)));
  }, [layout, onLayoutRoomsChange]);

  useEffect(() => {
    if (!confirmReference) return;
    let active = true;
    setReferencePreview(null);
    setReferenceChoices({});
    setReferenceError("");
    api(path + "/reference", { house, withVersion: true })
      .then((data) => { if (active) setReferencePreview(data); })
      .catch((failure) => { if (active) setReferenceError(failure.message); });
    return () => { active = false; };
  }, [confirmReference, house, path, referenceReload]);

  useEffect(() => {
    setTool("select");
    setStart(null);
    setDraft(null);
    setMoveItem(false);
    setHover(null);
    setWallChain([]);
    setObject(null);
    setNaming(null);
    setChooseExistingRoom(false);
    dragging.current = null;
  }, [editing, step]);
  useEffect(() => { if (placement) map.current?.focus(); }, [placement]);

  function chooseTool(next) {
    setTool(next);
    setMoveItem(false);
    setStart(null);
    setHover(null);
    setWallChain([]);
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
      setStatus("已导入完整布局。可在「设备接入」一键接入模拟电器。");
      setError("");
      onChange();
    } catch (failure) {
      setError(failure.message);
    } finally {
      changing.current = false;
      setSaving(false);
    }
  }
  async function importReference() {
    if (changing.current || busy || !referencePreview) return;
    changing.current = true;
    setSaving(true);
    setReferenceError("");
    try {
      const result = await api(path + "/reference", {
        house, method: "POST", etag: referencePreview.version, withVersion: true,
        body: { selections: referenceChoices, validationToken: referencePreview.data.validationToken },
      });
      version.current = result.version;
      setLayout(result.data);
      setHistory({ back: [...history.back.slice(-29), layout], forward: [] });
      setView(defaultView);
      setRoom("");
      setRoomName("");
      chooseTool("select");
      pickGeometry("", "");
      setConfirmReference(false);
      setStatus("已导入参考户型");
      if (simulateImport && referencePreview.data.simulator) {
        try {
          const result = await api("house/gateway/simulate", { house, method: "POST", body: {} });
          setStatus(`已导入参考户型，新增 ${result.added} 台模拟电器。${result.skipped ? `有 ${result.skipped} 台未接入，请在「设备接入」检查。` : "正在同步状态。"}`);
        } catch (failure) {
          setError("户型已导入。" + failure.message + "，可在「设备接入」重试接入。");
        }
      }
      onChange();
    } catch (failure) {
      setReferenceError(failure.message);
      if (failure.status === 409) onChange();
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

  const rooms = layout.roomOutlines.map((outline) => ({ ...outline, ...outlineShape(outline, layout.walls) }));
  const activeRoom = object?.kind === "room" ? rooms.find((entry) => entry.roomId === object.id) : null;
  const activeWall = object?.kind === "wall" ? layout.walls.find((entry) => entry.id === object.id) : null;
  const activeOpening = object?.kind === "opening" ? layout.openings.find((entry) => entry.id === object.id) : null;
  const placing = furnitureEditing && (placement || moveItem);
  const activeLayout = draft?.layout || layout;
  const positions = new Map(activeLayout.placements.map((row) => [row.itemId, row]));
  const pairedLocks = new Set(activeLayout.openings.map((opening) => opening.lockItemId).filter(Boolean));
  const onMap = (itemId) => positions.has(itemId) || pairedLocks.has(itemId);
  const item = items.find((entry) => entry.itemId === selected && (furnitureEditing || onMap(entry.itemId)));
  const itemType = types.find((type) => type.typeId === item?.typeId);
  const device = devices.find((entry) => entry.itemId === item?.itemId);
  const roomChoices = layout.rooms.filter((entry) => !rooms.some((shape) => shape.roomId === entry.roomId));
  const defaultRoomName = "房间 " + (layout.rooms.length + 1);
  const sampleIds = new Set(Object.values(activeLayout.referenceSlots ?? {}));
  const anchoredLocks = new Set([...pairedLocks]
    .filter((id) => sampleIds.has(id) && positions.has(id)));
  const referenceItems = activeLayout.referenceItems ?? [];
  const reference = referenceItems.find((entry) => "reference:" + entry.id === selected);
  const samplePlan = referenceItems.length > 0 || activeLayout.placements.some((row) => sampleIds.has(row.itemId));
  const mapItems = [
    ...items.filter((entry) => positions.has(entry.itemId) && !anchoredLocks.has(entry.itemId)),
    ...referenceItems.filter((entry) => entry.typeId !== "smartLock" || !entry.openingId).map((entry) => ({
      ...entry, itemId: "reference:" + entry.id, isReference: true,
    })),
  ].map((entry) => {
    const storedPosition = positions.get(entry.itemId) ?? entry;
    const current = devices.find((row) => row.itemId === entry.itemId);
    const type = types.find((row) => row.typeId === entry.typeId);
    const { artId, position, iconWidth, iconHeight } = planFootprint(entry, type, storedPosition, activeLayout, sampleIds);
    const angle = position.angle * Math.PI / 180;
    const sine = Math.abs(Math.sin(angle)), cosine = Math.abs(Math.cos(angle));
    const state = entry.appearance ?? current?.values ?? (entry.deviceId ? { power: false } : undefined);
    return { entry, position, artId, iconWidth, iconHeight, state,
      extentX: (cosine * iconWidth + sine * iconHeight) / 2, extentY: (sine * iconWidth + cosine * iconHeight) / 2 };
  });
  const viewportWidth = Math.max(60, ...layout.walls.flatMap((w) => [w.x1 + 5, w.x2 + 5]),
    ...layout.placements.map((row) => row.x + 5)) + 4;
  const viewportHeight = Math.max(36, ...layout.walls.flatMap((w) => [w.y1 + 5, w.y2 + 5]),
    ...layout.placements.map((row) => row.y + 5)) + 4;
  const width = viewportWidth / view.zoom;
  const height = viewportHeight / view.zoom;
  const originX = -2 + view.x + (viewportWidth - width) / 2;
  const originY = -2 + view.y + (viewportHeight - height) / 2;

  const nameCounts = new Map();
  for (const entry of items) nameCounts.set(entry.name, (nameCounts.get(entry.name) ?? 0) + 1);
  function itemLabel(entry) {
    const labels = [entry.name, entry.note];
    if (nameCounts.get(entry.name) > 1) labels.push(labelForRoom(entry.roomId), (entry.deviceId || entry.itemId).slice(-6));
    return labels.filter(Boolean).join(" · ");
  }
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
  function clickIcon(event, id) {
    if (!placing && !space && tool === "select") {
      event.stopPropagation();
      pickItem(id);
    }
  }
  function pickGeometry(kind, id) {
    onSelect("");
    setObject(kind ? { kind, id } : null);
  }
  function roomAt(point) {
    return rooms.find((entry) => entry.tiles.some((tile) => containsPoint(tile, point)))?.roomId;
  }

  async function addRoom(shape, point) {
    const size = roomShapes[shape];
    const box = { left: point.x, top: point.y, right: point.x + size.width, bottom: point.y + size.height };
    if (rooms.some((entry) => entry.tiles.some((tile) => overlaps(tile, box)))) {
      setError("新房间与已绘制房间重叠，请换一个位置。");
      return;
    }
    const sides = outlineWalls(Array.from({ length: 4 }, requestId), box);
    const walls = [...layout.walls];
    const ids = sides.map((side) => {
      const shared = walls.find((wall) => !wall.outlineOnly &&
        (wall.x1 === side.x1 && wall.y1 === side.y1 && wall.x2 === side.x2 && wall.y2 === side.y2 ||
         wall.x2 === side.x1 && wall.y2 === side.y1 && wall.x1 === side.x2 && wall.y1 === side.y2));
      if (shared) return shared.id;
      walls.push(side);
      return side.id;
    });
    await saveRoom(ids, walls);
  }

  async function saveRoom(ids, walls) {
    const roomId = room || requestId();
    const record = { roomId, name: roomName.trim() || defaultRoomName };
    const shape = outlineShape({ wallIds: ids }, walls);
    if (rooms.some((entry) => shape.tiles.some((tile) => entry.tiles.some((other) => overlaps(other, tile))))) {
      setError("房间与现有轮廓重叠。");
      return;
    }
    if (await save({
      ...layout,
      rooms: room ? layout.rooms : [...layout.rooms, record],
      walls,
      roomOutlines: [...layout.roomOutlines, { roomId, wallIds: ids }],
    }, "已绘制房间")) {
      setTool("select");
      setRoom("");
      setRoomName("");
      setWallChain([]);
      pickGeometry("room", roomId);
    }
  }

  async function saveRoomName(event) {
    event.preventDefault();
    const name = new FormData(event.currentTarget).get("name").trim();
    if (!name) {
      setError("房间名称不能为空。");
      return;
    }
    if (!naming.roomId) {
      setRoomName(name);
      setNaming(null);
      return;
    }
    if (await save({ ...layout, rooms: layout.rooms.map((entry) =>
      entry.roomId === naming.roomId ? { ...entry, name } : entry) }, "已更新房间名称")) setNaming(null);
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
    const opening = { id: requestId(), wallId: hit.wallId, type: tool, offset: hit.offset };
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
        const roomId = roomAt(point) ?? (rooms.length ? null : item.roomId);
        if (moveItem && positions.has(item.itemId)) {
          const placements = layout.placements.map((row) => {
            if (row.itemId !== item.itemId) return row;
            const moved = { ...row, ...point, roomId };
            delete moved.openingId;
            return moved;
          });
          save({ ...layout, placements }, "已移动物品").then((saved) => { if (saved) setMoveItem(false); });
        } else {
          onPlaceItem(item, { ...point, roomId });
        }
      }
      return;
    }
    if (!drawing) return;
    if (tool === "wall") {
      if (!start) { setStart(point); return; }
      if (start.x === point.x && start.y === point.y) return;
      const wall = { id: requestId(), x1: start.x, y1: start.y, x2: point.x, y2: point.y };
      save({ ...layout, walls: [...layout.walls, wall] }, "已保存墙段")
        .then((saved) => { if (saved) { setStart(null); setHover(null); } });
    } else if (tool === "trace") {
      const transform = map.current.getScreenCTM();
      const hit = nearestWall(localPoint(event), layout.walls, 14 / Math.hypot(transform.a, transform.b));
      if (hit) setWallChain((previous) => previous.includes(hit.wallId)
        ? previous.filter((id) => id !== hit.wallId) : previous.length < 6 ? [...previous, hit.wallId] : previous);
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
      const itemId = event.target.closest("[data-item]")?.dataset.item;
      if (furnitureEditing && tool === "select" && !placing && itemId && positions.has(itemId) && !anchoredLocks.has(itemId)) {
        pickItem(itemId);
        dragging.current = { kind: "item", itemId, position: positions.get(itemId), matrix,
          start: localPoint(event, matrix), screenX: event.clientX, screenY: event.clientY };
        event.target.setPointerCapture(event.pointerId);
        return;
      }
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
    const ids = session.entry.wallIds;
    const updatedWalls = layout.walls
      .filter((wall) => ids.includes(wall.id))
      .map((wall) => ids.length === 4 ? {
        ...wall, x1: wall.x1 === box.left ? next.left : next.right, x2: wall.x2 === box.left ? next.left : next.right,
        y1: wall.y1 === box.top ? next.top : next.bottom, y2: wall.y2 === box.top ? next.top : next.bottom,
      } : { ...wall, x1: wall.x1 + shiftX, x2: wall.x2 + shiftX, y1: wall.y1 + shiftY, y2: wall.y2 + shiftY });
    const sides = new Map(updatedWalls.map((wall) => [wall.id, wall]));
    const movesSharedWall = layout.walls.some((wall) => sides.has(wall.id) &&
      rooms.some((other) => other.roomId !== session.entry.roomId && other.wallIds.includes(wall.id)) &&
      ["x1", "y1", "x2", "y2"].some((key) => wall[key] !== sides.get(wall.id)[key]));
    const nextShape = outlineShape(session.entry, updatedWalls);
    const moved = layout.placements.map((row) => {
      const anchor = layout.openings.find((entry) => entry.id === row.openingId ||
        anchoredLocks.has(row.itemId) && entry.lockItemId === row.itemId);
      if (anchor && sides.has(anchor.wallId)) {
        const from = gridFloor(openingCenter(anchor, layout.walls.find((wall) => wall.id === anchor.wallId)));
        const to = gridFloor(openingCenter(anchor, sides.get(anchor.wallId)));
        return { ...row, x: Math.max(0, row.x + to.x - from.x), y: Math.max(0, row.y + to.y - from.y) };
      }
      if (!session.entry.tiles.some((tile) => containsPoint(tile, row)) || row.roomId && row.roomId !== session.entry.roomId) return row;
      return {
        ...row, roomId: session.entry.roomId,
        x: Math.min(next.right, Math.max(next.left, row.x + shiftX)),
        y: Math.min(next.bottom, Math.max(next.top, row.y + shiftY)),
      };
    });
    const nextLayout = { ...layout, walls: layout.walls.map((wall) => ({ ...wall, ...sides.get(wall.id) })), placements: moved };
    if (layout.referenceItems) {
      nextLayout.referenceItems = layout.referenceItems.map((row) => {
        const opening = layout.openings.find((entry) => entry.id === row.openingId);
        if (opening) {
          const wall = layout.walls.find((entry) => entry.id === opening.wallId);
          const target = sides.get(opening.wallId);
          if (!target) return row;
          const x = row.x + (target.x1 - wall.x1) * (1 - opening.offset) + (target.x2 - wall.x2) * opening.offset;
          const y = row.y + (target.y1 - wall.y1) * (1 - opening.offset) + (target.y2 - wall.y2) * opening.offset;
          return { ...row, x: Math.max(0, x), y: Math.max(0, y) };
        }
        if (row.roomId !== session.entry.roomId) return row;
        return { ...row, x: Math.min(next.right, Math.max(next.left, row.x + shiftX)),
          y: Math.min(next.bottom, Math.max(next.top, row.y + shiftY)) };
      });
    }
    return { shape: nextShape, layout: nextLayout, movesSharedWall,
      valid: !rooms.some((entry) => entry.roomId !== session.entry.roomId &&
        entry.tiles.some((tile) => nextShape.tiles.some((nextTile) => overlaps(tile, nextTile)))) };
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
    } else if (session.kind === "item") {
      if (!session.target && Math.hypot(event.clientX - session.screenX, event.clientY - session.screenY) < 4) return;
      const moved = gridFloor({ x: session.position.x + point.x - session.start.x, y: session.position.y + point.y - session.start.y });
      const placement = { ...session.position, ...moved, roomId: roomAt(moved) ?? null };
      delete placement.openingId;
      session.target = { layout: { ...layout, placements: layout.placements.map((row) =>
        row.itemId === session.itemId ? placement : row) }, moved };
      setDraft(session.target);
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
    if (session.kind === "item") {
      if (session.target.moved.x !== session.position.x || session.target.moved.y !== session.position.y) {
        save(session.target.layout, "已移动物品");
      }
      return;
    }
    if (session.target.movesSharedWall) {
      setError("这次调整会移动共用墙，请先解除相邻房间的轮廓。");
      return;
    }
    if (session.target.valid) {
      save(session.target.layout, session.edge ? "已调整房间尺寸" : "已移动房间");
    } else {
      setError("房间不能与其他已绘制房间重叠。");
    }
  }

  function removeGeometry() {
    const walls = activeRoom?.wallIds.filter((id) => !rooms.some((entry) =>
      entry.roomId !== activeRoom.roomId && entry.wallIds.includes(id))) || (activeWall ? [activeWall.id] : []);
    const openings = layout.openings.filter((entry) => entry.id !== activeOpening?.id && !walls.includes(entry.wallId));
    const placements = layout.placements.map((row) => {
      if (!row.openingId || openings.some((opening) => opening.id === row.openingId)) return row;
      const detached = { ...row };
      delete detached.openingId;
      return detached;
    });
    save({
      ...layout,
      walls: layout.walls.filter((wall) => !walls.includes(wall.id)),
      openings,
      placements,
      ...(layout.referenceItems && { referenceItems: layout.referenceItems.filter((row) =>
        (!activeRoom || row.roomId !== activeRoom.roomId)
        && (!row.openingId || openings.some((opening) => opening.id === row.openingId))) }),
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
  const importBlocked = referencePreview?.data.items.some((row) =>
    !row.templateAvailable && !row.itemId && !referenceChoices[row.sampleId]);
  let mapHint = "左上原点 · 每格 0.20 米";
  if (placing) mapHint = "点击户型图中的目标位置";
  else if (drawing && tool === "wall") mapHint = start ? "点击墙段终点" : "点击墙段起点";
  else if (drawing && roomShapes[tool]) mapHint = "点击空白网格放置房间";
  else if (drawing && tool === "trace") mapHint = "沿轮廓依次点击墙段，首尾闭合后保存";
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
            <div className="drawing-room">
              <div>
                <small>本次绘制的房间</small>
                <strong>{activeRoom ? labelForRoom(activeRoom.roomId) : room ? labelForRoom(room) : roomName || defaultRoomName}</strong>
              </div>
              <button type="button" disabled={saving} onClick={() => {
                setError("");
                const roomId = activeRoom?.roomId || room;
                setNaming({ roomId, name: roomId ? labelForRoom(roomId) : roomName || defaultRoomName });
              }}>编辑名称</button>
            </div>
            {roomChoices.length > 0 && <button type="button" className="draw-existing-room"
              onClick={() => setChooseExistingRoom(true)}>补画已有房间</button>}
            <div className="map-tool-group" role="group" aria-label="房间形状">
              {Object.entries(roomShapes).map(([id, shape]) => (
                <button key={id} type="button" draggable aria-pressed={tool === id}
                  onClick={() => chooseTool(id)}
                  onDragStart={(event) => event.dataTransfer.setData(shapeTransfer, id)}>
                  {shape.label}
                </button>
              ))}
              <button type="button" aria-pressed={tool === "trace"} onClick={() => chooseTool("trace")}>沿墙围房</button>
            </div>
            {tool === "trace" && <button type="button" disabled={
              ![4, 6].includes(wallChain.length) || !closedPoints(wallChain.map((id) => layout.walls.find((wall) => wall.id === id))).length
            } onClick={() => saveRoom(wallChain, layout.walls)}>保存墙段轮廓</button>}
            <p>拖入房间，或在网格中点击放置。选中房间后可拖动整体和边框。</p>
            <h3>户型文件与重置</h3>
            <div className="plan-file-actions">
              <button onClick={() => setConfirmReference(true)} disabled={busy || saving}>导入参考户型</button>
              <button onClick={() => planFile.current.click()} disabled={busy || saving}>导入户型</button>
              <button onClick={download} disabled={saving}>导出完整布局</button>
              <button onClick={() => setConfirmClear(true)} disabled={busy || saving || !layout.walls.length && !layout.placements.length}>清空户型</button>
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
            className={["plan-map", drawing && "editing", drawingTool && "drawing",
              (space || tool === "pan") && "panning"].filter(Boolean).join(" ")}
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
              if (furnitureEditing && event.dataTransfer.types.includes(templateTransfer) ||
                  drawing && event.dataTransfer.types.includes(shapeTransfer)) {
                event.preventDefault();
                event.dataTransfer.dropEffect = "copy";
              }
            }}
            onDrop={(event) => {
              if (!furnitureEditing || busy || changing.current) return;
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
            {rooms.map((entry, index) => {
              const active = activeRoom?.roomId === entry.roomId || focusedRoom === entry.roomId;
              const shape = active && draft ? draft.shape : entry;
              const { box } = shape;
              return (
                <g key={entry.roomId} data-outline={entry.roomId} data-focusable={onRoomFocus ? "" : undefined}
                  onClick={onRoomFocus && ((event) => {
                    event.stopPropagation();
                    onRoomFocus(entry.roomId);
                  })}
                  className={active ? "outline active" : "outline"} style={{ "--room-fill": roomColors[index % roomColors.length] }}>
                  <polygon points={shape.points.map(({ x, y }) => x + "," + y).join(" ")} />
                  {!samplePlan && <text className="room-label" x={(box.left + box.right) / 2} y={box.top + 2.1}>
                    {labelForRoom(entry.roomId)}
                  </text>}
                  {drawing && active && entry.wallIds.length === 4 && [
                    ["top", box.left, box.top, box.right, box.top],
                    ["right", box.right, box.top, box.right, box.bottom],
                    ["bottom", box.left, box.bottom, box.right, box.bottom],
                    ["left", box.left, box.top, box.left, box.bottom],
                  ].map(([edge, x1, y1, x2, y2]) => <line key={edge} data-edge={edge} x1={x1} y1={y1} x2={x2} y2={y2} />)}
                </g>
              );
            })}
            {mapItems.filter(({ artId, state }) => artId === "lamp" && state?.power).map(({ entry, position, state }) => {
              const { brightness, kelvin } = { ...planVisual("lamp").defaults, ...state };
              const id = "glow-" + entry.itemId.replace(":", "-");
              return <g key={entry.itemId} pointerEvents="none">
                <radialGradient id={id}>
                  <stop stopColor={lampGlowColor(kelvin)} stopOpacity={0.2 + brightness * 0.006} />
                  <stop offset="100%" stopColor={lampGlowColor(kelvin)} stopOpacity="0" />
                </radialGradient>
                <circle cx={position.x} cy={position.y} r={4.4 + brightness * 0.073} fill={`url(#${id})`} />
              </g>;
            })}
            {activeLayout.walls.filter((wall) => !wall.outlineOnly).map((wall) => {
              const belongs = rooms.some((entry) => entry.wallIds.includes(wall.id));
              return <line key={wall.id} data-wall={wall.id} x1={wall.x1} y1={wall.y1} x2={wall.x2} y2={wall.y2}
                className={wall.id === activeWall?.id || wallChain.includes(wall.id) ? "plan-wall active" : "plan-wall"}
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
              const half = (entry.width || (entry.type === "door" ? 4 : 4.5)) / 2;
              const depth = half * 2;
              const refLock = referenceItems.find((row) => row.openingId === entry.id && row.typeId === "smartLock");
              const lockId = anchoredLocks.has(entry.lockItemId) ? entry.lockItemId : "";
              const lockName = items.find((row) => row.itemId === lockId)?.name;
              const lockScale = (refLock?.iconScale ?? positions.get(lockId)?.iconScale ?? 100) / 100;
              const lockSelection = refLock ? "reference:" + refLock.id : lockId;
              const angle = Math.atan2(dy, dx) * 180 / Math.PI + (entry.side === -1 ? 180 : 0);
              return <g key={entry.id} data-opening={entry.id}
                className={activeOpening?.id === entry.id ? "plan-opening active" : "plan-opening"}
                transform={`translate(${wall.x1 + dx * entry.offset} ${wall.y1 + dy * entry.offset}) rotate(${angle})`}
                onClick={(event) => {
                  if (drawing && tool === "select" && !placing) {
                    event.stopPropagation();
                    pickGeometry("opening", entry.id);
                  } else if (!drawing && tool === "select" && !placing && entry.lockItemId) {
                    event.stopPropagation();
                    pickItem(entry.lockItemId);
                  }
                }}>
                <title>{entry.type === "door" ? "门" : "窗"}</title>
                <path className="opening-break" d={`M${-half} 0H${half}`} />
                {entry.type === "door" ? lockSelection ? (
                  <>
                    <path className="door-shape reference-door" d={`M${-half} 0H${half}`} />
                    <g data-reference-item={refLock?.id} data-item={lockId || undefined}
                      data-sample-icon={lockId ? "" : undefined} onClick={(event) => clickIcon(event, lockSelection)}>
                      <title>{refLock?.name ?? lockName ?? "门锁"}</title>
                      <rect x={half - 1.15} y={-0.4 * lockScale} width={0.8 * lockScale} height={0.8 * lockScale}
                        className={selected === lockSelection ? "reference-lock active" : "reference-lock"} />
                    </g>
                  </>
                ) : <>
                  <path className="door-shape" d={`M${-half} 0V${depth}`} />
                  <path className="door-shape door-swing" d={`M${half} 0A${depth} ${depth} 0 0 1 ${-half} ${depth}`} />
                </> : <>
                  <path className="window-shape" d={`M${-half} -.3H${half}M${-half} .3H${half}M0 -.3V.3`} />
                  <path className="window-middle" d={`M${-half} 0H${half}`} />
                </>}
              </g>;
            })}
            {mapItems.map(({ entry, position, artId, iconWidth, iconHeight, state, extentY }) => {
              return <g className={selected === entry.itemId ? "map-item is-selected" : "map-item"}
                data-reference-item={entry.isReference ? entry.id : undefined}
                data-item={!entry.isReference ? entry.itemId : undefined}
                data-sample-icon={samplePlan && (entry.isReference || sampleIds.has(entry.itemId) || entry.itemId.startsWith("reference-")) ? "" : undefined}
                key={entry.itemId} transform={`translate(${position.x} ${position.y})`}
                onClick={(event) => clickIcon(event, entry.itemId)}>
                <g transform={`rotate(${position.angle})`}>
                  <rect className="map-item-hit" x={-Math.max(2.5, iconWidth) / 2} y={-Math.max(2.5, iconHeight) / 2}
                    width={Math.max(2.5, iconWidth)} height={Math.max(2.5, iconHeight)} rx=".3"
                    fill="transparent" />
                  {artId && <PlanIcon typeId={artId} width={iconWidth} height={iconHeight} state={state} />}
                </g>
                <text x="0" y={extentY + 1.4} textAnchor="middle" fontSize="1.35">{entry.name}</text>
              </g>;
            })}
            {samplePlan && rooms.map((room) => {
              const shape = room.roomId === activeRoom?.roomId && draft ? draft.shape : room;
              const text = labelForRoom(room.roomId) + " · " + (shape.area * 0.04).toFixed(1) + " m²";
              const { x, y, halfWidth, halfHeight } = sampleLabel(shape, text, mapItems);
              return <g key={room.roomId} className="sample-room-label" pointerEvents="none">
                <rect x={x - halfWidth} y={y - halfHeight} width={halfWidth * 2} height={halfHeight * 2} rx=".45" />
                <text x={x} y={y} dominantBaseline="central">{text}</text>
              </g>;
            })}
            {start && <circle cx={start.x} cy={start.y} r=".65" fill="var(--accent)" />}
            {start && hover && <line className="wall-preview" x1={start.x} y1={start.y} x2={hover.x} y2={hover.y} />}
          </svg>
          {!editing && !layout.walls.length && !layout.placements.length && !preview && (
            <p className="floor-starter">{manage ? "点击「编辑户型」绘制户型" : "本屋还没有绘制户型"}</p>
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
          {placing && placement && <button type="button" onClick={cancelPlacement}>取消布放</button>}
          <output role="status">{saving ? "正在保存" : status}</output>
        </footer>
      </section>
      <aside className="inspector rail" aria-label="选中项">
        {preview || <>
          {drawing && activeRoom && <section>
            <h2>房间属性</h2>
            <div className="room-details">
              <h3>{labelForRoom(activeRoom.roomId)}</h3>
              <p>{(activeRoom.area * 0.04).toFixed(2)} 平方米</p>
              <div className="service-actions">
                <button type="button" onClick={removeGeometry}>移除绘制轮廓</button>
              </div>
            </div>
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
                  .map((entry) => <option key={entry.itemId} value={entry.itemId}>{itemLabel(entry)}</option>)}
              </select>
            </Field>}
            <div className="service-actions">
              {activeOpening.lockItemId && <button type="button" onClick={() => pickItem(activeOpening.lockItemId)}>查看门锁</button>}
              <button onClick={removeGeometry}>移除{activeOpening.type === "door" ? "门" : "窗"}</button>
            </div>
          </section>}
          {!activeRoom && !activeWall && !activeOpening && <section className="inspector-section">
            <h2>{item?.name || reference?.name || (drawing ? "户型属性" : "物品详情")}</h2>
            {drawing && !item && <p className="service-meta">在图中选择房间、墙体或门窗。</p>}
            <Field label={furnitureEditing ? "台账物品" : "户型中的物品"}>
              <select value={item || reference ? selected : ""} onChange={(event) => pickItem(event.target.value)}>
              <option value="">选择物品</option>
               {items.filter((entry) => furnitureEditing || onMap(entry.itemId))
                .map((entry) => <option key={entry.itemId} value={entry.itemId}>{itemLabel(entry)}</option>)}
              {referenceItems.length > 0 && <optgroup label="参考电器图标">
                {referenceItems.map((entry) => <option key={entry.id} value={"reference:" + entry.id}>{entry.name}</option>)}
              </optgroup>}
            </select></Field>
            {reference && <div className="map-item-summary">
              <p>参考图标 · {labelForRoom(reference.roomId)}</p>
              {furnitureEditing && <button type="button" disabled={saving} onClick={async () => {
                if (await save({ ...layout, referenceItems: referenceItems.filter((row) => row.id !== reference.id) }, "已移除参考图标")) pickItem("");
              }}>移除参考图标</button>}
            </div>}
            {item && <div className="map-item-summary">
              {item.note && <p className="ledger-note">{item.note}</p>}
              {itemType && <div className="preview-art"><Art model id={itemType.images[0]} /></div>}
              {furnitureEditing
                ? <p>{positions.has(item.itemId) ? "已布放" : "待布放"} · 坐标 ({item.x}, {item.y}) · 朝向 {item.angle}°</p>
                : <p>{labelForRoom(item.roomId)}</p>}
              {manage && item.deviceId && item.placed && !item.connected && <p className="service-meta">测试此电器：在「设备接入」点击「一键接入模拟电器」。</p>}
              {item.deviceId && <p>{connectionLabel(item)}
                {item.connected && device && !device.ready && " · " + (device.online ? "待核实" : "离线")}</p>}
            </div>}
            {furnitureEditing && item && !anchoredLocks.has(item.itemId) && <div className="service-actions">
              <button disabled={busy || saving} onClick={() => { setTool("select"); setMoveItem(!moveItem); map.current?.focus(); }}>
                {moveItem ? "取消布放" : item.placed ? "移动物品" : "布放物品"}
              </button>
              {positions.has(item.itemId) && <button disabled={busy || saving}
                onClick={() => save({ ...layout, placements: layout.placements.map((row) =>
                  row.itemId === item.itemId ? { ...row, angle: (row.angle + 45) % 360 } : row) }, "已旋转物品")}>旋转 45°</button>}
            </div>}
            {furnitureEditing && (positions.has(item?.itemId) || reference) && (
              <form className="icon-size-form" key={selected + ":" + (reference?.iconScale ?? positions.get(selected)?.iconScale ?? 100)}
                onSubmit={(event) => {
                  event.preventDefault();
                  const iconScale = Number(new FormData(event.currentTarget).get("iconScale"));
                  const next = reference ? { referenceItems: referenceItems.map((row) =>
                    row.id === reference.id ? { ...row, iconScale } : row) } : { placements: layout.placements.map((row) =>
                    row.itemId === selected ? { ...row, iconScale } : row) };
                  save({ ...layout, ...next }, "已调整图标大小");
                }}>
                <Field label="图标大小（%）">
                  <input name="iconScale" type="number" min="50" max="200" step="1" required
                    defaultValue={reference?.iconScale ?? positions.get(selected)?.iconScale ?? 100} />
                </Field>
                <button disabled={busy || saving}>应用大小</button>
              </form>
            )}
            {furnitureEditing && item?.deviceId && !item.connected && !device?.mapping && renderIdentification?.(item)}
            {!editing && device && <Control key={device.deviceId} device={device} house={house} registry={registry} hideId />}
          </section>}
        </>}
      </aside>
      {naming && <Dialog title="编辑房间名称" close={() => setNaming(null)}>
        <form className="editor" onSubmit={saveRoomName}>
          <Field label="房间名称"><input name="name" data-dialog-focus maxLength={24} required defaultValue={naming.name} /></Field>
          <ErrorNotice error={error} />
          <footer>
            <button type="button" onClick={() => setNaming(null)}>取消</button>
            <button className="primary" disabled={saving}>保存名称</button>
          </footer>
        </form>
      </Dialog>}
      {chooseExistingRoom && <Dialog title="补画已有房间" close={() => setChooseExistingRoom(false)}>
        <div className="editor">
          <p>选择台账中的房间后，拖入房间形状或沿墙围出轮廓。</p>
          <ul className="room-choice-list">
            {roomChoices.map((entry) => <li key={entry.roomId}>
              <button type="button" onClick={() => {
                setRoom(entry.roomId);
                pickGeometry("", "");
                setChooseExistingRoom(false);
              }}>{entry.name}</button>
            </li>)}
          </ul>
          <footer><button type="button" onClick={() => {
            setRoom("");
            pickGeometry("", "");
            setChooseExistingRoom(false);
          }}>用新房间</button></footer>
        </div>
      </Dialog>}
      {confirmClear && <Dialog title="清空户型" close={() => setConfirmClear(false)}>
        <div className="editor">
          <p>将移除图纸上的墙体和门窗，并把已布放物品收回台账。这次操作可在当前编辑页撤销。</p>
          <footer><button onClick={() => setConfirmClear(false)}>取消</button>
            <button className="danger" disabled={saving} onClick={async () => {
              if (await save({ ...layout, walls: [], openings: [], placements: [], roomOutlines: [],
                ...(layout.referenceItems && { referenceItems: [] }) }, "已清空户型")) {
                pickGeometry("", "");
                setConfirmClear(false);
              }
            }}>确认清空</button></footer>
        </div>
      </Dialog>}
      {confirmReference && <Dialog title="导入参考户型" close={() => setConfirmReference(false)}>
        <div className="editor">
          {!referenceError && !referencePreview && <p role="status">正在预览参考户型</p>}
          {referencePreview && <ReferenceOptions preview={referencePreview.data} choices={referenceChoices}
            change={setReferenceChoices} rooms={layout.rooms} placements={layout.placements} />}
          {referencePreview?.data.simulator && <label className="scene-check">
            <input type="checkbox" checked={simulateImport} onChange={(e) => setSimulateImport(e.target.checked)} />
            同时接入模拟电器（自动同步状态，保留已有设备关联）
          </label>}
          <ErrorNotice error={referenceError} />
          <footer>
            <button onClick={() => setConfirmReference(false)}>取消</button>
            {referenceError ? <button className="primary" disabled={saving}
              onClick={() => setReferenceReload((value) => value + 1)}>重新读取预览</button> :
              <button className="primary" disabled={busy || saving || !referencePreview || importBlocked}
                onClick={importReference}>确认导入</button>}
          </footer>
        </div>
      </Dialog>}
    </>
  );
}
