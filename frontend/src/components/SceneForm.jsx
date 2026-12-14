import React, { useRef, useState } from "react";
import { SpatialMap } from "./SpatialMap";
import { Dialog, ErrorNotice, Field } from "./ui";
import { candidateLabel, eligibleDevice, unavailableDeviceReason } from "./deviceEligibility";

const seasons = [["spring", "春季"], ["summer", "夏季"], ["autumn", "秋季"], ["winter", "冬季"]];
const presets = {
  放学回家: [{ values: { power: true }, light: true }, { values: { power: true }, light: true }],
  家长回家: [{ values: { power: true }, light: true }, { climate: { season: "summer" } }],
  个人离家: [{ values: { power: false }, onlyIfVacant: true, light: true },
    { values: { power: false }, onlyIfVacant: true, light: true }],
  全家离家: [{ values: { locked: true } }],
  儿童睡眠: [{ values: { curtain: 0, sheer: 0 } }, { values: { power: true, brightness: 20 }, light: true }],
  主卧睡眠: [{ values: { curtain: 0, sheer: 0 } }, { values: { power: true, brightness: 20 }, light: true }],
};

function localDateTime(timestamp) {
  if (!timestamp) return "";
  const date = new Date(timestamp * 1000);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

function writable(device) {
  return Object.entries(device?.capabilities ?? {}).filter(([, capability]) => capability.access === "readWrite");
}

function supportsClimate(device) {
  return Boolean(device?.roomId && ["power", "acMode", "roomTemperature"].every(
    (key) => device.capabilities[key]?.access === "readWrite"));
}

function supportsVacancy(device) {
  return Boolean(device?.roomId && ["lamp", "readingLamp", "floorLamp", "night"].includes(device.icon));
}

function settingDefault(capability) {
  if (capability.valueType === "boolean") return true;
  if (capability.valueType === "enum") return capability.options[0];
  return capability.min ?? 0;
}

function ActionValue({ label, capability, value, change }) {
  if (capability.valueType === "boolean") {
    return <select aria-label={label} value={String(value)} onChange={(event) => change(event.target.value === "true")}>
      <option value="true">开启</option><option value="false">关闭</option>
    </select>;
  }
  if (capability.valueType === "enum") {
    return <select aria-label={label} value={value} onChange={(event) => change(event.target.value)}>
      {capability.options.map((option) => <option key={option}>{option}</option>)}
    </select>;
  }
  return <input aria-label={label} type="number" required step="any" min={capability.min} max={capability.max}
    value={value} onChange={(event) => change(event.target.value)} />;
}

export function SceneForm({ scene, devices, rooms = [], registry, save, close }) {
  const [name, setName] = useState(scene.name ?? "");
  const [actions, setActions] = useState(scene.actions ?? [{ deviceId: "", values: {}, delay: 0 }]);
  const [slot, setSlot] = useState(0);
  const keys = useRef(actions.map((_, index) => index));
  const nextKey = useRef(actions.length);
  const [triggerDevice, setTriggerDevice] = useState(scene.trigger?.deviceId ?? "");
  const [direction, setDirection] = useState(scene.trigger && "below" in scene.trigger ? "below" : "above");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const [error, setError] = useState("");
  const policyRoom = scene.trigger?.roomId ?? null;
  const local = devices.filter((device) => eligibleDevice(device) && device.enabled &&
    (policyRoom === null || device.roomId === policyRoom));
  const sensors = local.filter((device) => device.roomId);
  const controllable = local.filter((device) => writable(device).length > 0);

  function applyPreset(selected) {
    if (!selected) return;
    const plan = presets[selected].map((action) => ({ ...action, deviceId: "", delay: 0 }));
    keys.current = plan.map(() => nextKey.current++);
    setSlot(0);
    setName(selected);
    setActions(plan);
  }

  function suitableDevices(action) {
    return controllable.filter((device) => {
      if (action.light && device.capabilities.brightness?.access !== "readWrite") return false;
      if (action.onlyIfVacant && !supportsVacancy(device)) return false;
      if (action.climate) return supportsClimate(device);
      return Object.keys(action.values ?? {}).every((key) => device.capabilities[key]?.access === "readWrite");
    });
  }

  function revise(index, action) {
    setActions(actions.map((current, position) => position === index ? action : current));
  }
  function selectDevice(index, id) {
    const current = actions[index];
    if (current.light || current.climate || Object.keys(current.values ?? {}).length) {
      revise(index, { ...current, deviceId: id });
      return;
    }
    const device = controllable.find((entry) => entry.deviceId === id);
    const first = writable(device)[0];
    revise(index, { deviceId: id, delay: actions[index].delay, values: first ? { [first[0]]: settingDefault(first[1]) } : {} });
  }
  function selectClimate(index, selected) {
    const action = actions[index];
    if (selected) {
      revise(index, { deviceId: action.deviceId, delay: action.delay, climate: { season: "summer" } });
    } else {
      const first = writable(controllable.find((entry) => entry.deviceId === action.deviceId))[0];
      revise(index, { deviceId: action.deviceId, delay: action.delay, values: first ? { [first[0]]: settingDefault(first[1]) } : {} });
    }
  }
  const pickIndex = Math.min(slot, actions.length - 1);
  const candidates = suitableDevices(actions[pickIndex]).map(device => {
    const positions = actions.flatMap((a,i)=>a.deviceId===device.deviceId ? [i+1] : []);
    return { id: device.deviceId, deviceId: device.deviceId, name: device.name,
      text: positions.length ? '动作 ' + positions.join('、') : '选为动作 ' + (pickIndex+1) };
  });
  function addAction() {
    setSlot(actions.length);
    keys.current.push(nextKey.current++);
    setActions([...actions, { deviceId: "", delay: 0, values: {} }]);
  }
  function removeAction(index) {
    keys.current.splice(index, 1);
    setSlot(current => current > index ? current - 1 : Math.min(current, actions.length - 2));
    setActions(actions.filter((_, position) => index !== position));
  }
  function changeValue(index, key, value) {
    const action = actions[index];
    const values = { ...action.values };
    if (value === undefined) delete values[key];
    else values[key] = value;
    revise(index, { ...action, values, onlyIfVacant: action.onlyIfVacant && Object.keys(values).length === 1 && values.power === false });
  }
  function changeClimate(index, key, value) {
    const action = actions[index];
    const climate = { ...action.climate, [key]: value };
    if (value === "") delete climate[key];
    revise(index, { ...action, climate });
  }
  function deviceOptions(choices, current) {
    const configured = devices.find((device) => device.deviceId === current);
    return <>
      {current && !choices.some((device) => device.deviceId === current) && <option value={current} disabled>
        {configured?.name ?? "原设备"}（{unavailableDeviceReason(configured, policyRoom)}）
      </option>}
      {choices.map((device) => <option key={device.deviceId} value={device.deviceId}>{candidateLabel(device, rooms)}</option>)}
    </>;
  }
  async function submit(event) {
    event.preventDefault();
    if (saving.current) return;
    setError("");
    const form = new FormData(event.currentTarget);
    const definitions = actions.map((action) => {
      const output = { deviceId: action.deviceId, delay: Number(action.delay ?? 0) };
      if (action.climate) {
        output.climate = { season: action.climate.season };
        for (const key of ["outdoor", "fixedTarget"]) {
          if (action.climate[key] != null) output.climate[key] = Number(action.climate[key]);
        }
        return output;
      }
      const capabilities = devices.find((device) => device.deviceId === action.deviceId)?.capabilities;
      output.values = {};
      for (const [key, value] of Object.entries(action.values)) {
        output.values[key] = capabilities?.[key]?.valueType === "number" ? Number(value) : value;
      }
      if (action.onlyIfVacant) output.onlyIfVacant = true;
      return output;
    });
    const trigger = triggerDevice ? {
      deviceId: triggerDevice, metric: form.get("metric"), [direction]: Number(form.get("threshold")),
    } : null;
    if (trigger && policyRoom !== null) trigger.roomId = policyRoom;
    saving.current = true;
    setBusy(true);
    try {
      const schedule = form.get("scheduledAt");
      await save({ name: form.get("name"), actions: definitions, trigger,
        scheduledAt: schedule ? new Date(schedule).getTime() / 1000 : null });
    } catch (failure) {
      setError(failure.message);
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  return (
    <Dialog title={scene.id ? "编辑场景" : "新建场景"} close={() => { if (!saving.current) close(); }} className="scene-dialog">
      <form className="editor scene-form" onSubmit={submit}>
        <Field label="场景名称"><input name="name" data-dialog-focus required value={name}
          onChange={(event) => setName(event.target.value)} /></Field>
        {!scene.id && <Field label="场景样例（选填）">
          <select defaultValue="" onChange={(event) => applyPreset(event.target.value)}>
            <option value="">自行配置动作</option>
            {Object.keys(presets).map((label) => <option key={label}>{label}</option>)}
          </select>
        </Field>}
        {candidates.length>0 && <div className="scene-picker">
          <label>在图上选择设备　<select aria-label="选择要配置的动作" value={pickIndex} onChange={e=>setSlot(Number(e.target.value))}>
            {actions.map((a,i)=><option key={keys.current[i]} value={i}>动作 {i+1} · {devices.find(d=>d.deviceId===a.deviceId)?.name ?? '未选择'}</option>)}
          </select></label>
          <SpatialMap key={keys.current[pickIndex]} title={'为动作 ' + (pickIndex+1) + ' 选择设备'} entries={candidates} focus={actions[pickIndex].deviceId}
            onPick={row=>{ if (!busy) selectDevice(pickIndex,row.id); }} />
        </div>}
        {actions.map((action, index) => {
          const device = controllable.find((entry) => entry.deviceId === action.deviceId);
          return <fieldset className="scene-action" key={keys.current[index]}>
            <legend>动作 {index + 1}</legend>
            <button type="button" className="map-assign" onClick={e=>{setSlot(index); e.currentTarget.form.querySelector(".scene-picker")?.scrollIntoView({block:"center"});}}>从户型选择</button>
            <div className="form-grid">
              <Field label="目标设备">
                <select required value={action.deviceId} onChange={(event) => { setSlot(index); selectDevice(index, event.target.value); }}>
                  <option value="">选择设备</option>
                  {deviceOptions(suitableDevices(action), action.deviceId)}
                </select>
              </Field>
              <Field label="延时秒数">
                <input type="number" min="0" max="86400" step="any" required value={action.delay ?? 0}
                  onChange={(event) => revise(index, { ...action, delay: event.target.value })} />
              </Field>
            </div>
            {(supportsClimate(device) || action.climate) && (
              <label className="scene-check">
                <input type="checkbox" checked={Boolean(action.climate)}
                  onChange={(event) => selectClimate(index, event.target.checked)} />
                按房间温湿度调温
              </label>
            )}
            {action.climate ? <div className="three">
              <Field label="季节">
                <select value={action.climate.season} onChange={(event) => changeClimate(index, "season", event.target.value)}>
                  {seasons.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </Field>
              <Field label="室外温度（℃）">
                <input type="number" step="any" value={action.climate.outdoor ?? ""}
                  onChange={(event) => changeClimate(index, "outdoor", event.target.value)} />
              </Field>
              <Field label="固定目标（℃，留空自动计算）">
                <input type="number" step="any" value={action.climate.fixedTarget ?? ""}
                  onChange={(event) => changeClimate(index, "fixedTarget", event.target.value)} />
              </Field>
            </div> : writable(device).map(([key, capability]) => {
              const label = registry?.[key]?.label ?? key;
              const selected = Object.hasOwn(action.values, key);
              return <div className="scene-setting" key={key}>
                <label className="scene-check">
                  <input type="checkbox" checked={selected} onChange={(event) =>
                    changeValue(index, key, event.target.checked ? settingDefault(capability) : undefined)} />
                  设置{label}
                </label>
                {selected && <ActionValue label={label} capability={capability} value={action.values[key]}
                  change={(value) => changeValue(index, key, value)} />}
              </div>;
            })}
            {supportsVacancy(device) && action.values?.power === false && Object.keys(action.values).length === 1 && (
              <label className="scene-check">
                <input type="checkbox" checked={Boolean(action.onlyIfVacant)}
                  onChange={(event) => revise(index, { ...action, onlyIfVacant: event.target.checked })} />
                仅在房间已确认无人时关闭
              </label>
            )}
            {actions.length > 1 && <button type="button" onClick={() => removeAction(index)}>移除此动作</button>}
          </fieldset>;
        })}
        <button type="button" className="scene-add" disabled={actions.length >= 100} onClick={addAction}>添加动作</button>
        <Field label="定时运行（选填）">
          <input name="scheduledAt" type="datetime-local" defaultValue={localDateTime(scene.scheduledAt)} />
        </Field>
        <Field label="自动触发设备">
          <select value={triggerDevice} onChange={(event) => setTriggerDevice(event.target.value)}>
            <option value="">手动运行</option>
            {deviceOptions(sensors, triggerDevice)}
          </select>
        </Field>
        {triggerDevice && <div className="form-grid">
          <Field label="触发读数">
            <select name="metric" defaultValue={scene.trigger?.metric ?? "temperature"}>
              <option value="temperature">温度（℃）</option><option value="humidity">相对湿度（%）</option>
              <option value="lux">照度（lx）</option>
            </select>
          </Field>
          <Field label="比较方式">
            <select value={direction} onChange={(event) => setDirection(event.target.value)}>
              <option value="above">高于</option><option value="below">低于</option>
            </select>
          </Field>
          <Field label={direction === "below" ? "低于阈值" : "高于阈值"}>
            <input name="threshold" type="number" step="any" required defaultValue={scene.trigger?.above ?? scene.trigger?.below ?? 28} />
          </Field>
        </div>}
        <ErrorNotice error={error} />
        <footer>
          <button type="button" disabled={busy} onClick={close}>取消</button>
          <button className="primary" disabled={busy}>保存场景</button>
        </footer>
      </form>
    </Dialog>
  );
}
