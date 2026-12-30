import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, requestId } from "../api/client";
import { SpatialMap } from "./SpatialMap";
import { SceneForm } from "./SceneForm";
import { candidateLabel, eligibleDevice } from "./deviceEligibility";
import { capabilityLabel, capabilityValue, mismatchMessage } from "./deviceFeedback";
import { ErrorNotice, Field } from "./ui";
import { observeVisible } from "../stores/useDevices";

const stateSources = {
  snapshot: "设备快照",
  physical: "现场回报",
  physical_snapshot: "重连核实现场变化",
  receipt: "命令回报",
};

const commandSources = {
  manual: "手动控制", "scene-manual": "手动场景", "scene-schedule": "定时场景",
  "scene-sensor": "传感器场景", "scene-legacy": "场景", assistant: "家庭管家",
  preference: "个人偏好", environment: "环境策略", guard: "静默守护",
};

function connectionStatus(device) {
  if (!device.mapping) return "待关联";
  if (!device.online) return "离线 · 待核实";
  return device.ready ? "已核实" : "待核实";
}

function deviceConfirmation(device, registry) {
  const values = device.values ?? {};
  const details = [];
  if ("power" in values) details.push(values.power ? "开" : "关");
  if ("locked" in values) details.push(values.locked ? "已上锁" : "已解锁");
  for (const [key, value] of Object.entries(values)) {
    if (key === "power" || key === "locked") continue;
    details.push(capabilityLabel(registry, key) + " " + capabilityValue(value, device.capabilities[key]?.unit));
  }
  return details.length ? "最后确认" + details.join(" · ") : "尚无回报";
}

function reportTime(time) {
  return time ? new Date(time * 1000).toLocaleString() : "未记录";
}

function StateHistory({ logs, capabilities, registry }) {
  if (logs === null) return <p>正在读取历史…</p>;
  const rows = logs.slice(-30);
  if (!rows.length) return <p>尚无回报</p>;
  const keys = [...new Set(rows.flatMap((row) => Object.keys(row.values)))].filter((key) => !capabilities || key in capabilities);
  return <div className="state-history">
    {keys.map((key) => {
      const points = rows.filter((row) => Number.isFinite(row.values[key]));
      if (!points.length) return null;
      const label = capabilityLabel(registry, key);
      const unit = (capabilities?.[key] ?? registry?.[key])?.unit;
      const values = points.map((row) => row.values[key]);
      const lower = Math.min(...values), upper = Math.max(...values);
      const first = points[0].at, last = points.at(-1).at;
      const positions = points.map((row) => [
        last === first ? 150 : 8 + 284 * (row.at - first) / (last - first),
        upper === lower ? 37 : 64 - 54 * (row.values[key] - lower) / (upper - lower),
      ]);
      return <figure key={key}>
        <figcaption>{label} · {capabilityValue(lower, unit)}{lower !== upper && " 至 " + capabilityValue(upper, unit)}</figcaption>
        <svg viewBox="0 0 300 74" role="img" aria-label={label + "历史曲线"}>
          <path d="M 8 64 H 292" className="history-axis" />
          <polyline points={positions.map((point) => point.join(",")).join(" ")} />
          {positions.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="3">
            <title>{reportTime(points[i].at)} · {capabilityValue(values[i], unit)}</title>
          </circle>)}
        </svg>
        <details>
          <summary>查看{label}曲线数据</summary>
          <ul>{points.map((row, i) => <li key={i}>{reportTime(row.at)} · {capabilityValue(row.values[key], unit)}</li>)}</ul>
        </details>
      </figure>;
    })}
    <ul aria-label="状态回报记录">
      {rows.toReversed().map((row, i) => (
        <li key={i}>{reportTime(row.at)} · {stateSources[row.source] ?? "设备回报"} ·{" "}
          {keys.filter((key) => key in row.values).map((key) => capabilityLabel(registry, key) + " " +
            capabilityValue(row.values[key], (capabilities?.[key] ?? registry?.[key])?.unit)).join("，")}
          {row.seq != null && " · 版本 " + row.seq}
          {row.username && " · 发起账号 " + row.username}
          {row.commandSource && " · " + (commandSources[row.commandSource] ?? "发起方式未记录")}
        </li>
      ))}
    </ul>
  </div>;
}

