import React, { useEffect, useState } from "react";
import { api } from "../api/client";
import { observeVisible } from "../stores/useDevices";
import { Dialog, ErrorNotice, Field } from "./ui";
import { candidateLabel, eligibleDevice, unavailableDeviceReason } from "./deviceEligibility";

import { SpatialMap } from "./SpatialMap";

const category = { unlocked: "需要处理", running: "建议确认", unknown: "状态未知", command: "设备命令异常", scene: "场景动作异常" };
const presenceLabels = { home: "在家", away: "离家", unknown: "未知" };

function date(time) {
  return time ? new Date(time * 1000).toLocaleString() : "暂无";
}

function GuardSetup({ initial, devices, rooms, change, busy }) {
  const [entryId, setEntryId] = useState(initial.entryId ?? "");
  const [watched, setWatched] = useState(initial.devices);
  const available = devices.filter(eligibleDevice);
  const locks = available.filter((device) => device.capabilities.locked);
  const unavailableEntry = entryId && !locks.some((device) => device.deviceId === entryId);
  const unavailableWatched = watched.filter((id) => !available.some((device) => device.deviceId === id));

  function removeWatched(id) {
    setWatched((current) => current.filter((deviceId) => deviceId !== id));
  }

  function unavailableLabel(id) {
    const device = devices.find((item) => item.deviceId === id);
    return [device?.name ?? "原巡检设备", unavailableDeviceReason(device)].join(" · ");
  }

  function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    change({ entryId: entryId || null, devices: watched,
      freshnessSeconds: Number(form.get("freshnessSeconds")) });
  }
  return <form className="guard-setup" onSubmit={submit}>
    <Field label="入户门锁"><select value={unavailableEntry ? "" : entryId} onChange={(event) => setEntryId(event.target.value)}>
      <option value="">{unavailableEntry ? "选择替换门锁" : "未选择"}</option>
      {locks.map((device) => <option value={device.deviceId} key={device.deviceId}>
        {candidateLabel(device, rooms)}
      </option>)}
    </select></Field>
    <fieldset className="guard-targets">
      <legend>关注的设备</legend>
      {available.length ? <div className="guard-target-list">
        {available.map((device) => <label className="scene-check" key={device.deviceId}>
          <input type="checkbox" checked={watched.includes(device.deviceId)} onChange={(event) => {
            if (event.target.checked) setWatched((current) => [...current, device.deviceId]);
            else removeWatched(device.deviceId);
          }} />
          <span>{candidateLabel(device, rooms)}</span>
        </label>)}
      </div> : <p className="service-meta">暂无已布放且已接入网关的设备</p>}
    </fieldset>
    {(unavailableEntry || unavailableWatched.length > 0) && <div className="guard-unavailable">
      <p className="service-meta">已不可选的巡检目标</p>
      {unavailableEntry && <div className="guard-unavailable-row">
        <span>入户门锁 · {unavailableLabel(entryId)}</span>
        <button type="button" onClick={() => setEntryId("")}>移除门锁</button>
      </div>}
      {unavailableWatched.map((id) => <div className="guard-unavailable-row" key={id}>
        <span>{unavailableLabel(id)}</span>
        <button type="button" onClick={() => removeWatched(id)}>移除</button>
      </div>)}
    </div>}
    <Field label="设备确认值有效期（秒）">
      <input name="freshnessSeconds" type="number" min="1" max="86400" defaultValue={initial.freshnessSeconds} required />
    </Field>
    <button className="primary" disabled={busy}>保存巡检目标</button>
  </form>;
}

