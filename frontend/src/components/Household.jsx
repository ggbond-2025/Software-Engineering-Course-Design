import React, { useEffect, useState } from "react";
import { api } from "../api/client";
import { BookOpen, Tv } from "lucide-react";
import { Example, Examples } from "./Examples";
import { useReferenceDevices } from "./SpatialMap";
import { SceneForm } from "./SceneForm";
import { ErrorNotice, Field } from "./ui";

const categories = { command: "设备操作", state: "设备回报", scene: "场景执行", automation: "自动调节",
  management: "家庭管理", guard: "离家守护", assistant: "场景学习", plan: "家庭计划" };
export const statuses = { ok: "已完成", pending: "待确认", sent: "已下发", skipped: "已跳过", submitted: "已提交",
  denied: "已拦截", failed: "失败", timeout: "超时", partial: "部分完成", incomplete: "未完成", success: "全部成功" };
const sources = { manual: "手动", assistant: "家庭管家", preference: "个人偏好", guard: "离家守护",
  schedule: "定时", sensor: "采样触发", environment: "环境策略", countdown: "倒计时", physical: "现场操作",
  physical_snapshot: "重连核实", snapshot: "设备快照", receipt: "设备回执", "scene-manual": "手动场景",
  "scene-schedule": "定时场景", "scene-sensor": "条件场景" };
export const weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
export const stamp = (time) => time ? new Date(time * 1000).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false }) : "时间未记录";
export function describe(values, registry) {
  return Object.entries(values || {}).map(([key, value]) => {
    const cap = registry?.[key];
    const result = key === "locked" ? (value ? "上锁" : "解锁") : typeof value === "boolean" ? (value ? "开" : "关") : value + (cap?.unit || "");
    return (cap?.label || key) + " " + result;
  }).join("，");
}

