import React, { useEffect, useState } from "react";
import { ArrowUpRight, CalendarDays, House, ShieldCheck, Sparkles } from "lucide-react";
import { api } from "../api/client";
import { observeVisible } from "../stores/useDevices";
import { describe, stamp, statuses } from "./Household";
import { ErrorNotice } from "./ui";
import { SpatialMap } from "./SpatialMap";

function useReport(house, path, interval = 10000, revision = 0) {
  const [report, setReport] = useState({});
  useEffect(() => {
    if (!path) return;
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const data = await api(path, { house });
        if (active) setReport({ data });
      } catch (e) { if (active) setReport({ error: e.message }); }
    }, interval);
    return () => { active = false; stop(); };
  }, [house, path, interval, revision]);
  return report;
}

function groupRows(rows, key) {
  const groups = new Map();
  for (const row of rows) {
    const id = key(row);
    if (groups.has(id)) groups.get(id).times++;
    else groups.set(id, { ...row, times: 1 });
  }
  return [...groups.values()];
}

export function Briefing({ info, devices, registry, go, locate, ask }) {
  const { houseId: house, role, username } = info;
  const [revision, refresh] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const {data: guard, error: guardError} = useReport(house, "guard");
  const {data: report, error: feedError} = useReport(house, "house/briefing", 10000, revision);
  const {data: agenda, error: plansError} = useReport(house, "house/plans", 30000);
  const {data: ideas, error: ideaError} = useReport(house, role === "admin" ? "house/learning" : null, 60000);
  const issues = groupRows((guard?.events || []).filter(e=>e.reminded && !e.solvedAt && !e.archived && !e.kept), e=>e.kind + e.deviceId);
  const activity = groupRows((report?.items || []).filter(r=>r.category !== "guard"), r=>
    r.category === 'state' && r.source !== 'physical' ? 'reports/'+Math.floor(r.at/60) :
      JSON.stringify([r.category,r.deviceId,r.detail,r.status,r.username,r.requested]));
  const batch = r => r.category === 'state' && r.times > 1 && r.source !== 'physical';
  function headline(r) {
    if (batch(r)) return '收到 ' + r.times + ' 条设备状态回报';
    const values = r.category === 'command' ? r.requested : r.confirmed;
    const detail = Object.keys(values).length ? describe(values, registry) : r.detail;
    return [r.roomName,r.deviceName,detail].filter(Boolean).join(' · ');
  }
  const next = agenda?.items || [];
  const online = devices.filter(d=>d.online).length;
  const summary = !guard ? (guardError ? "守护状态暂不可用" : "正在查看家中情况…") : issues.length ? "有 " + issues.length + " 项提醒需要查看" :
    guard.confirmation ? "离家前，请确认家中无人" : guard.trip ? "离家守护中" : guard.hint ? "到了常用离家时段" : "目前没有待处理的守护提醒";
  async function markRead() {
    setSaving(true);
    setError("");
    try {
      await api("house/briefing/read", {house, method:"POST", body:{asOf:report.asOf}});
      refresh(n=>n+1);
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }
  return <div className="briefing">
    <section className={'welcome' + (issues.length ? ' attention' : '')}>
      <div><small><Sparkles size={16}/>家庭管家　/　{username}</small><h1>{summary}</h1>
        <p>{guard?.trip ? "离家守护中" : "当前房屋"}　·　{devices.length ? online+" / "+devices.length+" 台设备在线" : "暂无可见设备"}</p></div>
      <button onClick={()=>go(issues.length ? "alerts" : "guard")}><ShieldCheck size={17}/>{issues.length ? "处理提醒" : "查看守护"}</button>
    </section>
    <ErrorNotice error={guardError}/>
    <div className="brief-columns"><div>
      {!!issues.length && <section className="service-card">
        <h2>优先关注</h2>
        {issues.slice(0,3).map(e=><button key={e.id} className="brief-row urgent" onClick={()=>go("alerts",e)}>
          <span><b>{[e.room,e.name].filter(Boolean).join(' · ')}{e.times>1 && ' × '+e.times}</b><small>{e.reason}</small></span><ArrowUpRight/></button>)}
        <SpatialMap title="提醒位置" compact entries={issues.map(e=>({...e, text:e.reason, warn:true}))} onPick={e=>locate(e.deviceId)}/>
      </section>}
      {(guard?.confirmation || guard?.hint || !!ideas?.length || ideaError || (!devices.length && role==='admin')) && <section className="service-card">
        <h2>管家建议</h2><ErrorNotice error={ideaError}/>
        {(guard?.confirmation || guard?.hint) && <button className="brief-row" onClick={()=>go('guard')}>{guard.confirmation?'确认家中无人后开启守护':'准备出门了？查看离家清单'}<ArrowUpRight/></button>}
        {!devices.length && role==='admin' && <button className="brief-row" onClick={()=>go('layout')}>从绘制或导入户型开始<ArrowUpRight/></button>}
        {ideas?.slice(0,2).map(i=><button className="brief-row" key={i.id} onClick={()=>go('learning')}><span><b>{i.name}</b><small>已有 {i.count} 天重复这组操作，可以保存为场景</small></span><ArrowUpRight/></button>)}
      </section>}
      <section className="service-card"><div className="row"><h2>家里发生了什么</h2><button onClick={()=>go('journal')}>全部记录</button></div>
        <ErrorNotice error={error || feedError}/>
        {report && <><p className="service-meta">{report.first ? '首次查看 · 近 24 小时' : '上次已读 '+stamp(report.since)+' 以来'}{report.more && ' · 仅列出最近 50 条中的动态'}</p>
          {!activity.length && <p>暂无新的日常动态</p>}
          {activity.slice(0,5).map(r=><button key={r.id} className="brief-row" onClick={()=>batch(r) ? go('journal') : r.sceneId ? go('scenes',r) : r.deviceId && devices.some(d=>d.deviceId===r.deviceId) ? locate(r.deviceId) : go(r.category==='plan'?'plans':'journal')}>
            <span><b>{headline(r)}</b><small>{stamp(r.at)}{!batch(r) && r.times>1 && ' · 共 '+r.times+' 次'}</small></span><span>{statuses[r.status] || r.status}</span></button>)}
          {!!activity.length && <button className="read-brief" disabled={saving} onClick={markRead}>将截至目前的动态全部标为已读</button>}</>}
      </section>
    </div><div>
      <section className="service-card"><h2><CalendarDays/>接下来</h2><ErrorNotice error={plansError}/>
        {agenda && !next.length && <p>暂无待执行的计划</p>}
        {next.slice(0,3).map(p=><button className="brief-row" key={p.id} onClick={()=>go('plans')}><span><b>{p.name}</b><small>{p.kind==='reserve' ? stamp(p.start)+' 至 '+stamp(p.end) : stamp(p.due)}</small>
          {!!p.conflicts?.length && <small>可能跳过 · {p.conflicts.join('，')}</small>}
          {p.pausedUntil > p.due && <small>已暂停至 {stamp(p.pausedUntil)}</small>}</span><ArrowUpRight/></button>)}
        <button onClick={()=>go('plans')}>管理家庭计划</button>
      </section>
      <section className="service-card"><h2><House/>我的家</h2>
        <button className="brief-row" onClick={()=>go('layout')}>查看房屋户型<ArrowUpRight/></button>
        <button className="brief-row" onClick={()=>go('scenes')}>使用场景<ArrowUpRight/></button>
        <button className="brief-row" onClick={ask}>查询或控制设备<ArrowUpRight/></button>
      </section>
    </div></div>
  </div>;
}