function EventCard({ event, busy, select, action, trip }) {
  return <article className="device-row">
    <h3>{category[event.kind]} · {event.name}</h3>
    <p>{event.room ?? "未分房"} · {event.reason}</p>
    <p className="service-meta">最近确认 {date(event.confirmedAt)} · 记录于 {date(event.at)}</p>
    {event.solvedAt ? <p>已解决 · {date(event.solvedAt)}</p> :
      event.commandStatus && <p role="status">{({ pending: "处理中", sent: "处理中", timeout: "尚未核实",
        mismatch: "已记录实际状态，未达到目标，问题未解决",
        failed: "设备拒绝，问题未解决", denied: "处理已拦截", ok: "等待核实目标状态" })[event.commandStatus]}</p>}
    <div className="scene-list-actions">
      <button disabled={busy} onClick={() => select(event.deviceId)}>查看设备</button>
      {event.canHandle && !event.solvedAt && <button disabled={busy || ["pending", "sent"].includes(event.commandStatus)}
        onClick={() => action("events/" + event.id + "/handle")}>{event.kind === "unlocked" ? "锁门" : "停止设备"}</button>}
      {event.canHandle && event.kind === "running" && !event.solvedAt && !event.kept &&
        <button disabled={busy} onClick={() => action("choices", { token: trip.id, kind: "device", target: event.deviceId, keep: true })}>本次保留</button>}
      {event.archived ? <span className="service-meta">历史记录</span> : event.reminded ? <>
        <button disabled={busy} onClick={() => action("reminders", { eventId: event.id, action: "snooze" })}>稍后提醒</button>
        <button disabled={busy} onClick={() => action("reminders", { eventId: event.id, action: "ignore" })}>忽略提醒</button>
      </> : <button disabled={busy} onClick={() => action("reminders", { eventId: event.id, action: "show" })}>恢复此提醒</button>}
    </div>
  </article>;
}