export function Journal({ info, devices, registry, locate, go }) {
  const [query, setQuery] = useState({ offset: 0 });
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setError("");
    setData(null);
    api("house/journal?" + new URLSearchParams(query), { house: info.houseId })
      .then((response) => { if (active) setData(response); })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [query, info.houseId]);
  function filter(e) {
    e.preventDefault();
    const values = Object.fromEntries(new FormData(e.currentTarget));
    for (const key of ["since", "until"]) {
      if (values[key]) values[key] = Date.parse(values[key] + "T00:00:00+08:00") / 1000 + (key === "until" ? 86400 : 0);
      else delete values[key];
    }
    setQuery({ ...values, offset: 0 });
  }
  return <div className="equipment household">
    <header className="service-title"><h1>家庭记录</h1><button onClick={() => setQuery({ ...query, offset: 0 })}>刷新</button></header>
    {info.role !== "admin" && <p>显示本人在当前房屋有权查看的操作。</p>}
    <form className="service-card household-grid" onSubmit={filter} onReset={() => setQuery({ offset: 0 })}>
      <Field label="起始日期"><input type="date" name="since" /></Field>
      <Field label="截止日期"><input type="date" name="until" /></Field>
      <Field label="类型"><select name="category"><option value="">全部类型</option>
        {Object.entries(categories).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
      <Field label="结果"><select name="status"><option value="">全部结果</option>
        {Object.entries(statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
      <Field label="来源"><select name="source"><option value="">全部来源</option>
        {Object.entries(sources).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
      <Field label="房间"><select name="room"><option value="">全部房间</option>
        {info.rooms.map((r) => <option key={r.roomId} value={r.roomId}>{r.name}</option>)}</select></Field>
      <Field label="设备"><select name="device"><option value="">全部设备</option>
        {devices.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.name}{d.note && " · " + d.note}</option>)}</select></Field>
      {info.role === "admin" && <Field label="成员账号"><input name="actor" placeholder="全部成员" /></Field>}
      <div className="house-actions"><button className="primary">查询</button><button type="reset">重置</button></div>
    </form>
    <ErrorNotice error={error} />
    <section className="service-card">
      {!data && !error && <p>正在读取日志…</p>}
      {data?.items.length === 0 && <p>没有符合条件的记录。</p>}
      {data?.items.map((entry) => <article className="journal-row" key={entry.id}>
        <div><time>{stamp(entry.at)}</time><small>{[entry.username, sources[entry.source], categories[entry.category]].filter(Boolean).join(" · ")}</small></div>
        <div><strong>{[entry.roomName, entry.deviceName, entry.detail].filter(Boolean).join(" · ")}</strong>
          {Object.keys(entry.requested).length > 0 && <div>请求　{describe(entry.requested, registry)}</div>}
          {Object.keys(entry.confirmed).length > 0 && <div>回报　{describe(entry.confirmed, registry)}</div>}
          {Object.keys(entry.previous).length > 0 && <details><summary>操作前状态</summary>{describe(entry.previous, registry)}</details>}
          <div className="journal-links">
            {entry.sceneId && <button onClick={()=>go("scenes", entry)}>查看本次运行</button>}
            {entry.category === "guard" && <button onClick={()=>go("alerts")}>巡检与提醒</button>}
            {entry.source === "environment" && info.role === "admin" && <button onClick={()=>go("environment", entry)}>查看环境策略</button>}
            {entry.category === "plan" && <button onClick={()=>go("plans")}>查看家庭计划</button>}
            {entry.deviceId && devices.some(d=>d.deviceId === entry.deviceId) && <button onClick={()=>locate(entry.deviceId)}>查看设备</button>}
          </div>
        </div><span className="house-status">{statuses[entry.status] || entry.status}</span>
      </article>)}
      {data && (data.more || query.offset > 0) && <div className="house-actions">
        <button disabled={!query.offset} onClick={() => setQuery({ ...query, offset: query.offset - 50 })}>上一页</button>
        第 {query.offset / 50 + 1} 页<button disabled={!data.more} onClick={() => setQuery({ ...query, offset: query.offset + 50 })}>下一页</button>
      </div>}
    </section>
  </div>;
}

// 仅供演示的三日样本，不写入命令历史、学习反馈或个人偏好。
const habits = [
  { name: "晚间观影", icon: Tv, times: ["20:28", "20:30", "20:33"],
    actions: { "living-tv": { power: true, volume: 18 }, "living-floor-lamp": { power: true, brightness: 25 } } },
  { name: "晨间阅读", icon: BookOpen, times: ["07:12", "07:15", "07:18"],
    actions: { "child-curtain": { curtain: 100, sheer: 100 }, "child-light": { power: true, brightness: 85 } } },
];

function LearningExamples({ registry, edit, busy }) {
  const slots = useReferenceDevices();
  return <Examples title="学习示例" hint="模拟同一成员周一至周三的操作，与家庭记录分开显示">
    {habits.map(({ name, icon, times, actions }) => {
      const steps = Object.entries(actions).map(([slot, values]) => ({ device: slots[slot], values }));
      const available = steps.every(({device, values}) => device && Object.keys(values).every(
        key => device.capabilities[key]?.access === "readWrite"));
      return <Example key={name} icon={icon} title={name} action="编辑为场景" disabled={busy || !available}
        detail={available ? `模拟 3 天 · 通常在 ${times[1]} 左右` : "请先布放并接入参考户型中的对应设备"}
        onClick={() => edit({ example: true, name, clock: times[1], weekdays: [0, 1, 2],
          actions: steps.map(({device, values}) => ({ deviceId: device.deviceId, values })) })}>
        {available && <>
          <ol>{steps.map(({device, values}) => <li key={device.deviceId}>{device.name} · {describe(values, registry)}</li>)}</ol>
          <details><summary>查看模拟依据</summary>
            {times.map((time, index) => <p key={time}>{weekdays[index]}　{time} 开始，2 分钟内完成以上操作</p>)}
            <p>同一组操作在 3 个不同日期重复，达到建议条件。</p>
          </details>
        </>}
      </Example>;
    })}
  </Examples>;
}

export function Learning({ info, devices, registry, schedule }) {
  const [revision, refresh] = useState(0);
  const [proposals, setProposals] = useState(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null);
  const [saved, setSaved] = useState(null);
  const [busy, setBusy] = useState(false);
  const house = info.houseId;
  useEffect(() => {
    let active = true;
    api("house/learning", { house }).then((rows) => { if (active) setProposals(rows); })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [house, revision]);
  async function review(item, decision, scene) {
    setBusy(true);
    setError("");
    try {
      let result;
      if (item.example) {
        const scenes = await api("scenes", { house });
        if (scenes.some(saved => saved.name === scene.name.trim())) throw new Error("已有同名场景，请修改名称后再保存。");
        result = await api("scenes", { house, method: "POST", body: scene });
      } else {
        result = await api("house/learning/" + item.id, { house, method: "POST", body: { decision, scene } });
      }
      if (result.id) setSaved({ ...item, id: result.id, name: scene.name });
      setEditing(null);
      refresh((n) => n + 1);
    } catch (e) {
      if (scene) throw e;
      setError(e.message);
    } finally { setBusy(false); }
  }
  return <div className="equipment household">
    <header className="service-title"><h1>场景学习</h1><button disabled={busy} onClick={() => refresh(revision + 1)}>重新分析</button></header>
    <p>过去 90 天里，同一成员在 5 分钟内连续操作多台设备，相同顺序和设置在至少 3 天出现后生成建议。只采用设备已确认的手动和管家指令。</p>
    <ErrorNotice error={error} />
    {saved && <section className="service-card" role="status">已保存「{saved.name}」　<button onClick={() => schedule(saved)}>设置周期计划</button></section>}
    {!proposals && !error && <p>正在分析操作记录…</p>}
    {proposals?.length === 0 && <p className="service-meta">家庭记录中暂无新的组合。</p>}
    {proposals?.map((item) => <section className="service-card" key={item.id}>
      <h2>{item.name}</h2><p>在 {item.count} 天出现过 · {item.weekdays.map((i) => weekdays[i]).join("、")} {item.clock && ` · 通常在 ${item.clock} 左右`}</p>
      <ol>{item.actions.map((a) => <li key={a.deviceId}>{devices.find((d) => d.deviceId === a.deviceId)?.name}　{describe(a.values, registry)}</li>)}</ol>
      <details><summary>查看近期依据</summary>{item.evidence.map((e) => <p key={e.at}>{stamp(e.at)} · {e.user}</p>)}</details>
      <div className="house-actions"><button className="primary" disabled={busy} onClick={() => setEditing(item)}>编辑并保存</button>
        <button disabled={busy} onClick={() => review(item, "later")}>明天再看</button>
        <button disabled={busy} onClick={() => review(item, "ignore")}>忽略此组合</button></div>
    </section>)}
    <LearningExamples registry={registry} edit={setEditing} busy={busy} />
    {editing && <SceneForm scene={{ name: editing.name, actions: editing.actions }} devices={devices} rooms={info.rooms}
      registry={registry} close={() => setEditing(null)} save={(scene) => review(editing, "save", scene)} />}
  </div>;
}
