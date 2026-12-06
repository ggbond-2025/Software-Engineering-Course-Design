import React, { useEffect, useState } from "react";
import { api } from "../api/client";
import { ErrorNotice, Field } from "./ui";

const metrics = [
  ["temperature", "室温", "℃"],
  ["humidity", "相对湿度", "%"],
  ["lux", "照度", "lx"],
];

export function RoomEnvironment({ info, devices, focusedRoom, onRoomFocus }) {
  const house = info.houseId;
  const roomId = info.rooms.some((room) => room.roomId === focusedRoom) ? focusedRoom : info.rooms[0]?.roomId;
  const [reading, setReading] = useState(null);
  const [action, setAction] = useState("on");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [revision, refresh] = useState(0);
  const local = devices.filter((entry) => entry.roomId === roomId && entry.enabled !== false);
  const targets = local.filter((entry) => action === "climate" ? entry.capabilities.acMode : entry.capabilities.power);
  useEffect(() => {
    if (!roomId) return;
    let active = true;
    setReading(null);
    function load() {
      api("house/rooms/" + encodeURIComponent(roomId) + "/environment", { house })
        .then((result) => { if (active) setReading(result); })
        .catch((failure) => { if (active) setError(failure.message); });
    }
    load();
    const timer = setInterval(load, 1800);
    return () => { active = false; clearInterval(timer); };
  }, [house, roomId, revision]);

  async function update(task, message) {
    if (saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await task();
      setNotice(message);
      refresh((value) => value + 1);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setSaving(false);
    }
  }

  function save(event) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget));
    const step = { deviceId: form.target, delay: 0 };
    if (action === "climate") step.climate = { season: form.season };
    else step.values = { power: action === "on" };
    update(() => api("scenes", {
      house, method: "POST", body: {
        name: form.name, actions: [step],
        trigger: { deviceId: form.sensor, metric: form.metric, above: Number(form.threshold) },
      },
    }), "已保存环境策略");
  }

  return (
    <div className="access-page equipment equipment-embedded">
      <header className="service-title"><h1>环境策略</h1></header>
      <ErrorNotice error={error} />
      {notice && <p role="status" className="notice">{notice}</p>}
      {roomId ? <>
        <section className="service-card">
          <h2>规则与读数</h2>
          <Field label="房间"><select aria-label="房间" value={roomId} onChange={(event) => onRoomFocus(event.target.value)}>
            {info.rooms.map((room) => <option key={room.roomId} value={room.roomId}>{room.name}</option>)}
          </select></Field>
          <dl className="reading-grid">{metrics.map(([key, label, unit]) => (
            <div key={key}><dt>{label}</dt><dd>{reading?.readings[key] == null ? "暂无" : reading.readings[key] + " " + unit}</dd></div>
          ))}</dl>
          {reading?.policies.map((rule) => <div className="device-row" key={rule.id}>
            <strong>{rule.name}</strong>
            <p className="service-meta">{metrics.find(([key]) => key === rule.metric)?.[1]}高于 {rule.threshold}</p>
            <button disabled={saving} onClick={() => update(
              () => api("scenes/" + rule.id + "/trigger", { house, method: "DELETE" }), "已停止自动触发",
            )}>停止自动触发</button>
          </div>)}
        </section>
        <section className="service-card">
          <h2>新增策略</h2>
          {local.length ? (
            <form key={roomId} onSubmit={save}>
              <Field label="策略名称"><input name="name" required /></Field>
              <Field label="读数来源"><select name="sensor">{local.map((entry) =>
                <option key={entry.deviceId} value={entry.deviceId}>{entry.name}</option>)}</select></Field>
              <Field label="触发条件"><select name="metric">
                <option value="temperature">室温高于（℃）</option>
                <option value="humidity">相对湿度高于（%）</option>
              </select></Field>
              <Field label="触发阈值"><input name="threshold" type="number" step="any" required /></Field>
              <Field label="执行动作"><select value={action} onChange={(event) => setAction(event.target.value)}>
                <option value="on">开启电源</option><option value="off">关闭电源</option>
                <option value="climate">按季节智能调温</option>
              </select></Field>
              <Field label="目标设备"><select name="target" key={action} required>{targets.map((entry) =>
                <option key={entry.deviceId} value={entry.deviceId}>{entry.name}</option>)}</select></Field>
              {action === "climate" && <Field label="季节"><select name="season" defaultValue="summer">
                <option value="spring">春季</option><option value="summer">夏季</option>
                <option value="autumn">秋季</option><option value="winter">冬季</option>
              </select></Field>}
              <button className="primary" disabled={saving || !targets.length}>保存环境策略</button>
            </form>
          ) : <p>先将已登记设备分配到所选房间。</p>}
        </section>
      </> : <p>先在户型与门窗中创建房间。</p>}
    </div>
  );
}