export function Guardian({ info, devices, registry, select, initialDevice, mode = "daily" }) {
  const house = info.houseId;
  const [data, setData] = useState(null);
  const [advice, setAdvice] = useState([]);
  const [plans, setPlans] = useState([]);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [adviceOpen, showAdvice] = useState(false);
  const [showHidden, setShowHidden] = useState(false);
  const settings = mode === "settings" && info.role === "admin";
  const [focused, setFocused] = useState(initialDevice);
  const events = data?.events.filter(e=>e.reminded && !e.archived && !e.solvedAt && !e.kept) || [];
  const targets = new Set([...events.map(e=>e.deviceId), ...(data?.kept || []), ...(data?.config?.devices || []), data?.config?.entryId]);
  const markers = devices.filter(d=>targets.has(d.deviceId)).map(d=>{
    const issue = events.find(e=>e.deviceId===d.deviceId);
    const kept = data.kept.includes(d.deviceId);
    return {id:d.deviceId, deviceId:d.deviceId, name:d.name, warn:!!issue, ok:kept,
      text:issue?.reason || (kept ? '本次保留' : d.online ? '在线 · 巡检目标' : '状态未知')};
  });
  async function read() {
    return api("guard", { house });
  }
  useEffect(() => {
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const current = await api("guard", { house });
        const proposals = settings && adviceOpen ? await api("guard/scene-advice", { house }) : [];
        const agenda = !settings && (current.confirmation || current.trip) ? await api("house/plans", { house }) : null;
        if (active) { setData(current); setAdvice(proposals); setPlans(agenda?.items || []); }
      } catch (failure) {
        if (active) setError(failure.message);
      }
    });
    return () => { active = false; stop(); };
  }, [house, settings, adviceOpen]);

  async function action(route, body, method = "POST") {
    if (busy) return;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const result = await api("guard/" + route, { house, method, body });
      const current = await read();
      setData(current);
      if (current.confirmation || current.trip) setPlans((await api("house/plans", { house })).items);
      if (settings && adviceOpen) setAdvice(await api("guard/scene-advice", { house }));
      if (route === "config") setNotice("已保存巡检目标。");
      if (result.inspectionId) setNotice("已确认家中无人，已完成巡检。");
      if (route === "presence" && body.status === "home" && data.trip) setNotice("本轮守护已结束，后续计划已恢复。未核实事项仍可在下方查看。");
      if (result.cancelled) setNotice("已取消本轮离家确认。");
      if (result.status === "approve") setNotice("已保存原场景的新版本。");
      setDialog(null);
    } catch (failure) {
      setError(failure.message);
      setDialog(null);
    } finally {
      setBusy(false);
    }
  }
  return <div className="equipment equipment-embedded">
    <header className="service-title"><h2>{settings ? "守护规则" : mode === "daily" ? "当前守护" : "巡检与提醒"}</h2></header>
    <ErrorNotice error={error} reveal />
    {notice && <p role="status" className="notice">{notice}</p>}
    {data && <>
      {mode === "daily" && <section className="service-card">
        <h3>全家离家确认</h3>
        {data.config && !data.config.entryId && !data.config.devices.length &&
          <p className="notice">尚未选择巡检设备。请在「家庭守护 → 守护规则」中选择关注的设备。离家期间仍会暂停未保留的自动场景和环境调节。</p>}
        {data.hint && <p className="notice">近期有 {data.hint.days} 天在这个时段离家。{data.hint.running > 0 && `有 ${data.hint.running} 台关注设备上次回报为开启。`}今天准备出门吗？</p>}
        <ul>{Object.entries(data.presence).map(([name, status]) =>
          <li key={name}>{name} · {presenceLabels[status]}</li>)}</ul>
        <div className="scene-list-actions">
          <button disabled={busy} onClick={() => action("presence", { status: "home" })}>标记我在家</button>
          <button disabled={busy} onClick={() => action("presence", { status: "away" })}>标记我离家</button>
          {data.confirmation && <button disabled={busy} onClick={() => setDialog(data.confirmation)}>确认家中无人</button>}
        </div>
        <p className="service-meta">{({ waiting: "等待成员标记离家", pending: "等待最后一位标记者确认", confirmed: "本轮已确认",
          cancelled: "本轮已取消" })[data.departureStatus]}</p>
        {data.inspection && <p>最近巡检 {date(data.inspection.at)} · {data.inspection.username}</p>}
      </section>}
      {settings && data.config && <section className="service-card">
        <h3>巡检目标</h3>
        <GuardSetup initial={data.config} devices={devices}
          rooms={info.rooms} busy={busy} change={(body) => action("config", body, "PUT")} />
      </section>}
      {mode === "daily" && data.trip && <section className="service-card">
        <h3>离家守护中</h3><p>开始于 {date(data.trip.at)}</p>
        {data.trip.expected && <p>预计归家 {date(data.trip.expected)} · 标记在家后结束</p>}
        <p>暂停环境调节和未保留的自动场景。手动操作仍可用。</p>
        {data.kept.map((id) => <p key={id}>{devices.find((d) => d.deviceId === id)?.name} · 本次保留
          <button disabled={busy} onClick={() => action("choices", { token: data.trip.id, kind: "device", target: id, keep: false })}>取消保留</button></p>)}
        {data.scenes.length > 0 && <details><summary>允许在离家时运行的场景</summary>
          {data.scenes.map((s) => <label className="scene-check" key={s.id}><input type="checkbox" disabled={busy} checked={s.kept}
            onChange={(e) => action("choices", { token: data.trip.id, kind: "scene", target: s.id, keep: e.target.checked })} />{s.name}</label>)}
        </details>}
        {plans.map((p) => <p key={p.id}>{p.name} · {date(p.due)} · {p.kind === "reserve" ? "预约结束" : p.kind === "countdown" ? "倒计时" : data.scenes.find((s) => s.id === p.target)?.kept ? "允许运行" : "按守护规则执行"}</p>)}
      </section>}
      {!settings && markers.length > 0 && <section className="service-card">
        <SpatialMap title="守护设备位置" entries={markers} focus={focused} onPick={r=>setFocused(r.id)} />
        {focused && markers.some(m=>m.id===focused) && <button onClick={()=>select(focused)}>在我的家中查看</button>}
      </section>}
      {mode === 'alerts' && <section className="service-card">
        <h3>巡检与设备事件</h3>
        {data.trip && <p>本轮待处理 {data.events.filter((e) => e.current && !e.solvedAt && !e.kept).length} 项 · 已保留 {data.kept.length} 台</p>}
        <details className="equipment-disclosure">
          <summary>提醒设置</summary>
          {Object.entries(category).map(([key, label]) => <Field label={label + "提醒"} key={key}>
            <select value={data.settings[key] ?? "normal"} disabled={busy}
              onChange={(event) => action("reminders", { category: key, mode: event.target.value })}>
              <option value="normal">正常显示</option><option value="priority">优先显示</option><option value="off">关闭提醒</option>
            </select>
          </Field>)}
          <label className="scene-check"><input type="checkbox" checked={showHidden} onChange={(event) => setShowHidden(event.target.checked)} />查看已隐藏提醒</label>
        </details>
        {data.events.filter((event) => event.reminded || showHidden)
          .sort((a,b)=>Number(b.deviceId===focused)-Number(a.deviceId===focused)).map((event) =>
          <EventCard trip={data.trip} key={event.id} event={event} busy={busy} select={select} action={action} />)}
        {!data.events.some((event) => event.reminded || showHidden) && <p>暂无待显示事件</p>}
      </section>}
      {settings && <details className="service-card equipment-disclosure" onToggle={(event) => showAdvice(event.currentTarget.open)}>
        <summary>共享场景建议</summary>
        {!advice.length && <p>暂无可审批的场景建议</p>}
        {advice.map((item) => <article className="device-row" key={item.id}>
          <h3>{item.name} · 版本 {item.version}</h3>
          {item.changes.map((change) => <details key={change.deviceId + "/" + change.key}>
            <summary>{change.name} · {registry?.[change.key]?.label ?? change.key} · {
              change.remove ? "移除此项动作" : (change.previous == null ? "补充 " : String(change.previous) + " → ") + String(change.value)
            }</summary>
            <ul>{change.evidence.map((row) => <li key={row.commandId}>
              {row.username} · {date(row.runAt)} 的运行 · {date(row.at)} 确认 {String(row.value)}
            </li>)}</ul>
          </details>)}
          <div className="scene-list-actions">
            {Object.entries({ approve: "批准并保存", ignore: "忽略建议", snooze: "暂缓" }).map(([key, label]) =>
              <button key={key} disabled={busy} onClick={() => action("scene-advice/" + item.sceneId, { action: key, evidence: item.id })}>{label}</button>)}
          </div>
        </article>)}
      </details>}
    </>}
    {dialog && <Dialog title="确认家中无人" close={() => setDialog(null)}>
      <form className="editor" onSubmit={(e) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        action("confirmation", { token: dialog, approved: true, scenes: form.getAll("scene"),
          expected: form.get("expected") ? Date.parse(form.get("expected")) / 1000 : null });
      }}>
        <p>确认家中没有家人或访客后开始巡检。环境调节和未勾选的自动场景将暂停，直到有人标记在家。</p>
        <Field label="预计归家时间（可选）"><input name="expected" type="datetime-local" /></Field>
        {data.scenes.length > 0 && <fieldset><legend>离家期间继续运行</legend>
          {data.scenes.map((s) => <label key={s.id} className="scene-check"><input type="checkbox" name="scene" value={s.id} />{s.name}</label>)}
        </fieldset>}
        {plans.length > 0 && <details open><summary>即将到来的安排</summary>{plans.map((p) => <p key={p.id}>{p.name} · {date(p.due)}</p>)}</details>}
        <footer>
          <button type="button" disabled={busy} onClick={() => action("confirmation", { token: dialog, approved: false })}>取消本轮</button>
          <button disabled={busy} className="primary" type="submit">确认并巡检</button>
        </footer>
      </form>
    </Dialog>}
  </div>;
}
