import React, { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { ErrorNotice, Field } from "./ui";
import { observeVisible } from "../stores/useDevices";
import { candidateLabel, eligibleDevice, unavailableDeviceReason } from "./deviceEligibility";
import { mismatchMessage } from "./deviceFeedback";

import { Fan, LampDesk, Thermometer } from "lucide-react";
import { SpatialMap, useReferenceDevices } from "./SpatialMap";
import { Example, Examples } from "./Examples";

const metrics = [
  ["temperature", "室温", "℃"],
  ["outdoor", "室外温度", "℃"],
  ["humidity", "相对湿度", "%"],
  ["lux", "照度", "lx"],
];

function writable(device, keys) {
  return keys.every((key) => device.capabilities[key]?.access === "readWrite");
}

const ruleGroups = [
  ["lights", "低光补光", (device) => writable(device, ["power", "brightness"])],
  ["climate", "温控与除湿", (device) => writable(device, ["power", "acMode", "roomTemperature"])],
  ["fans", "高湿排风", (device) => device.icon === "exhaustFan" && writable(device, ["power"])],
];
const limits = [
  ["luxBelow", "低于照度（lx）", 0, 200000],
  ["brightness", "亮度下限（%）", 1, 100],
  ["humidityAbove", "高于湿度（%）", 0, 100],
  ["vacantSeconds", "持续无人（秒）", 1, 86400],
  ["takeoverSeconds", "手动接管（秒）", 0, 86400],
  ["sampleSeconds", "读数有效期（秒）", 1, 86400],
];
const occupations = { present: "有人", vacant: "无人", unknown: "未知" };

const examples = [
  { title: "书房补光", icon: LampDesk, slot: "study-light", group: "lights",
    settings: { luxBelow: 120, brightness: 80 }, detail: "有人且照度低于 120 lx，补光至至少 80%" },
  { title: "浴后排风", icon: Fan, slot: "bath-fan", group: "fans",
    settings: { humidityAbove: 75 }, detail: "相对湿度高于 75%，开启排风扇" },
  { title: "夏季温控", icon: Thermometer, slot: "living-ac", group: "climate",
    settings: { season: "summer", fixedTarget: null, humidityAbove: 80 }, detail: "有人时自动调温，湿度高于 80% 优先除湿" },
];

function RoomRules({ initial, devices, choices, roomId, save, saving, example, cancel }) {
  const preview = useRef(null);
  useEffect(() => {
    if (example) preview.current?.scrollIntoView({ block: "center" });
  }, [example]);
  const [selected, setSelected] = useState(() => Object.fromEntries(ruleGroups.map(([key]) => [key, initial[key]])));

  function toggle(key, deviceId, checked) {
    setSelected({ ...selected, [key]: checked ? [...selected[key], deviceId] : selected[key].filter((id) => id !== deviceId) });
  }

  function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const output = {};
    for (const [key] of ruleGroups) output[key] = selected[key];
    for (const [key] of limits) output[key] = Number(form.get(key));
    output.season = form.get("season");
    output.fixedTarget = form.get("fixedTarget") === "" ? null : Number(form.get("fixedTarget"));
    save(output);
  }
  return <form className="room-rules" onSubmit={submit}>
    {example && <div className="example-preview" ref={preview}>
      <strong>{example.title} · {example.device.name}</strong>
      <p>已预填，保存后作用于本房间勾选的设备。{example.detail}。</p>
      <button type="button" onClick={cancel} disabled={saving}>取消预览</button>
    </div>}
    {ruleGroups.map(([key, label, valid]) => {
      const eligible = choices.filter(valid);
      const unavailable = selected[key].filter((id) => !eligible.some((device) => device.deviceId === id));
      return <fieldset key={key}>
        <legend>{label}</legend>
        {eligible.map((device) => <label className="scene-check" key={device.deviceId}>
          <input type="checkbox" name={key} value={device.deviceId} checked={selected[key].includes(device.deviceId)}
            onChange={(event) => toggle(key, device.deviceId, event.target.checked)} />
          {candidateLabel(device)}
        </label>)}
        {unavailable.map((id) => {
          const device = devices.find((entry) => entry.deviceId === id);
          return <label className="scene-check service-meta" key={id}>
            <input type="checkbox" name={key} value={id} checked onChange={() => toggle(key, id, false)} />
            {device?.name ?? "原设备"}（{unavailableDeviceReason(device, roomId)}，取消勾选可移除）
          </label>;
        })}
        {!eligible.length && !unavailable.length && <p className="service-meta">本房间暂无已布放、已接入的对应设备</p>}
      </fieldset>;
    })}
    <div className="form-grid">
      {limits.map(([key, label, min, max]) => <Field key={key} label={label}>
        <input type="number" name={key} min={min} max={max} step="any" required defaultValue={initial[key]} />
      </Field>)}
      <Field label="房间规则季节"><select name="season" defaultValue={initial.season}>
        <option value="spring">春季</option><option value="summer">夏季</option>
        <option value="autumn">秋季</option><option value="winter">冬季</option>
      </select></Field>
      <Field label="固定目标（℃，留空自动计算）">
        <input type="number" name="fixedTarget" step="any" defaultValue={initial.fixedTarget ?? ""} />
      </Field>
    </div>
    <button className="primary" disabled={saving}>保存房间规则</button>
  </form>;
}

