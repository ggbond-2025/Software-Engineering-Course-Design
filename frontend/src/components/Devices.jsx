import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, requestId } from "../api/client";
import { Assistant } from "./Assistant";
import { SceneForm } from "./SceneForm";
import { ErrorNotice, Field } from "./ui";
import { observeVisible } from "../stores/useDevices";

const stateSources = {
  snapshot: "设备快照",
  physical: "现场回报",
  physical_snapshot: "重连核实现场变化",
  receipt: "命令回报",
};

function capabilityLabel(registry, key) {
  if (key === "power") return "开关";
  return registry?.[key]?.label ?? "设备属性";
}

function capabilityValue(value, unit) {
  if (value === undefined) return "尚无回报";
  if (typeof value === "boolean") return value ? "开启" : "关闭";
  return String(value) + (unit || "");
}

function connectionStatus(device) {
  if (!device.mapping) return "待关联";
  if (!device.online) return "离线 · 待核实";
  return device.ready ? "已核实" : "待核实";
}

function lastDeviceValue(device, registry) {
  const values = device.values ?? {};
  if ("power" in values) return values.power ? "开" : "关";
  if ("locked" in values) return values.locked ? "已上锁" : "已解锁";
  const key = Object.keys(values).find((name) => ["curtain", "cookingStage", "fridgeReading"].includes(name))
    ?? Object.keys(values)[0];
  return key ? capabilityLabel(registry, key) + " " + capabilityValue(values[key], device.capabilities[key]?.unit) : "";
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
        </li>
      ))}
    </ul>
  </div>;
}

const runStatus = { rejected: "预检拒绝", running: "执行中", success: "全部成功",
  partial: "部分完成", incomplete: "全部未完成", restricted: "部分结果已失去查看权限" };
const actionStatus = { ok: "已确认", denied: "服务端已拦截", failed: "设备已收到命令并拒绝执行",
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
      {action.values && " · " + Object.entries(action.values).map(([key, value]) =>
        capabilityLabel(registry, key) + " " + capabilityValue(value, registry?.[key]?.unit)).join("，")}
      {action.reason && " · " + action.reason}
      {action.timeoutAt && " · 超时记录 " + reportTime(action.timeoutAt)}
      {action.confirmedAt && <small className="scene-receipt">
        回执 {reportTime(action.confirmedAt)}
        {Object.entries(action.confirmedValues ?? {}).map(([key, value]) => " · " +
          capabilityLabel(registry, key) + " " + capabilityValue(value, registry?.[key]?.unit))}
      </small>}
    </p>)}
  </div>;
}

function SceneCard({ scene, call, edit, registry }) {
  const [history, setHistory] = useState(null);
  const [historyOpen, showHistory] = useState(false);
  const [run, setRun] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!run && !historyOpen) return;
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
  }, [run, historyOpen, scene.id, call]);
  async function start() {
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
      <button aria-disabled={busy} onClick={() => { if (!busy) start(); }}>运行{scene.name}</button>
      {edit && <button aria-label={"编辑场景 " + scene.name} onClick={edit}>编辑</button>}
      <button aria-expanded={historyOpen} aria-label={"运行历史 " + scene.name}
        onClick={() => showHistory(!historyOpen)}>运行历史</button>
    </div>
    <ErrorNotice error={error} />
    {historyOpen && <div className="scene-history">
      {history?.length === 0 && <p>暂无运行记录</p>}
      {history?.map((item) => <button key={item.id} aria-pressed={run === item.id}
        onClick={() => { setResult(item); setRun(item.id); setError(""); }}>
        {reportTime(item.created)} · {runStatus[item.status]} · {item.id.slice(-6)}
      </button>)}
    </div>}
    {result && <SceneRun result={result} registry={registry} />}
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
          setStatus(labels[r.status]);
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
  async function send(values, retry = false) {
    try {
      if (!retry) request.current = { requestId: requestId(), values };
      const r = await api(
        "devices/" + encodeURIComponent(device.deviceId) + "/commands",
        { method: "POST", house, body: { ...request.current, retry } },
      );
      setStatus(labels[r.status]);
      if (["pending", "sent"].includes(r.status))
        setPending(request.current.requestId);
      setError("");
    } catch (e) {
      setError(e.message);
      setStatus("");
    }
  }
  return (
    <section className="control">
      <h3>{device.name}</h3>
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
      {status && <span role="status">{status}</span>}
      <ErrorNotice error={error} />
      <button onClick={() => showHistory(!historyOpen)}>
        {historyOpen ? "收起历史" : "查看状态历史"}
      </button>
      {historyOpen && <StateHistory logs={logs} capabilities={device.capabilities} registry={registry} />}
    </section>
  );
}

