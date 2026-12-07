import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { SceneForm } from "./SceneForm";
import { ErrorNotice, Field } from "./ui";

const stateSources = {
  snapshot: "设备快照",
  physical: "现场回报",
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
      if (!retry) request.current = { requestId: crypto.randomUUID(), values };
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
        {!device.mapping
          ? "待关联"
          : device.ready
            ? "已核实"
            : device.online
              ? "待核实"
              : "离线 · 待核实"}{" "}
        ·{" "}
        {device.confirmedAt
          ? "最后回报 " +
            new Date(device.confirmedAt * 1000).toLocaleTimeString()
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
      {historyOpen && (
        <ul>
          {(logs || [])
            .slice(-12)
            .reverse()
            .map((r, i) => (
              <li key={i}>
                {new Date(r.at * 1000).toLocaleTimeString()} · {stateSources[r.source] ?? "设备回报"} ·{" "}
                {Object.entries(r.values)
                  .filter(([key]) => key in device.capabilities)
                  .map(([key, value]) => capabilityLabel(registry, key) + " " +
                    capabilityValue(value, device.capabilities[key].unit))
                  .join("，")}
              </li>
            ))}
        </ul>
      )}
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
    [copies, setCopies] = useState([]),
    [run, setRun] = useState(null),
    [result, setResult] = useState(null);
  const [archived, setArchived] = useState(null);
  const [sceneEditor, setSceneEditor] = useState(null);
  const [selected, select] = useState(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const call = useCallback(
    (path, method = "GET", body) => api(path, { house, method, body }),
    [house],
  );
  const refresh = useCallback(async () => {
    const [g, s] = await Promise.all([full ? call("house/gateway") : null, call("scenes")]);
    setGateway(g);
    setScenes(s);
    if (manage) {
      const [team, access, backups] = await Promise.all([
        call("houses/" + house + "/members"),
        call("house/grants"),
        full ? call("house/backups") : [],
      ]);
      setMembers(team.members);
      setGrants(access);
      setCopies(backups);
    }
  }, [call, house, manage, full]);
  useEffect(() => {
    refresh().catch((e) => setError(e.message));
  }, [refresh]);
  useEffect(() => {
    if (!run) return;
    let active = true;
    const load = () =>
      call("scene-runs/" + run)
        .then((v) => {
          if (active) setResult(v.actions);
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    load();
    const t = setInterval(load, 800);
    return () => {
      active = false;
      clearInterval(t);
    };
  }, [run, call]);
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
                  <span>· {d.values?.power === undefined
                    ? d.ready ? "已核实" : "待核实"
                    : d.values.power ? "开" : "关"}</span>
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
            {archived && (
              <p>
                {archived.length
                  ? archived.slice(-10).map((r) => (
                      <span key={r.at}>
                        {new Date(r.at * 1000).toLocaleTimeString()} ·{" "}
                        {JSON.stringify(r.values)}
                        <br />
                      </span>
                    ))
                  : "尚无回报"}
              </p>
            )}
          </details>
        )}
      </section>}
      {!full && memberAuthorization}
      <section className="service-card">
        <h2>场景</h2>
        {!scenes.length && <p className="service-meta equipment-empty">暂无已保存场景</p>}
        <div className="equipment-scene-actions">
          {scenes.map((scene) => (
            <div className="scene-list-actions" key={scene.id}>
              <button onClick={() => act(async () => {
                setResult(null);
                setRun((await call("scenes/" + scene.id + "/runs", "POST")).id);
              })}>运行{scene.name}</button>
              {!full && manage && <button aria-label={"编辑场景 " + scene.name}
                onClick={() => openScene(scene.id)}>编辑</button>}
            </div>
          ))}
        </div>
        {result?.map((r, i) => (
          <p key={i}>
            {full ? devices.find((d) => d.deviceId === r.deviceId)?.name ?? r.deviceId : r.deviceId} ·{" "}
            {
              {
                ok: "已确认",
                denied: "服务端已拦截",
                failed: "设备已收到命令并拒绝执行",
                skipped: "已跳过",
                waiting: "等待执行",
                pending: "处理中",
                sent: "已下发",
                timeout: "超时未确认",
              }[r.status]
            }
            {r.reason && " · " + r.reason}
          </p>
        ))}
        {!full && manage && (
          <button className="scene-new" onClick={() => setSceneEditor({})}
            disabled={!devices.some((device) => Object.values(device.capabilities).some((cap) => cap.access === "readWrite"))}>新建场景</button>
        )}
        {sceneEditor && <SceneForm scene={sceneEditor} devices={devices} registry={registry}
          save={saveScene} close={() => setSceneEditor(null)} />}
      </section>
      {full && devices.length > 0 && (
        <section className="service-card">
          <h2>家庭管家</h2>
          <form
            className="equipment-form"
            onSubmit={(e) =>
              form(e, async (v) => {
                const text = v.instruction.trim();
                const brightness = text.match(/^亮度\s*(\d+)\s*%?$/);
                let values;
                if (text === "打开" || text === "关闭")
                  values = { power: text === "打开" };
                else if (brightness)
                  values = { brightness: Number(brightness[1]) };
                else throw new Error("请输入打开、关闭或亮度数值");
                await call("assistant/commands", "POST", {
                  deviceId: v.device,
                  requestId: crypto.randomUUID(),
                  values,
                });
                select(v.device);
                setNotice("管家已提交命令，设备回报见控制面板");
              })
            }
          >
            <Field label="管家目标">
              <select name="device">{options}</select>
            </Field>
            <Field label="管家指令">
              <input name="instruction" placeholder="例如：亮度 60%" required />
            </Field>
            <button>执行指令</button>
          </form>
        </section>
      )}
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