export function RoomEnvironment({ info, devices, rooms = info.rooms, focusedRoom, onRoomFocus, registry }) {
  const house = info.houseId;
  const roomId = rooms.some((room) => room.roomId === focusedRoom) ? focusedRoom : rooms[0]?.roomId;
  const slots = useReferenceDevices();
  const [preview, setPreview] = useState(null);
  const [loaded, setLoaded] = useState(null);
  const reading = loaded?.roomId === roomId ? loaded : null;
  const example = preview?.device.roomId === roomId ? preview : null;
  function focus(id) {
    setPreview(null);
    onRoomFocus(id);
  }
  const [action, setAction] = useState("on");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const [revision, refresh] = useState(0);
  const [overview, setOverview] = useState({});
  useEffect(()=>{
    let active = true;
    const stop = observeVisible(async ()=>{
      try {
        const readings = await api("house/environment-map", {house});
        if(active) setOverview({readings});
      } catch(e) { if(active) setOverview({error:e.message}); }
    },10000);
    return ()=>{ active=false; stop(); };
  },[house,revision]);
  const roomDevices = devices.filter((entry) => entry.roomId === roomId);
  const local = roomDevices.filter((entry) => eligibleDevice(entry) && entry.enabled);
  const targets = local.filter((entry) => writable(entry, action === "climate" ? ["power", "acMode", "roomTemperature"] : ["power"]));
  useEffect(() => {
    if (!roomId) return;
    let active = true;
    setLoaded(null);
    function load() {
      return api("house/rooms/" + encodeURIComponent(roomId) + "/environment", { house })
        .then((result) => { if (active) setLoaded({ ...result, roomId }); })
        .catch((failure) => { if (active) setError(failure.message); });
    }
    const stop = observeVisible(load, 1800);
    return () => { active = false; stop(); };
  }, [house, roomId, revision]);

  async function update(task, message) {
    if (saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await task();
      setNotice(message);
      setPreview(null);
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
        trigger: { deviceId: form.sensor, metric: form.metric, above: Number(form.threshold), roomId },
      },
    }), "已保存环境策略");
  }

  return (
    <div className="access-page equipment equipment-embedded">
      <header className="service-title"><h1>环境策略</h1></header>
      <ErrorNotice error={error} />
      {notice && <p role="status" className="notice">{notice}</p>}
      {roomId && <Examples title="策略示例" hint="选择示例后可修改房间规则，保存后生效">
        {examples.map(item => {
          const device = slots[item.slot];
          const valid = ruleGroups.find(([key]) => key === item.group)[2];
          const available = device && valid(device) && rooms.some(room => room.roomId === device.roomId);
          return <Example key={item.slot} icon={item.icon} title={item.title} action="预览规则"
            detail={available ? `${device.name} · ${item.detail}` : "请先接入参考户型中的对应设备"}
            disabled={saving || !available} onClick={() => {
              setNotice("");
              setError("");
              onRoomFocus(device.roomId);
              setPreview({ ...item, device });
            }} />;
        })}
      </Examples>}
      {roomId ? <>
        <section className="service-card">
          <ErrorNotice error={overview.error}/>
          {overview.readings && <SpatialMap title="各房间环境" roomMode focus={roomId} onPick={row=>focus(row.id)} entries={rooms.map(r=>{
            const values = (r.roomId===roomId && reading ? reading.readings : overview.readings[r.roomId]) || {};
            const text = metrics.filter(([k])=>values[k]!=null).map(([k,label,unit])=>label+' '+values[k]+unit).join(' · ');
            return {id:r.roomId,roomId:r.roomId,name:r.name,text:text || '暂无读数'};
          })}/>}
          <h2>规则与读数</h2>
          <Field label="房间"><select aria-label="房间" value={roomId} onChange={(event) => focus(event.target.value)}>
            {rooms.map((room) => <option key={room.roomId} value={room.roomId}>{room.name}</option>)}
          </select></Field>
          <dl className="reading-grid">{metrics.map(([key, label, unit]) => (
            <div key={key}><dt>{label}</dt><dd>{reading?.readings[key] == null ? "暂无" : reading.readings[key] + " " + unit}</dd>
              {reading?.sampleTimes?.[key] && <small>{new Date(reading.sampleTimes[key] * 1000).toLocaleTimeString()}</small>}</div>
          ))}<div><dt>房间占用</dt><dd>{occupations[reading?.readings.occupancy] ?? "未知"}</dd></div></dl>
          {reading?.policies.map((rule) => <div className="device-row" key={rule.id}>
            <strong>{rule.name}</strong>
            <p className="service-meta">{metrics.find(([key]) => key === rule.metric)?.[1]}{rule.direction === "below" ? "低于" : "高于"} {rule.threshold}</p>
            {rule.issue && <p className="service-meta">{rule.issue}</p>}
            <button disabled={saving} onClick={() => update(
              () => api("scenes/" + rule.id + "/trigger", { house, method: "DELETE" }), "已停止自动触发",
            )}>停止自动触发</button>
          </div>)}
        </section>
        {reading?.rules && <section className="service-card">
          <h2>房间自适应</h2>
          <RoomRules key={roomId + "/" + (example?.slot ?? "")} example={example} cancel={() => setPreview(null)}
            initial={example ? { ...reading.rules, ...example.settings,
              [example.group]: [...new Set([...reading.rules[example.group], example.device.deviceId])] } : reading.rules}
            devices={devices} choices={local} roomId={roomId} saving={saving}
            save={(body) => update(() => api("house/rooms/" + encodeURIComponent(roomId) + "/environment",
              { house, method: "PUT", body }), "已保存房间规则")} />
          <details className="equipment-disclosure">
            <summary>查看规则判断与回报</summary>
            {reading.decisions.length ? <ul>{reading.decisions.map((decision, index) => <li key={decision.at + "/" + index}>
              {new Date(decision.at * 1000).toLocaleString()} · {roomDevices.find((d) => d.deviceId === decision.deviceId)?.name ?? decision.deviceId}
              {" · "}{decision.reason}
              {decision.status && " · " + (decision.status === "mismatch"
                ? mismatchMessage(decision.context.changes, decision.confirmedValues, registry)
                : { ok: "已确认", failed: "设备拒绝", timeout: "超时未确认", denied: "已拦截" }[decision.status] ?? "等待回报")}
            </li>)}</ul> : <p>暂无规则判断记录</p>}
          </details>
        </section>}
        <section className="service-card">
          <h2>新增策略</h2>
          {local.length ? (
            <form key={roomId} onSubmit={save}>
              <Field label="策略名称"><input name="name" required /></Field>
              <Field label="读数来源"><select name="sensor" required>{local.map((entry) =>
                <option key={entry.deviceId} value={entry.deviceId}>{candidateLabel(entry)}</option>)}</select></Field>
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
                <option key={entry.deviceId} value={entry.deviceId}>{candidateLabel(entry)}</option>)}</select></Field>
              {action === "climate" && <Field label="季节"><select name="season" defaultValue="summer">
                <option value="spring">春季</option><option value="summer">夏季</option>
                <option value="autumn">秋季</option><option value="winter">冬季</option>
              </select></Field>}
              <button className="primary" disabled={saving || !targets.length}>保存环境策略</button>
            </form>
          ) : <p>请选择有已布放、已接入且启用设备的房间。</p>}
        </section>
      </> : <p>先在户型与门窗中创建房间。</p>}
    </div>
  );
}
