import React, { useEffect, useState } from "react";
import { api, ErrorNotice, Field } from "./ui";
import { Control } from "./Devices";

export function HouseLayout({ info, devices, onChange }) {
  const house = info.houseId,
    manage = info.role === "admin",
    path = "houses/" + house + "/layout";
  const [layout, setLayout] = useState(null),
    [items, setItems] = useState([]),
    [error, setError] = useState("");
  const [selected, setSelected] = useState(""),
    [mode, setMode] = useState("select"),
    [start, setStart] = useState(null),
    [room, setRoom] = useState("");
  const [wall, setWall] = useState(""),
    [lock, setLock] = useState(""),
    [revision, reload] = useState(0);
  useEffect(() => {
    let active = true;
    Promise.all([api(path, { house }), api("furniture", { house })])
      .then(([l, r]) => {
        if (active) {
          setLayout(l);
          setItems(r.items);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [house, revision]);
  async function save(next) {
    try {
      setLayout(await api(path, { house, method: "PUT", body: next }));
      reload((n) => n + 1);
      onChange();
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }
  if (!layout) return <p>{error || "正在读用户型"}</p>;
  const item = items.find((i) => i.itemId === selected),
    device = devices.find((d) => d.itemId === selected);
  const extentX = Math.max(
    60,
    ...items.map((i) => i.x + 5),
    ...layout.walls.map((w) => Math.max(w.x1, w.x2) + 5),
  );
  const extentY = Math.max(
    36,
    ...items.map((i) => i.y + 5),
    ...layout.walls.map((w) => Math.max(w.y1, w.y2) + 5),
  );
  function clickMap(e) {
    if (!manage || mode === "select") return;
    const point = new DOMPoint(e.clientX, e.clientY).matrixTransform(
      e.currentTarget.getScreenCTM().inverse(),
    );
    const x = Math.max(0, Math.round(point.x)),
      y = Math.max(0, Math.round(point.y));
    if (mode === "wall") {
      if (!start) {
        setStart({ x, y });
        return;
      }
      if (x === start.x && y === start.y) return;
      save({
        ...layout,
        walls: [
          ...layout.walls,
          { id: crypto.randomUUID(), x1: start.x, y1: start.y, x2: x, y2: y },
        ],
      });
      setStart(null);
    } else if (item) {
      const placement = {
        itemId: selected,
        x,
        y,
        angle: item.angle,
        roomId: room || null,
      };
      save({
        ...layout,
        placements: [
          ...layout.placements.filter((p) => p.itemId !== selected),
          placement,
        ],
      });
    }
  }
  async function exchange(file) {
    try {
      const data = JSON.parse(await file.text());
      await api(path + "/import", { house, method: "POST", body: data });
      reload((n) => n + 1);
      onChange();
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }
  async function download() {
    try {
      const data = await api(path + "/export", { house }),
        url = URL.createObjectURL(
          new Blob([JSON.stringify(data, null, 2)], {
            type: "application/json",
          }),
        );
      const a = document.createElement("a");
      a.href = url;
      a.download = "住宅布局.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 500);
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <div className="access-page equipment">
      <h1>房屋户型</h1>
      <ErrorNotice error={error} />
      <p>左上角为原点，向右为 X，向下为 Y。每格 0.20 米，粗线间距 1 米。</p>
      {manage && (
        <section>
          <label>
            操作{" "}
            <select
              value={mode}
              onChange={(e) => {
                setMode(e.target.value);
                setStart(null);
              }}
            >
              <option value="select">选择物品</option>
              <option value="wall">逐段画墙</option>
              <option value="place">布放所选物品</option>
            </select>
          </label>
          <label>
            房间{" "}
            <select value={room} onChange={(e) => setRoom(e.target.value)}>
              <option value="">未分房</option>
              {info.rooms.map((r) => (
                <option key={r.roomId} value={r.roomId}>
                  {r.name}
                </option>
              ))}
            </select>
          </label>
          {mode === "wall" && <p>{start ? "点击墙段终点" : "点击墙段起点"}</p>}
          {mode === "place" && <p>选择已有台账物品，再点击图上的布放位置。</p>}
        </section>
      )}
      <svg
        aria-label="本屋二维户型"
        className="plan-map"
        viewBox={`-2 -2 ${extentX + 4} ${extentY + 4}`}
        onClick={clickMap}
      >
        <defs>
          <pattern id="grid-cell" width="1" height="1" patternUnits="userSpaceOnUse">
            <path d="M 1 0 H 0 V 1" fill="none" stroke="#bcc9bf" strokeWidth=".06" />
          </pattern>
          <pattern id="grid-metre" width="5" height="5" patternUnits="userSpaceOnUse">
            <rect width="5" height="5" fill="url(#grid-cell)" />
            <path d="M 5 0 H 0 V 5" fill="none" stroke="#8d9c90" strokeWidth=".12" />
          </pattern>
        </defs>
        <rect width={extentX} height={extentY} fill="url(#grid-metre)" />
        {layout.walls.map((w) => (
          <line
            key={w.id}
            x1={w.x1}
            y1={w.y1}
            x2={w.x2}
            y2={w.y2}
            stroke="#54685c"
            strokeWidth=".42"
          />
        ))}
        {layout.openings.map((o) => {
          const w = layout.walls.find((w) => w.id === o.wallId);
          if (!w) return null;
          return (
            <circle
              key={o.id}
              cx={w.x1 + (w.x2 - w.x1) * o.offset}
              cy={w.y1 + (w.y2 - w.y1) * o.offset}
              r=".8"
              fill={o.type === "door" ? "#bf8249" : "#66a1b2"}
            >
              <title>{o.type === "door" ? "门" : "窗"}</title>
            </circle>
          );
        })}
        {items
          .filter((i) => i.placed)
          .map((i) => {
            const d = devices.find((d) => d.itemId === i.itemId);
            return (
              <g
                key={i.itemId}
                transform={`translate(${i.x} ${i.y})`}
                onClick={(e) => {
                  if (mode === "select") {
                    e.stopPropagation();
                    setSelected(i.itemId);
                  }
                }}
              >
                <circle
                  r="1.3"
                  fill={d?.values?.power ? "#c58625" : "#536e5f"}
                />
                <text x="1.6" y=".6" fontSize="1.55">
                  {i.name}
                </text>
              </g>
            );
          })}
        {start && <circle cx={start.x} cy={start.y} r=".65" fill="#b06730" />}
      </svg>
      <section>
        <Field label="台账物品">
          <select
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
          >
            <option value="">选择物品</option>
            {items.map((i) => (
              <option key={i.itemId} value={i.itemId}>
                {i.name}
              </option>
            ))}
          </select>
        </Field>
        {item && (
          <p>
            {item.name} · {item.placed ? "已布放" : "待布放"} · {item.angle}°
          </p>
        )}
        {manage && item?.placed && (
          <button
            onClick={() =>
              save({
                ...layout,
                placements: [
                  ...layout.placements.filter((p) => p.itemId !== selected),
                  {
                    itemId: selected,
                    x: item.x,
                    y: item.y,
                    roomId: item.roomId,
                    angle: (item.angle + 45) % 360,
                  },
                ],
              })
            }
          >
            旋转 45°
          </button>
        )}
        {device && (
          <Control key={device.deviceId} device={device} house={house} />
        )}
      </section>
      {manage && (
        <section>
          <h2>门窗与逐门配锁</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const v = Object.fromEntries(new FormData(e.currentTarget));
              save({
                ...layout,
                openings: [
                  ...layout.openings,
                  {
                    id: crypto.randomUUID(),
                    wallId: wall,
                    type: v.type,
                    offset: Number(v.offset),
                    ...(lock ? { lockItemId: lock } : {}),
                  },
                ],
              });
            }}
          >
            <Field label="所在墙段">
              <select
                required
                value={wall}
                onChange={(e) => setWall(e.target.value)}
              >
                <option value="">选择墙段</option>
                {layout.walls.map((w, i) => (
                  <option key={w.id} value={w.id}>
                    墙段 {i + 1}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="门窗类型">
              <select name="type">
                <option value="door">门</option>
                <option value="window">窗</option>
              </select>
            </Field>
            <Field label="沿墙位置">
              <input
                name="offset"
                type="number"
                min="0"
                max="1"
                step=".01"
                defaultValue=".5"
              />
            </Field>
            <Field label="绑定门锁">
              <select value={lock} onChange={(e) => setLock(e.target.value)}>
                <option value="">无</option>
                {devices
                  .filter((d) => d.capabilities.locked)
                  .map((d) => (
                    <option key={d.itemId} value={d.itemId}>
                      {d.name}
                    </option>
                  ))}
              </select>
            </Field>
            <button>保存门窗</button>
          </form>
        </section>
      )}
      {manage && (
        <section>
          <button onClick={download}>导出完整布局</button>
          <p>在模板兼容的空白房屋导入。文件会恢复房间、墙、门窗、门锁关联和物品位置。</p>
          <Field label="导入完整布局">
            <input
              type="file"
              accept=".json"
              onChange={(e) => {
                if (e.target.files[0]) exchange(e.target.files[0]);
                e.target.value = "";
              }}
            />
          </Field>
        </section>
      )}
    </div>
  );
}