const grantActions = { grant: "添加授权", revoke: "撤销授权", clear: "清除授权" };
const grantResults = { success: "成功", denied: "已拒绝", failed: "失败" };
const grantKinds = { room: "房间", device: "设备", scene: "场景" };

function GrantHistory({ call, grants }) {
  const [open, setOpen] = useState(false);
  const [revision, refresh] = useState(0);
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    let active = true;
    setRows(null);
    setError("");
    call("house/grant-history")
      .then((records) => { if (active) setRows(records); })
      .catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [call, grants, open, revision]);
  return <details className="equipment-disclosure" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>授权变更记录</summary>
    <button type="button" onClick={() => refresh(revision + 1)}>刷新记录</button>
    <ErrorNotice error={error} />
    {!rows && !error && <p role="status">正在读取授权记录…</p>}
    {rows?.length === 0 && <p>暂无授权变更记录</p>}
    {rows?.length > 0 && <ol className="grant-history" aria-label="授权变更记录" tabIndex={0}>
      {rows.map((row, index) => <li key={index}>
        <strong>{grantActions[row.action] ?? "操作未记录"} · {grantResults[row.result] ?? "结果未记录"}</strong>
        <div>操作人 {row.operator ?? "未记录"} · 成员 {row.username ?? "未记录"}</div>
        <div>{row.action === "clear" ? "该成员的全部授权" : <>
          {grantKinds[row.kind] ?? "目标"} {row.targetName ?? row.target ?? "未记录"}
          {row.targetName && row.target && <small className="service-meta">（{row.target}）</small>}
        </>}</div>
        <small className="service-meta">时间 {reportTime(row.createdAt)}</small>
      </li>)}
    </ol>}
  </details>;
}

const runStatus = { rejected: "预检拒绝", running: "执行中", success: "全部成功",
  partial: "部分完成", incomplete: "全部未完成", restricted: "部分结果已失去查看权限" };
const actionStatus = { ok: "已确认", denied: "服务端已拦截", failed: "设备已收到命令并拒绝执行",
  mismatch: "已记录实际状态，未达到目标",
  skipped: "已跳过", waiting: "等待执行", pending: "处理中", sent: "已下发", timeout: "超时未确认" };

function SceneRun({ result, registry }) {
  return <div className="scene-result">
    <p role="status"><strong>{runStatus[result.status]}</strong>
      {" · "}{({ manual: "手动", sensor: "传感器", schedule: "定时" })[result.source] ?? "来源未记录"}
      {" · "}{result.username} · {reportTime(result.created)}</p>
    {result.definition?.name && <p>当时场景：{result.definition.name}</p>}
    {result.rejection && <p>{result.rejection.message}</p>}
    {result.firstStatus && <p>首次结果：{runStatus[result.firstStatus]} · {reportTime(result.firstFinishedAt)}</p>}
    {result.actions.map((action) => <p key={action.id}>
      {action.name} · {actionStatus[action.status]}
      {action.values && (action.status === "mismatch" ? " · 目标 " : " · ") + Object.entries(action.values).map(([key, value]) =>
        capabilityLabel(registry, key) + " " + capabilityValue(value, registry?.[key]?.unit)).join("，")}
      {action.reason && " · " + action.reason}
      {action.timeoutAt && " · 超时记录 " + reportTime(action.timeoutAt)}
      {action.confirmedAt && <small className="scene-receipt">
        回执 {reportTime(action.confirmedAt)}
        {action.status === "mismatch" && " · 实际"}
        {Object.entries(action.confirmedValues ?? {}).map(([key, value]) => " · " +
          capabilityLabel(registry, key) + " " + capabilityValue(value, registry?.[key]?.unit))}
      </small>}
    </p>)}
  </div>;
}

