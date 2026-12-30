import React, { useEffect, useRef, useState } from "react";
import { Clapperboard, Sunrise, Timer } from "lucide-react";
import { Example, Examples } from "./Examples";
import { useReferenceDevices } from "./SpatialMap";
import { api, requestId } from "../api/client";
import { observeVisible } from "../stores/useDevices";
import { Dialog, ErrorNotice, Field } from "./ui";
import { describe, stamp, weekdays } from "./Household";

const types = { scene: "场景计划", reserve: "设备预约", countdown: "关机倒计时", legacy: "场景单次定时" };
const repeats = { 单次: [], 每天: [0,1,2,3,4,5,6], 工作日: [0,1,2,3,4], 周末: [5,6] };
const inputTime = (seconds) => new Date((seconds + 28800) * 1000).toISOString().slice(0,16);
const epoch = (value) => value ? Date.parse(value + "+08:00") / 1000 : null;

// 预填下一个符合星期条件的北京时间，避免晚间演示出现过去的开始日期。
function nextStart(preset) {
  const now = Date.now() / 1000;
  if (!preset?.clock) return inputTime(now + 600);
  let at = epoch(inputTime(now).slice(0, 11) + preset.clock);
  for (let i = 0; i <= 7; i++, at += 86400) {
    const day = (new Date((at + 28800) * 1000).getUTCDay() + 6) % 7;
    if (at > now && (!preset.weekdays?.length || preset.weekdays.includes(day))) return inputTime(at);
  }
  return inputTime(now + 600);
}

function PlanExamples({ scenes, choose }) {
  const tv = useReferenceDevices()["living-tv"];
  const templates = [
    { icon: Sunrise, name: "清晨唤醒", repeat: "工作日", clock: "07:00" },
    { icon: Clapperboard, name: "客厅观影", repeat: "周末", clock: "20:00" },
  ];
  return <Examples title="计划示例" hint="可调整时间，保存后生效">
    {templates.map(({ icon, name, repeat, clock }) => {
      const matching = scenes.filter(scene => scene.name === name);
      const title = repeat + name;
      return <Example key={name} icon={icon} title={title} action="使用计划" disabled={matching.length !== 1}
        detail={!matching.length ? `先在「我的场景」添加「${name}」` : matching.length > 1 ? "存在同名场景，请手动新建计划" : `${repeat} ${clock} 运行「${name}」`}
        onClick={() => choose({ id: matching[0].id, clock, weekdays: repeats[repeat] })} />;
    })}
    <Example icon={Timer} title="电视关机倒计时" action="使用计划" disabled={tv?.capabilities.power?.access !== "readWrite"}
      detail={tv ? `30 分钟后关闭${tv.name}` : "请先接入参考户型中的电视"}
      onClick={() => choose({ kind: "countdown", id: tv.deviceId })} />
  </Examples>;
}

