import React, { useState } from "react";
import { ErrorNotice, Field } from "./ui";

export function connectionLabel(item) {
  if (!item.connected) return "未接入";
  return item.enabled ? "已启用" : "已停用";
}

function childLabel(child) {
  return child.name + " · " + child.childId.slice(-6);
}

export function PendingDevices({ inventory, rooms, types, save, busy }) {
  if (!inventory.pending.length) return null;
  return <section className="service-card identification-list">
    <h3>待处理设备</h3>
    {inventory.pending.map((child) => {
      const state = child.removed ? "待重新接入" : child.candidates.length
        ? "未指认" : child.types.length === 1 ? "待同步" : "待配置";
      return <form key={inventory.binding + child.childId} className="equipment-form"
        onSubmit={(event) => {
          event.preventDefault();
          const choice = new FormData(event.currentTarget).get("choice");
          if (!choice) return;
          const [field, value] = JSON.parse(choice);
          save("map", { binding: inventory.binding, childId: child.childId,
            [field]: value, rejoin: child.removed });
        }}>
        <strong>{childLabel(child)} · {state}</strong>
        {child.candidates.length > 0 && !child.removed || child.types.length > 0 ? <>
          <Field label={"为" + child.name + "选择台账或模板"}>
            <select name="choice" defaultValue="" required>
              <option value="" disabled>请选择</option>
              {!child.removed && child.candidates.map((item) => <option key={item.deviceId}
                value={JSON.stringify(["deviceId", item.deviceId])}>
                {item.name} · {rooms.find((room) => room.roomId === item.roomId)?.name ?? "未分房"}{item.note && " · " + item.note} · {item.deviceId.slice(-6)}
              </option>)}
              {child.types.map((id) => <option key={id} value={JSON.stringify(["typeId", id])}>
                新建 · {types.find((type) => type.typeId === id)?.name ?? id}
              </option>)}
            </select>
          </Field>
          <button disabled={busy}>{child.removed ? "确认重新接入" : "确认指认"}</button>
        </> : <p className="service-meta">请在家具库配置兼容模板，再同步清单。</p>}
      </form>;
    })}
  </section>;
}

export function ItemIdentification({ item, inventory, save, busy, allowRemap = false, icon, currentDevice }) {
  const [choice, choose] = useState("");
  const [confirmation, confirm] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const listed = inventory.children.find((child) => child.deviceId === item.deviceId);
  const current = listed ?? (item.connected && currentDevice?.mapping && currentDevice.childId
    ? { ...currentDevice, name: "已关联设备" } : null);
  const options = current && allowRemap
    ? inventory.children.filter((child) => child.childId !== current.childId && !child.removed && child.type === icon)
    : inventory.pending.filter((child) => !child.removed && child.candidates.some(
        (entry) => entry.deviceId === item.deviceId));
  if (!item.deviceId || item.connected && !allowRemap) return null;
  const target = options.find((child) => child.childId === choice);
  const confirming = Boolean(target?.mapping && confirmation === target.mapping);
  async function submit() {
    if (!target || busy || submitting) return;
    setError("");
    if (current && target.mapping && !confirming) {
      confirm(target.mapping);
      return;
    }
    const payload = { binding: inventory.binding, deviceId: item.deviceId, childId: target.childId };
    if (current) {
      payload.previousMapping = current.mapping;
      payload.targetMapping = target.mapping ?? null;
    }
    setSubmitting(true);
    try {
      await save(current ? "remap" : "map", payload);
      choose("");
      confirm(null);
    } catch (failure) {
      setError(failure.message);
      confirm(null);
    } finally {
      setSubmitting(false);
    }
  }
  return <section className="item-identification" aria-label={item.name + "的接入关系"}>
    <h3>{current ? "网关接入关系" : "指认现场设备"}</h3>
    {current && <p className="service-meta">当前设备：{childLabel(current)}{!listed && "（不在当前清单）"}</p>}
    <ErrorNotice error={error} />
    {!inventory.synced ? <p className="service-meta">等待网关在线并同步清单。</p>
      : !options.length ? <p className="service-meta">清单中暂无可选的同类设备。</p>
      : <>
        <Field label={current ? "改指现场电器" : "选择现场设备"}>
          <select value={choice} disabled={busy || submitting} onChange={(event) => {
            choose(event.target.value);
            confirm(null);
            setError("");
          }}>
            <option value="">请选择</option>
            {options.map((child) => <option key={child.childId} value={child.childId}>{childLabel(child)}</option>)}
          </select>
        </Field>
        {confirming && target?.mapping && <p role="status">「{target.itemName}」将失去当前接入关系，并继续留在台账。</p>}
        <button className={confirming ? "danger" : "primary"} type="button" disabled={!target || busy || submitting}
          onClick={submit}>{confirming ? "确认改指并释放原关联" : current ? "改指设备" : "确认指认"}</button>
        {confirming && <button type="button" disabled={submitting} onClick={() => confirm(null)}>取消改指</button>}
      </>}
  </section>;
}