function ActionMap({ actions, registry, devices, running, created }) {
  const [now, tick] = useState(Date.now()/1000);
  const waiting = actions.some(a => a.status === 'waiting');
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(()=>tick(Date.now()/1000), 1000);
    return () => clearInterval(timer);
  },[waiting]);
  const entries = actions.map((a,i)=>{
    const device = devices.find(d=>d.deviceId===a.deviceId);
    const describe = values => Object.entries(values ?? {}).map(([key,value])=>
      capabilityLabel(registry,key)+' '+capabilityValue(value,registry?.[key]?.unit)).join('，');
    const target = describe(a.values) || (a.climate ? '按温度策略调节' : '按场景设置');
    const last = Object.fromEntries(Object.keys(a.values ?? {}).filter(k=>device?.values?.[k]!=null).map(k=>[k,device.values[k]]));
    const status = a.status === 'waiting' && a.due > now ? '等待 '+Math.ceil(a.due-now)+' 秒' : actionStatus[a.status];
    const short = running ? status : (a.delay ? a.delay+' 秒后 · ' : '') + target;
    const details = [target, running ? status : a.delay ? '延时 '+a.delay+' 秒' : '立即执行', a.reason,
      a.confirmedAt ? '本次回执 '+describe(a.confirmedValues) : describe(last) && '上次确认 '+describe(last)];
    return {id:a.id ?? i, deviceId:a.deviceId, name:a.name ?? device?.name, short,
      text: details.filter(Boolean).join(' · '), ok:a.status==='ok', warn:['timeout','denied','failed','skipped'].includes(a.status)};
  });
  return <SpatialMap title={running ? '本轮执行 · '+reportTime(created) : '场景动作 · 尚未执行'} entries={entries} />;
}