function CreatePlan({ admin, devices, scenes, preset, create, busy }) {
  const [kind, setKind] = useState(preset?.kind ?? (admin ? "scene" : "reserve"));
  const [days, setDays] = useState(preset?.weekdays || []);
  const [minutes, setMinutes] = useState(30);
  const id = useRef(requestId());
  const [initial] = useState(() => nextStart(preset));
  const choices = devices.filter((d) => d.mapping && d.enabled && d.placed &&
    (kind !== "countdown" || d.capabilities.power?.access === "readWrite"));
  const available = kind === "scene" ? scenes.length : choices.length;
  function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const body = { requestId: id.current, kind, target: form.get("target") };
    if (kind === "countdown") body.seconds = Number(minutes) * 60;
    else {
      body.start = epoch(form.get("start"));
      if (kind === "scene") body.weekdays = days;
      const end = form.get("end");
      if (end) body.end = epoch(kind === "scene" ? end + "T23:59:59" : end);
    }
    create(body);
  }
  return <form className="editor plan-editor" onSubmit={submit}>
    <Field label="计划类型"><select value={kind} onChange={(e) => setKind(e.target.value)}>
      {admin && <option value="scene">场景计划</option>}<option value="reserve">设备预约</option><option value="countdown">关机倒计时</option>
    </select></Field>
    {kind === "scene" ? <Field label="执行场景"><select name="target" required defaultValue={!preset?.kind ? preset?.id : undefined}>
      {scenes.map((s) => <option value={s.id} key={s.id}>{s.name}</option>)}
    </select></Field> : <Field label="目标设备"><select name="target" required key={kind} defaultValue={kind === preset?.kind ? preset.id : undefined}>
      {choices.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.name}{d.note && " · " + d.note} · {d.deviceId.slice(-6)}</option>)}
    </select></Field>}
    {!available && <p>{kind === "scene" ? "请先在「智能生活 → 我的场景」创建场景。" : "请先接入并布放支持该操作的设备。"}</p>}
    {kind === "scene" && <><Field label="起始日期与运行时间（北京时间）"><input name="start" type="datetime-local" required
      defaultValue={initial} /></Field>
      <fieldset><legend>重复 · {days.length ? days.map((i) => weekdays[i]).join("、") : "仅运行一次"}</legend>
        <div className="house-actions">{Object.entries(repeats).map(([name, values]) => <button type="button" key={name}
          aria-pressed={String(days) === String(values)} onClick={() => setDays(values)}>{name}</button>)}</div>
        <div className="house-actions">{weekdays.map((label, i) => <label key={i} className="scene-check">
          <input type="checkbox" checked={days.includes(i)} onChange={(e) => setDays(e.target.checked ? [...days, i].sort() : days.filter((d) => d !== i))} />{label}</label>)}</div>
      </fieldset>
      {days.length > 0 && <Field label="结束日期（可选，含当天）"><input type="date" name="end" /></Field>}
    </>}
    {kind === "reserve" && <><p>预约时段内暂停此设备的自动调节、定时和条件场景，倒计时到点跳过。手动控制仍可使用。</p>
      <Field label="开始时间（留空立即开始）"><input type="datetime-local" name="start" /></Field>
      <Field label="结束时间"><input type="datetime-local" name="end" required /></Field></>}
    {kind === "countdown" && <><div className="house-actions">{[15,30,60].map((n) => <button type="button" key={n} onClick={() => setMinutes(n)}>{n} 分钟</button>)}</div>
      <Field label="多少分钟后关闭"><input type="number" required min="1" max="1440" value={minutes} onChange={(e) => setMinutes(e.target.value)} /></Field></>}
    <button className="primary" disabled={busy || !available}>保存计划</button>
  </form>;
}

function PlanRow({ plan, update, devices, registry, now, busy }) {
  const [edit, setEdit] = useState("");
  const paused = plan.pausedUntil > now;
  function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    update(edit, { due: epoch(form.get("due")), until: epoch(form.get("until")), version: plan.version,
      selected: form.getAll("selected").map(Number), seconds: Number(form.get("minutes")) * 60 });
  }
  return <article className="service-card plan-row">
    <div className="equipment-card-head"><h2>{plan.name}</h2><span className="house-status">{types[plan.kind]}</span></div>
    <p>{plan.kind === "reserve" ? `${stamp(plan.start)} 至 ${stamp(plan.end)}` : stamp(plan.due)}
      {plan.kind === "countdown" && ` · 剩余 ${Math.max(0, Math.ceil(plan.due - now))} 秒`}</p>
    <small>{plan.username} {plan.weekdays.map((i) => weekdays[i]).join("、")} {plan.kind === "scene" && plan.end && ` · 至 ${stamp(plan.end)}`}</small>
    {paused && <p>暂停至 {stamp(plan.pausedUntil)}</p>}
    {plan.kind === "legacy" && <p>在「智能生活 → 我的场景」中调整此定时。</p>}
    {plan.kind === "scene" && (plan.original !== plan.due || plan.selection?.length !== plan.actions?.length) && <p>仅下一轮已调整，原定 {stamp(plan.original)}</p>}
    {plan.conflicts?.map((reason) => <p key={reason} className="notice">当前可能跳过动作 · {reason}</p>)}
    {plan.editable && <fieldset className="plan-controls" disabled={busy}>
      <div className="house-actions">{plan.kind === "scene" ? <>
        <button onClick={() => setEdit("adjust")}>仅修改下次</button>
        <button onClick={() => update("skip")}>跳过下次</button>
        <button disabled={paused} onClick={() => update("early")}>提前执行</button>
        {paused ? <button onClick={() => update("resume")}>恢复计划</button> : <button onClick={() => setEdit("pause")}>暂停至…</button>}
      </> : <button onClick={() => setEdit("extend")}>延长时间</button>}
      <button onClick={() => setEdit("cancel")}>{plan.kind === "reserve" ? "结束预约" : "取消计划"}</button></div>
      {edit && <form key={edit} className="plan-editor" onSubmit={submit}>
        {edit === "cancel" && <p>确认结束「{plan.name}」的这项安排？</p>}
        {edit === "adjust" && <><Field label="下次运行时间"><input name="due" required type="datetime-local" defaultValue={inputTime(plan.due)} /></Field>
          {plan.actions.map((a, i) => <label key={i} className="scene-check"><input type="checkbox" name="selected" value={i}
            defaultChecked={plan.selection.some((item) => JSON.stringify(a) === JSON.stringify(item))} />
            {devices.find((d) => d.deviceId === a.deviceId)?.name} · {a.climate ? "温控" : describe(a.values, registry)}</label>)}</>}
        {edit === "pause" && <Field label="自动恢复时间"><input type="datetime-local" name="until" required /></Field>}
        {edit === "extend" && <Field label="延长分钟数"><input type="number" min="1" max="1440" name="minutes" defaultValue="15" required /></Field>}
        <div className="house-actions"><button className="primary">确认</button><button type="button" onClick={() => setEdit("")}>返回</button></div>
      </form>}
    </fieldset>}
  </article>;
}