export function Equipment({ info, devices, onChange, registry, view = "equipment" }) {
  const house = info.houseId,
    manage = info.role === "admin";
  const full = view === "equipment";
  const MemberAccess = full ? "details" : "section";
  const [pending, setPending] = useState([]),
    [gateway, setGateway] = useState(null),
    [members, setMembers] = useState([]),
    [grants, setGrants] = useState([]);
  const [scenes, setScenes] = useState([]),
    [copies, setCopies] = useState([]);
  const [archived, setArchived] = useState(null);
  const [sceneEditor, setSceneEditor] = useState(null);
  const [selected, select] = useState(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const call = useCallback(
    (path, method = "GET", body) => api(path, { house, method, body }),
    [house],
  );
  const refresh = useCallback(async (includeManagement = true, active = () => true) => {
    const [g, s] = await Promise.all([full ? call("house/gateway") : null, call("scenes")]);
    if (!active()) return;
    setGateway(g);
    setScenes(s);
    if (includeManagement && manage) {
      const [team, access, backups] = await Promise.all([
        call("houses/" + house + "/members"),
        call("house/grants"),
        full ? call("house/backups") : [],
      ]);
      if (active()) {
        setMembers(team.members);
        setGrants(access);
        setCopies(backups);
      }
    }
  }, [call, house, manage, full]);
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
      {d.name} · {d.deviceId.slice(-6)}
    </option>
  ));
  async function sync() {
    const r = await call("house/gateway/sync", "POST");
    setPending(r.pending);
    setNotice(r.synced ? "已同步本次清单" : "清单待同步");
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
    setNotice("已保存场景「" + definition.name + "」");
    try {
      await refresh();
    } catch (failure) {
      setError(failure.message);
    }
  }
  const memberAuthorization = manage && (
    <MemberAccess className={full ? "service-card equipment-management" : "service-card"}>
      {full ? <summary>成员授权</summary> : <h2>成员授权</h2>}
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
          })
        }
      >
        <select name="username" aria-label="授权成员">
          {members.map((m) => (
            <option key={m.username}>{m.username}</option>
          ))}
        </select>
        <select name="scope" aria-label="授权目标">
          {[
            ...devices.map((d) => ["device", d.deviceId, d.name]),
            ...info.rooms.map((r) => ["room", r.roomId, r.name]),
            ...(!full ? scenes.map((s) => ["scene", s.id, s.name]) : []),
          ].map(([k, id, l]) => (
            <option key={k + id} value={JSON.stringify([k, id])}>
              {l}
            </option>
          ))}
        </select>
        <button>添加授权</button>
      </form>
      {grants.filter((g) => !full || g.kind !== "scene").map((g) => (
        <p key={g.id}>
          {g.username} · {g.target}{" "}
          <button
            onClick={() => act(() => call("grants/" + g.id, "DELETE"))}
          >
            撤销授权
          </button>
        </p>
      ))}
    </MemberAccess>
  );
  return (
    <div className={full ? "access-page equipment equipment-full" : "access-page equipment equipment-embedded"}>
      <header className="service-title">
        <h1>{full ? "设备与网关" : "场景与授权"}</h1>
        {full && <p>{info.houses.find((row) => row.houseId === house)?.name} · {manage ? "管理员" : "普通成员"}</p>}
      </header>
      <ErrorNotice error={error} />
      <p role="status">{notice}</p>
      {full && manage && (
        <section className="service-card">
          <div className="equipment-card-head">
            <div>
              <h2>本屋网关</h2>
              <p className="service-meta">
                {gateway?.binding
                  ? gateway.count === null
                    ? "清单待同步"
                    : gateway.count + " 台电器"
                  : gateway ? "尚未绑定" : "正在读取网关…"}
              </p>
            </div>
            {gateway?.binding && <button className="primary" onClick={() => act(sync)}>同步清单</button>}
          </div>
          <details className="equipment-disclosure" open={!!gateway && !gateway.binding}>
            <summary>{gateway?.binding ? "网关设置" : "绑定网关"}</summary>
            <form
              className="equipment-form equipment-form-single"
              onSubmit={(e) =>
                form(e, async (v) => {
                  const r = await call("house/gateway/replace", "POST", v);
                  setPending(r.pending);
                })
              }
            >
              <Field label="新网关现场码">
                <input name="pairingCode" required />
              </Field>
              <button className={gateway?.binding ? undefined : "primary"}>绑定替换网关</button>
            </form>
            {devices.filter((d) => d.mapping).length > 1 && (
              <form
                className="equipment-form"
                onSubmit={(e) =>
                  form(e, async (v) => {
                    const previous = devices.find(
                        (d) => d.deviceId === v.original,
                      ),
                      target = devices.find((d) => d.deviceId === v.target);
                    await call("house/gateway/remap", "POST", {
                      deviceId: previous.deviceId,
                      previousMapping: previous.mapping,
                      childId: target.childId,
                      targetMapping: target.mapping,
                    });
                    await sync();
                  })
                }
              >
                <Field label="保留逻辑设备">
                  <select name="original">
                    {devices
                      .filter((d) => d.mapping)
                      .map((d) => (
                        <option value={d.deviceId} key={d.deviceId}>
                          {d.name}
                        </option>
                      ))}
                  </select>
                </Field>
                <Field label="改指现场电器">
                  <select name="target">
                    {devices
                      .filter((d) => d.mapping)
                      .map((d) => (
                        <option value={d.deviceId} key={d.deviceId}>
                          {d.name} · {d.childId.slice(-6)}
                        </option>
                      ))}
                  </select>
                </Field>
                <button>确认改指并释放原关联</button>
              </form>
            )}
            {gateway?.binding && (
              <button
                onClick={() =>
                  act(async () => {
                    await call("house/gateway", "DELETE");
                    setPending([]);
                  })
                }
              >
                解绑网关
              </button>
            )}
          </details>
        </section>
      )}
      {full && manage && gateway?.binding && pending.length > 0 && (
        <section className="service-card">
          <h2>待指认电器</h2>
          {pending.map((c) => (
            <form
              className="equipment-form equipment-pending"
              key={c.childId}
              onSubmit={(e) =>
                form(e, async (v) => {
                  const [kind, id] = JSON.parse(v.choice);
                  if (kind === "remap") {
                    const old = c.reassign.find((m) => m.deviceId === id);
                    await call("house/gateway/remap", "POST", {
                      deviceId: id,
                      previousMapping: old.mapping,
                      childId: c.childId,
                    });
                  } else
                    await call("house/gateway/map", "POST", {
                      childId: c.childId,
                      [kind]: id,
                      rejoin: c.removed,
                    });
                  await sync();
                })
              }
            >
              <span><b>{c.name}</b> <small className="service-meta">{c.childId.slice(-6)}</small></span>
              <select name="choice" aria-label="指认台账" defaultValue="" required>
                <option value="" disabled>选择关联方式</option>
                {!c.removed &&
                  c.candidates.map((d) => (
                    <option
                      key={d.deviceId}
                      value={JSON.stringify(["deviceId", d.deviceId])}
                    >
                      {d.name} · 原编号 {d.deviceId.slice(-6)}
                    </option>
                  ))}
                {!c.removed &&
                  c.reassign?.map((m) => (
                    <option
                      key={m.mapping}
                      value={JSON.stringify(["remap", m.deviceId])}
                    >
                      改指原设备 · {m.deviceId.slice(-6)}
                    </option>
                  ))}
                {c.types.map((t) => (
                  <option key={t} value={JSON.stringify(["typeId", t])}>
                    新建 · {t}
                  </option>
                ))}
              </select>
              {c.types.length ? (
                <button>{c.removed ? "确认重新接入" : "确认指认"}</button>
              ) : (
                <span>待配置模板</span>
              )}
            </form>
          ))}
        </section>
      )}
      {full && <section className="service-card">
        <h2>设备清单</h2>
        {devices.length === 0 ? <p className="service-meta equipment-empty">暂无可用设备</p> : (
          <div className="equipment-device-layout">
            <div className="equipment-device-list" role="group" aria-label="选择设备">
              {devices.map((d) => (
                <button key={d.deviceId} aria-pressed={selected === d.deviceId} onClick={() => select(d.deviceId)}>
                  <b>{d.name}</b>{" "}
                  <span>{connectionStatus(d)}
                    {d.values && " · 最后确认" + lastDeviceValue(d, registry)}
                    {d.confirmedAt && <small>{reportTime(d.confirmedAt)}</small>}
                  </span>
                </button>
              ))}
            </div>
            {selected ? (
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
      {!full && memberAuthorization}
      <section className="service-card">
        <h2>场景</h2>
        {!scenes.length && <p className="service-meta equipment-empty">暂无已保存场景</p>}
        <div className="equipment-scene-actions">
          {scenes.map((scene) => (
            <SceneCard key={scene.id} scene={scene} call={call} registry={registry}
              edit={!full && manage ? () => openScene(scene.id) : undefined} />
          ))}
        </div>
        {!full && manage && (
          <button className="scene-new" onClick={() => setSceneEditor({})}
            disabled={!devices.some((device) => Object.values(device.capabilities).some((cap) => cap.access === "readWrite"))}>新建场景</button>
        )}
        {sceneEditor && <SceneForm scene={sceneEditor} devices={devices} registry={registry}
          save={saveScene} close={() => setSceneEditor(null)} />}
      </section>
      {full && <Assistant house={house} devices={devices} registry={registry} onSelect={select} />}
      {full && memberAuthorization}
      {full && manage && (
        <details className="service-card equipment-management">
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
                    setPending([]);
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