function SceneCard({ scene, call, edit, registry, devices, expanded, expand, initialRun }) {
  const [targets,setTargets] = useState(null);
  useEffect(()=>{
    if (!expanded) return;
    let alive = true;
    setTargets(null);
    call('scenes/'+scene.id+'/targets').then(data=>{if(alive) setTargets(data);})
      .catch(e=>{if(alive)setError(e.message);});
    return ()=>{alive=false;};
  },[expanded,scene.id,call]);
  const [history, setHistory] = useState(null);
  const [historyOpen, showHistory] = useState(false);
  const [run, setRun] = useState(initialRun ?? null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!expanded || (!run && !historyOpen)) return;
    let active = true;
    const stop = observeVisible(async () => {
      try {
        if (historyOpen) {
          const rows = await call("scenes/" + scene.id + "/runs");
          if (active) setHistory(rows);
        }
        if (run) {
          const detail = await call("scene-runs/" + run);
          if (active) setResult(detail);
        }
      } catch (failure) {
        if (!active) return;
        setResult(null);
        setHistory(null);
        setError(failure.message);
      }
    }, historyOpen ? 2000 : 800);
    return () => { active = false; stop(); };
  }, [run, historyOpen, scene.id, call, expanded]);
  async function start() {
    expand();
    setError("");
    setBusy(true);
    setResult(null);
    setRun(null);
    try {
      setRun((await call("scenes/" + scene.id + "/runs", "POST")).id);
    } catch (failure) {
      if (failure.detail?.runId) setRun(failure.detail.runId);
      else setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <article className="scene-card">
    <div className="scene-list-actions">
      <button className="scene-name" aria-expanded={expanded} onClick={()=>{ setRun(null); setResult(null); showHistory(false); expand(!expanded || !!run); }}>{scene.name}</button>
      <button className="primary" disabled={busy || result?.status==='running'} onClick={start}>运行{scene.name}</button>
      {edit && <button aria-label={"编辑场景 " + scene.name} onClick={edit}>编辑</button>}
      <button aria-expanded={expanded && historyOpen} aria-label={"运行历史 " + scene.name}
        onClick={() => {expand();showHistory(!expanded || !historyOpen);}}>运行历史</button>
    </div>
    <ErrorNotice error={error} />
    {expanded && !run && !busy && targets && <>
      {targets.restricted && <p>仅显示有权查看的设备动作。</p>}
      <ActionMap actions={targets.actions} registry={registry} devices={devices} />
    </>}
    {expanded && historyOpen && <div className="scene-history">
      {history?.length === 0 && <p>暂无运行记录</p>}
      {history?.map((item) => <button key={item.id} aria-pressed={run === item.id}
        onClick={() => { setResult(item); setRun(item.id); setError(""); }}>
        {reportTime(item.created)} · {runStatus[item.status]} · {item.id.slice(-6)}
      </button>)}
    </div>}
    {expanded && result && <><ActionMap key={result.id} running created={result.created} actions={result.actions} registry={registry} devices={devices} /><SceneRun result={result} registry={registry} /></>}
  </article>;
}

export function Control({ device, house, registry, hideId = false }) {
  const [error, setError] = useState(""),
    [status, setStatus] = useState(""),
    [logs, setLogs] = useState(null);
  const [historyOpen, showHistory] = useState(false);
  const request = useRef(null);
  const [pending, setPending] = useState(null);
  const readable = Object.keys(device?.capabilities || {})
    .sort()
    .join(",");
  const labels = {
    ok: "设备已确认",
    pending: "处理中",
    sent: "已下发，等待回报",
    denied: "已拒绝",
    timeout: "超时，结果未确认",
    failed: "执行失败",
  };
  function showResult(result) {
    if (result.status === "mismatch") {
      setStatus(mismatchMessage(result.values, result.confirmedValues, registry));
      setError("");
    } else {
      setStatus(labels[result.status]);
      setError(result.reason ?? "");
    }
  }
  useEffect(() => {
    if (!pending || !device) return;
    let active = true;
    async function check() {
      try {
        const r = await api(
          "devices/" + device.deviceId + "/commands/" + pending,
          { house },
        );
        if (active) {
          showResult(r);
          if (!["pending", "sent"].includes(r.status)) setPending(null);
        }
      } catch (e) {
        if (active) {
          setError(e.message);
          setPending(null);
        }
      }
    }
    check();
    const timer = setInterval(check, 450);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [pending, house, device?.deviceId, readable]);
  useEffect(() => {
    let active = true;
    if (historyOpen && device)
      api("devices/" + device.deviceId + "/state-logs", { house })
        .then((rows) => {
          if (active) setLogs(rows);
        })
        .catch(() => {
          if (active) setLogs([]);
        });
    return () => {
      active = false;
    };
  }, [house, historyOpen, device?.deviceId, device?.confirmedAt, readable]);
  if (!device) return <p>当前账号没有这台设备的可用状态。</p>;
  const sharedProgress = device.processing && !pending;
  const visibleStatus = sharedProgress ? labels.pending : status;
  async function send(values, retry = false) {
    try {
      if (!retry) request.current = { requestId: requestId(), values };
      const r = await api(
        "devices/" + encodeURIComponent(device.deviceId) + "/commands",
        { method: "POST", house, body: { ...request.current, retry } },
      );
      showResult(r);
      if (["pending", "sent"].includes(r.status))
        setPending(request.current.requestId);
    } catch (e) {
      setError(e.message);
      setStatus("");
    }
  }
  return (
    <section className="control">
      <h3>{device.name}</h3>
      {!hideId && device.note && <p className="ledger-note">{device.note}</p>}
      {!hideId && <small>{device.deviceId}</small>}
      <p>
        {connectionStatus(device)}{" "}
        ·{" "}
        {device.confirmedAt
          ? "最后回报 " +
            reportTime(device.confirmedAt)
          : "尚无回报"}
      </p>
      {Object.entries(device.capabilities).map(([key, c]) => {
        const value = device.values?.[key];
        const label = capabilityLabel(registry, key);
        return (
          <div className="cap-row" key={key}>
            <b>{label}</b>{" "}
            <span>{capabilityValue(value, c.unit)}</span>
            {c.access === "readWrite" && (
              <fieldset disabled={!device.enabled || !device.ready}>
                {c.valueType === "boolean" ? (
                  <button onClick={() => send({ [key]: !value })}>
                    {value ? "关闭" : "开启"}
                    {label}
                  </button>
                ) : (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const v = new FormData(e.currentTarget).get("value");
                      send({ [key]: c.valueType === "number" ? Number(v) : v });
                    }}
                  >
                    {c.valueType === "enum" ? (
                      <select name="value" aria-label={label}>
                        {c.options.map((o) => (
                          <option key={o}>{o}</option>
                        ))}
                      </select>
                    ) : (
                      <input
                        name="value"
                        aria-label={label}
                        type="number"
                        step="any"
                        required
                        min={c.min}
                        max={c.max}
                        placeholder={String(value ?? "")}
                      />
                    )}
                    <button>设置{label}</button>
                  </form>
                )}
              </fieldset>
            )}
          </div>
        );
      })}
      {request.current && (
        <button onClick={() => send(null, true)}>
          {status === "执行失败" ? "重试原请求" : "查询原请求"}
        </button>
      )}{" "}
      {visibleStatus && <span role="status">{visibleStatus}</span>}
      <ErrorNotice error={sharedProgress ? "" : error} />
      <button onClick={() => showHistory(!historyOpen)}>
        {historyOpen ? "收起历史" : "查看状态历史"}
      </button>
      {historyOpen && <StateHistory logs={logs} capabilities={device.capabilities} registry={registry} />}
    </section>
  );
}

