import React, { useRef, useState } from "react";
import { Dialog, ErrorNotice, Field } from "./ui";

const seasons = [["spring", "春季"], ["summer", "夏季"], ["autumn", "秋季"], ["winter", "冬季"]];

function writable(device) {
  return Object.entries(device?.capabilities ?? {}).filter(([, capability]) => capability.access === "readWrite");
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

export function SceneForm({ scene, devices, registry, save, close }) {
  const [actions, setActions] = useState(scene.actions ?? [{ deviceId: "", values: {}, delay: 0 }]);
  const keys = useRef(actions.map((_, index) => index));
  const nextKey = useRef(actions.length);
  const [triggerDevice, setTriggerDevice] = useState(scene.trigger?.deviceId ?? "");
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const [error, setError] = useState("");
  const controllable = devices.filter((device) => writable(device).length > 0);

  function revise(index, action) {
    setActions(actions.map((current, position) => position === index ? action : current));
  }
  function selectDevice(index, id) {
    const device = controllable.find((entry) => entry.deviceId === id);
    const first = writable(device)[0];
    revise(index, { deviceId: id, delay: actions[index].delay, values: first ? { [first[0]]: settingDefault(first[1]) } : {} });
  }
  function selectClimate(index, selected) {
    const action = actions[index];
    if (selected) revise(index, { deviceId: action.deviceId, delay: action.delay, climate: { season: "summer" } });
    else selectDevice(index, action.deviceId);
  }
  function addAction() {
    keys.current.push(nextKey.current++);
    setActions([...actions, { deviceId: "", delay: 0, values: {} }]);
  }
  function removeAction(index) {
    keys.current.splice(index, 1);
    setActions(actions.filter((_, position) => index !== position));
  }
  function changeValue(index, key, value) {
    const action = actions[index];
    const values = { ...action.values };
    if (value === undefined) delete values[key];
    else values[key] = value;
    revise(index, { ...action, values });
  }
  function changeClimate(index, key, value) {
    const action = actions[index];
    const climate = { ...action.climate, [key]: value };
    if (value === "") delete climate[key];
    revise(index, { ...action, climate });
  }
  function deviceOptions(choices, current) {
    return <>
      {current && !choices.some((device) => device.deviceId === current) && <option value={current}>{current}（当前不可用）</option>}
      {choices.map((device) => <option key={device.deviceId} value={device.deviceId}>{device.name} · {device.deviceId.slice(-6)}</option>)}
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
      return output;
    });
    const trigger = triggerDevice ? {
      deviceId: triggerDevice, metric: form.get("metric"), above: Number(form.get("threshold")),
    } : null;
    saving.current = true;
    setBusy(true);
    try {
      await save({ name: form.get("name"), actions: definitions, trigger });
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
        <Field label="场景名称"><input name="name" required defaultValue={scene.name ?? ""} /></Field>
        {actions.map((action, index) => {
          const device = controllable.find((entry) => entry.deviceId === action.deviceId);
          return <fieldset className="scene-action" key={keys.current[index]}>
            <legend>动作 {index + 1}</legend>
            <div className="form-grid">
              <Field label="目标设备">
                <select required value={action.deviceId} onChange={(event) => selectDevice(index, event.target.value)}>
                  <option value="">选择设备</option>
                  {deviceOptions(controllable, action.deviceId)}
                </select>
              </Field>
              <Field label="延时秒数">
                <input type="number" min="0" max="86400" step="any" required value={action.delay ?? 0}
                  onChange={(event) => revise(index, { ...action, delay: event.target.value })} />
              </Field>
            </div>
            {(device?.capabilities.acMode || action.climate) && (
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
            {actions.length > 1 && <button type="button" onClick={() => removeAction(index)}>移除此动作</button>}
          </fieldset>;
        })}
        <button type="button" className="scene-add" disabled={actions.length >= 100} onClick={addAction}>添加动作</button>
        <Field label="自动触发设备">
          <select value={triggerDevice} onChange={(event) => setTriggerDevice(event.target.value)}>
            <option value="">手动运行</option>
            {deviceOptions(devices, triggerDevice)}
          </select>
        </Field>
        {triggerDevice && <div className="form-grid">
          <Field label="触发读数">
            <select name="metric" defaultValue={scene.trigger?.metric ?? "temperature"}>
              <option value="temperature">温度（℃）</option><option value="humidity">相对湿度（%）</option>
            </select>
          </Field>
          <Field label="高于阈值">
            <input name="threshold" type="number" step="any" required defaultValue={scene.trigger?.above ?? 28} />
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