export function Plans({ info, devices, registry, preset }) {
  const house = info.houseId;
  const [data, setData] = useState(null);
  const [now, setNow] = useState(Date.now() / 1000);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState(preset);
  const [revision, reload] = useState(0);
  useEffect(() => {
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const [agenda, scenes, recent] = await Promise.all([api("house/plans", { house }), api("scenes", { house }),
          api("house/journal?category=plan&since=" + Date.parse(inputTime(Date.now()/1000).slice(0,10) + "T00:00:00+08:00") / 1000, { house })]);
        if (active) setData({ ...agenda, scenes, recent: recent.items });
      } catch (e) { if (active) setError(e.message); }
    }, 5000);
    const tick = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => { active = false; stop(); clearInterval(tick); };
  }, [house, revision]);
  async function act(body, plan) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api("house/plans" + (plan ? "/" + plan.id : ""), { house, method: plan ? "PATCH" : "POST", body });
      setDraft(null);
      setNotice(body.action === "early" ? "已处理本轮，请查看今日记录。" : "日程已更新");
    } catch (e) { setError(e.message); }
    finally { setBusy(false); reload((n) => n + 1); }
  }
  return <div className="equipment equipment-full household">
    <header className="service-title"><h1>家庭计划</h1><button className="primary" onClick={() => { setError(""); setDraft({}); }}>新建计划</button></header>
    {!draft && <ErrorNotice error={error} reveal />}{notice && <p role="status">{notice}</p>}
    {data?.away && <p className="notice">离家守护中 · 仅保留的自动场景可运行，受保护设备仍会跳过。</p>}
    <p>按北京时间显示每项安排的下一轮。服务停机期间错过的任务会跳过。</p>
    {!data && !error && <p>正在读取日程…</p>}
    {data?.items.length === 0 && <section className="service-card">暂无待执行的计划或预约。</section>}
    {data?.items.map((plan) => <PlanRow key={plan.id + plan.revision} {...{ plan, devices, registry, now, busy }}
      update={(action, extra) => act({ revision: plan.revision, action, ...extra }, plan)} />)}
    {data && info.role === "admin" && <PlanExamples scenes={data.scenes} choose={example => { setError(""); setDraft(example); }} />}
    {data && <details className="service-card"><summary>今日计划记录</summary>
      {!data.recent.length && <p>今日尚无记录</p>}
      {data.recent.map((row) => <p key={row.id}>{stamp(row.at)} · {row.deviceName} {row.detail}</p>)}
    </details>}
    {draft && data && <Dialog title="新建计划" close={() => setDraft(null)} className="scene-dialog">
      <ErrorNotice error={error} /><CreatePlan devices={devices} busy={busy} preset={draft} scenes={data.scenes} admin={info.role === "admin"} create={act} />
    </Dialog>}
  </div>;
}