export function Equipment({ info, devices, onChange, registry, rooms = [], pendingCount = 0, openLedger, view = "equipment", go, focusedDevice, initialScene, initialRun }) {
  const house = info.houseId,
    manage = info.role === "admin";
  const equipment = view === 'equipment';
  const gatewayPage = view === 'gateway';
  const scenesPage = view === 'scenes';
  const [expanded, expand] = useState(initialScene);
  const availableDevices = devices.filter(eligibleDevice);
  const placed = devices.filter((d) => d.enabled && d.placed);
  const [simulating, setSimulating] = useState(false);
  const [replaceOffline, setReplaceOffline] = useState(false);
  const offline = placed.filter((d) => d.mapping && !d.online);
  const [gateway, setGateway] = useState(null),
    [members, setMembers] = useState([]),
    [grants, setGrants] = useState([]);
  const [scenes, setScenes] = useState([]),
    [copies, setCopies] = useState([]);
  const [archived, setArchived] = useState(null);
  const [sceneEditor, setSceneEditor] = useState(null);
  const [addingExamples, setAddingExamples] = useState(false);
  const [selected, select] = useState(focusedDevice ?? null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const call = useCallback(
    (path, method = "GET", body) => api(path, { house, method, body }),
    [house],
  );
  const refresh = useCallback(async (includeManagement = true, active = () => true) => {
    const [g, s] = await Promise.all([equipment || gatewayPage ? call("house/gateway") : null, scenesPage || view === "members" ? call("scenes") : []]);
    if (!active()) return;
    setGateway(g);
    setScenes(s);
    if (includeManagement && manage && ["members", "backup"].includes(view)) {
      const [team, access, backups] = await Promise.all([
        call("houses/" + house + "/members"),
        call("house/grants"),
        view === "backup" ? call("house/backups") : [],
      ]);
      if (active()) {
        setMembers(team.members);
        setGrants(access);
        setCopies(backups);
      }
    }
  }, [call, house, manage, view, equipment, gatewayPage, scenesPage]);
  useEffect(() => {
    let active = true;
    let first = true;
    const stop = observeVisible(async () => {
      try {
        await refresh(first, () => active);
      } catch (failure) {
        if (active && first) setError(failure.message);
      } finally {
        first = false;
      }
    });
    return () => {
      active = false;
      stop();
    };
  }, [refresh]);
  async function act(task) {
    setError("");
    setNotice("");
    try {
      await task();
      await refresh();
      onChange();
    } catch (e) {
      setError(e.message);
    }
  }
  function form(e, task) {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.currentTarget));
    act(() => task(data));
  }
  const options = devices.map((d) => (
    <option key={d.deviceId} value={d.deviceId}>
      {[d.name, info.rooms.find((room) => room.roomId === d.roomId)?.name, d.note, d.deviceId.slice(-6)].filter(Boolean).join(" · ")}
    </option>
  ));
  async function simulate() {
    if (simulating) return;
    setSimulating(true);
    try {
      await act(async () => {
        const result = await call("house/gateway/simulate", "POST", {
          replaceOffline: gateway?.online && replaceOffline ? offline.map((d) => d.mapping) : [],
        });
        setReplaceOffline(false);
        setNotice(`本次新增 ${result.added} 台模拟电器，跳过 ${result.skipped} 台。设备状态会自动更新。`);
      });
    } finally { setSimulating(false); }
  }
  async function sync() {
    const r = await call("house/gateway/sync", "POST");
    setNotice(r.synced ? "已同步本次清单" : "清单待同步");
  }
  async function addExamples() {
    if (addingExamples) return;
    setAddingExamples(true);
    try {
      await act(async () => {
        const { added, existing, unavailable } = await call("house/scene-examples", "POST");
        setNotice([
          added.length > 0 && `已添加 ${added.length} 个示例场景，点击名称可预览动作。`,
          existing.length > 0 && `已保留 ${existing.length} 个同名场景。`,
          unavailable.length > 0 && `未添加「${unavailable.join("」「")}」，请检查参考户型中的设备是否已布放、启用并接入。`,
        ].filter(Boolean).join(" "));
      });
    } finally { setAddingExamples(false); }
  }
  async function openScene(id) {
    setError("");
    try {
      setSceneEditor(await call("scenes/" + id));
    } catch (failure) {
      setError(failure.message);
    }
  }
  async function saveScene(definition) {
    const id = sceneEditor.id;
    await call(id ? "scenes/" + id : "scenes", id ? "PUT" : "POST", definition);
    setSceneEditor(null);
    expand(null);
    setNotice("已保存场景「" + definition.name + "」");
    try {
      await refresh();
    } catch (failure) {
      setError(failure.message);
    }
  }
  const grantOptions = [
    ["设备", "device", availableDevices.map((device) => [device.deviceId,
      candidateLabel(device, info.rooms)])],
    ["房间", "room", rooms.map((room) => [room.roomId, room.name])],
    ["场景", "scene", scenes.map((scene) => [scene.id, scene.name])],
  ];
  function grantName(grant) {
    const group = grantOptions.find(([, kind]) => kind === grant.kind);
    const option = group?.[2].find(([id]) => id === grant.target);
    if (option) return option[1];
    return (grant.kind === "device" ? devices.find((device) => device.deviceId === grant.target)?.name
      : info.rooms.find((room) => room.roomId === grant.target)?.name) ?? "目标已不可用";
  }
  const memberAuthorization = manage && view === "members" && (
    <section className="service-card">
      <h2>成员授权</h2>
      <form
        className="equipment-form"
        onSubmit={(e) =>
          form(e, async (v) => {
            const [kind, target] = JSON.parse(v.scope);
            await call("grants", "POST", {
              username: v.username,
              kind,
              target,
            });
            const name = grantName({ kind, target });
            setNotice(kind === "scene"
              ? "已将场景「" + name + "」分配给 " + v.username + "，授权已生效。"
              : "已为 " + v.username + " 添加「" + name + "」授权。");
          })
        }
      >
        <Field label="授权成员"><select name="username" defaultValue="" required>
          <option value="" disabled>请选择成员</option>
          {members.map((member) => <option key={member.username}>{member.username}</option>)}
        </select></Field>
        <Field label="授权目标"><select name="scope" defaultValue="" required>
          <option value="" disabled>请选择目标</option>
          {grantOptions.map(([label, kind, choices]) => choices.length > 0 &&
            <optgroup key={kind} label={label}>
              {choices.map(([id, name]) => <option key={id} value={JSON.stringify([kind, id])}>
                {name}
              </option>)}
            </optgroup>)}
        </select></Field>
        <button disabled={!members.length || !grantOptions.some(([, , choices]) => choices.length)}>添加授权</button>
      </form>
      {grants.map((g) => (
        <p key={g.id}>
          {g.username} · {grantName(g)}
          {!grantOptions.some(([, kind, choices]) => kind === g.kind && choices.some(([id]) => id === g.target)) &&
            <span className="service-meta"> · 当前不可用 </span>}{" "}
          <button
            onClick={() => act(() => call("grants/" + g.id, "DELETE"))}
          >
            撤销授权
          </button>
        </p>
      ))}
      <GrantHistory call={call} grants={grants} />
    </section>
  );
  return (
    <div className="access-page equipment equipment-full">
      <ErrorNotice error={error} />
      <p role="status">{notice}</p>
      {(equipment || gatewayPage) && manage && (
        <section className="service-card">
          <div className="equipment-card-head">
            <div>
              <h2>本屋网关</h2>
              <p className="service-meta">
                {gateway?.binding
                  ? !gateway.online ? "正在等待网关连接" : gateway.count === null
                    ? "清单待同步"
                    : gateway.count + " 台电器 · 网关尾号 " + gateway.gatewayId.slice(-6)
                  : gateway ? "尚未绑定" : "正在读取网关…"}
              </p>
            </div>
            {gateway?.binding && <button className="primary" onClick={() => act(sync)}>同步清单</button>}
          </div>
          {equipment && gateway?.simulator && <div className="simulation-setup">
            <div>
              <strong>户型测试 · 已就绪 {placed.filter((d) => d.ready).length} / {placed.length} 台</strong>
              <p className="service-meta">{gateway.binding ? "沿用本屋网关，补齐户型中已启用的模拟电器，自动同步状态。" : "为本屋创建独立模拟网关并接入户型中的电器，无需配对码。"}</p>
              {gateway.online && offline.length > 0 && <label className="scene-check">
                <input type="checkbox" checked={replaceOffline} disabled={simulating} onChange={(e) => setReplaceOffline(e.target.checked)} />
                也替换 {offline.length} 台离线电器的旧关联（{offline.map((d) => d.name).join("、")}）
              </label>}
              {!placed.length && <p className="service-meta">先在「编辑户型」布放电器，或导入参考户型。</p>}
              {placed.some((d) => !d.roomId) && <p className="service-meta">未分房的电器可以单独开关。要测试房间环境，请先将它放入房间。</p>}
            </div>
            <button className="primary" disabled={simulating || !placed.length || (gateway.binding && (!gateway.online || gateway.count === null))}
              onClick={simulate}>{simulating ? "正在接入…" : "一键接入模拟电器"}</button>
          </div>}
          {equipment && pendingCount > 0 && <button onClick={openLedger}>去台账处理 {pendingCount} 台待处理设备</button>}
          {equipment ? <button onClick={()=>go("gateway")}>管理网关</button> : <details className="equipment-disclosure" open>
            <summary>{gateway?.binding ? "网关设置" : "绑定网关"}</summary>
            <p className="service-meta">一台网关只绑定一套房。需要手动配对时，在网关现场面板选择未绑定的网关，或点击「新建网关并生成配对码」。</p>
            <form
              className="equipment-form equipment-form-single"
              onSubmit={(e) =>
                form(e, async (v) => {
                  await call("house/gateway/replace", "POST", v);
                })
              }
            >
              <Field label="新网关现场码">
                <input name="pairingCode" required />
              </Field>
              <button className={gateway?.binding ? undefined : "primary"}>绑定替换网关</button>
            </form>
            {gateway?.binding && (
              <button
                onClick={() =>
                  act(async () => {
                    await call("house/gateway", "DELETE");
                  })
                }
              >
                解绑网关
              </button>
            )}
          </details>}
          {gatewayPage && <button onClick={()=>go("equipment")}>接入设备</button>}
        </section>
      )}
      {equipment && <section className="service-card">
        <h2>设备清单</h2>
        {devices.length === 0 ? <p className="service-meta equipment-empty">暂无可用设备</p> : (
          <div className="equipment-device-layout">
            <div className="equipment-device-list" role="group" aria-label="选择设备">
              {devices.map((d) => (
                <button key={d.deviceId} aria-pressed={selected === d.deviceId} onClick={() => select(d.deviceId)}>
                  <b>{d.name}</b>{" "}
                  <small>{[info.rooms.find((room) => room.roomId === d.roomId)?.name || "未分房", d.note, "尾号 " + d.deviceId.slice(-6)].filter(Boolean).join(" · ")}</small>
                  <span>{connectionStatus(d)} · {deviceConfirmation(d, registry)}
                    {d.processing && <small>处理中</small>}
                    {d.confirmedAt && <small>{reportTime(d.confirmedAt)}</small>}
                  </span>
                </button>
              ))}
            </div>
            {selected && devices.some(d=>d.deviceId===selected) ? (
              <Control
                key={selected}
                device={devices.find((d) => d.deviceId === selected)}
                house={house}
                registry={registry}
              />
            ) : <p className="service-meta equipment-device-placeholder">选择一台设备查看状态和控制选项。</p>}
          </div>
        )}
        {manage && (
          <details className="equipment-disclosure">
            <summary>按逻辑编号查询历史</summary>
            <form
              className="equipment-form equipment-form-single"
              onSubmit={(e) =>
                form(e, async (v) => {
                  setArchived(null);
                  setArchived(
                    await call(
                      "devices/" +
                        encodeURIComponent(v.deviceId) +
                        "/state-logs",
                    ),
                  );
                })
              }
            >
              <Field label="历史设备编号">
                <input name="deviceId" required />
              </Field>
              <button>查询历史回报</button>
            </form>
            {archived && <StateHistory logs={archived} registry={registry} />}
          </details>
        )}
      </section>}
      {memberAuthorization}
      {scenesPage && <section className="service-card">
        <div className="row"><h2>我的场景</h2>{manage && <button onClick={()=>go("members")}>成员授权</button>}</div>
        {!scenes.length && <p className="service-meta equipment-empty">暂无已保存场景</p>}
        <div className="equipment-scene-actions">
          {scenes.map((scene) => (
            <SceneCard key={scene.id} scene={scene} call={call} registry={registry} devices={devices}
              expanded={scene.id===expanded} expand={(show=true)=>expand(show?scene.id:null)} initialRun={scene.id===initialScene?initialRun:null}
              edit={manage ? () => openScene(scene.id) : undefined} />
          ))}
        </div>
        {manage && <>
          <div className="house-actions">
            <button onClick={() => setSceneEditor({})}
              disabled={!availableDevices.some((device) => device.enabled && Object.values(device.capabilities).some((cap) => cap.access === "readWrite"))}>新建场景</button>
            <button disabled={addingExamples} onClick={addExamples}>{addingExamples ? "正在添加…" : "添加示例场景"}</button>
          </div>
          <p className="service-meta">示例使用参考户型中的设备，保留同名场景。添加后需手动运行。回家温控需先在网关上报客厅的室内外温度和湿度。</p>
        </>}
        {sceneEditor && <SceneForm scene={sceneEditor} devices={devices} rooms={rooms} registry={registry}
          save={saveScene} close={() => setSceneEditor(null)} />}
      </section>}
      {view==='backup' && manage && (
        <details open className="service-card equipment-management">
          <summary>同屋业务备份</summary>
          <button onClick={() => act(() => call("house/backups", "POST"))}>
            创建备份
          </button>
          {copies.map((id) => (
            <p key={id}>
              {id.slice(-10)}{" "}
              <button
                onClick={() =>
                  act(async () => {
                    await call("house/backups/" + id + "/restore", "POST");
                    setNotice("业务数据已恢复，等待网关核实");
                  })
                }
              >
                恢复此备份
              </button>
            </p>
          ))}
        </details>
      )}
    </div>
  );
}
