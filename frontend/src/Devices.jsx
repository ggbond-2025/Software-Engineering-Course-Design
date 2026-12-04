import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, ErrorNotice, Field } from "./ui";

export function useDevices(house) {
  const [devices, setDevices] = useState([]);
  useEffect(() => {
    let active = true,
      socket;
    if (!house) return;
    const load = () =>
      api("devices", { house })
        .then((rows) => {
          if (active) setDevices(rows);
        })
        .catch(() => {
          if (active) setDevices([]);
        });
    load();
    socket = new WebSocket(
      (location.protocol === "https:" ? "wss://" : "ws://") +
        location.host +
        "/ws/state?house=" +
        encodeURIComponent(house),
    );
    socket.onmessage = (e) => {
      if (active) setDevices(JSON.parse(e.data));
    };
    socket.onclose = (e) => {
      if (active && e.code === 1008) setDevices([]);
    };
    const timer = setInterval(() => {
      if (socket.readyState !== WebSocket.OPEN) load();
    }, 1500);
    return () => {
      active = false;
      clearInterval(timer);
      socket.close();
    };
  }, [house]);
  return devices;
}

export function Control({ device, house, hideId = false }) {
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
        const label =
          { power: "开关", brightness: "亮度", kelvin: "色温" }[key] || key;
        return (
          <div className="cap-row" key={key}>
            <b>{label}</b>{" "}
            <span>
              {value === undefined
                ? "尚无回报"
                : typeof value === "boolean"
                  ? value
                    ? "开启"
                    : "关闭"
                  : String(value) + (c.unit || "")}
            </span>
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
                {new Date(r.at * 1000).toLocaleTimeString()} · {r.source} ·{" "}
                {JSON.stringify(
                  Object.fromEntries(
                    Object.entries(r.values).filter(
                      ([k]) => k in device.capabilities,
                    ),
                  ),
                )}
              </li>
            ))}
        </ul>
      )}
    </section>
  );
}

export function Equipment({ info, devices, onChange, view = "equipment" }) {
  const house = info.houseId,
    manage = info.role === "admin";
  const full = view === "equipment";
  const [pending, setPending] = useState([]),
    [gateway, setGateway] = useState(null),
    [members, setMembers] = useState([]),
    [grants, setGrants] = useState([]);
  const [scenes, setScenes] = useState([]),
    [copies, setCopies] = useState([]),
    [run, setRun] = useState(null),
    [result, setResult] = useState(null);
  const [archived, setArchived] = useState(null);
  const [climateDevice, setClimateDevice] = useState("");
  const [selected, select] = useState(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const call = useCallback(
    (path, method = "GET", body) => api(path, { house, method, body }),
    [house],
  );
  const refresh = useCallback(async () => {
    const [g, s] = await Promise.all([call("house/gateway"), call("scenes")]);
    setGateway(g);
    setScenes(s);
    if (manage) {
      const [team, access, backups] = await Promise.all([
        call("houses/" + house + "/members"),
        call("house/grants"),
        call("house/backups"),
      ]);
      setMembers(team.members);
      setGrants(access);
      setCopies(backups);
    }
  }, [call, house, manage]);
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
  return (
    <div className={full ? "access-page equipment" : "access-page equipment equipment-embedded"}>
      <header className="service-title">
        <h1>{full ? "设备与网关" : "场景与授权"}</h1>
        {full && <p>{info.houses.find((row) => row.houseId === house)?.name} · {manage ? "管理员" : "普通成员"}</p>}
      </header>
      <ErrorNotice error={error} />
      <p role="status">{notice}</p>
      {full && manage && (
        <section className="service-card">
          <h2>本屋网关</h2>
          <p>
            {gateway?.binding
              ? gateway.count === null
                ? "清单待同步"
                : gateway.count + " 台电器"
              : "已解绑"}
          </p>
          <button className="primary" onClick={() => act(sync)}>同步清单</button>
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
          <form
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
            <button>绑定替换网关</button>
          </form>
          {devices.filter((d) => d.mapping).length > 1 && (
            <form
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
        </section>
      )}
      {full && manage && gateway?.binding && (
        <section className="service-card">
          <h2>待指认电器</h2>
          {pending.length === 0 && <p className="service-meta">暂无待指认电器</p>}
          {pending.map((c) => (
            <form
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
              <span>
                {c.name} · {c.childId.slice(-6)}
              </span>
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
        {manage && (
          <details>
            <summary>按逻辑编号查询历史</summary>
            <form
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
        {devices.length === 0 && <p>暂无可用设备</p>}
        {devices.map((d) => (
          <button key={d.deviceId} onClick={() => select(d.deviceId)}>
            {d.name} ·{" "}
            {d.values?.power === undefined
              ? d.ready
                ? "已核实"
                : "待核实"
              : d.values.power
                ? "开"
                : "关"}
          </button>
        ))}
        {selected && (
          <Control
            key={selected}
            device={devices.find((d) => d.deviceId === selected)}
            house={house}
          />
        )}
      </section>}
      {full && devices.length > 0 && (
        <section className="service-card">
          <h2>家庭管家</h2>
          <form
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
      {manage && (
        <section className="service-card">
          <h2>成员授权</h2>
          <form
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
                ...scenes.map((s) => ["scene", s.id, s.name]),
              ].map(([k, id, l]) => (
                <option key={k + id} value={JSON.stringify([k, id])}>
                  {l}
                </option>
              ))}
            </select>
            <button>添加授权</button>
          </form>
          {grants.map((g) => (
            <p key={g.id}>
              {g.username} · {g.target}{" "}
              <button
                onClick={() => act(() => call("grants/" + g.id, "DELETE"))}
              >
                撤销授权
              </button>
            </p>
          ))}
        </section>
      )}
      <section className="service-card">
        <h2>场景</h2>
        {manage && devices.length > 0 && (
          <form
            onSubmit={(e) =>
              form(e, async (v) => {
                const actions = [
                  {
                    deviceId: v.first,
                    delay: 0,
                    values: { power: v.value === "on" },
                  },
                ];
                if (v.second)
                  actions.push({
                    deviceId: v.second,
                    delay: Number(v.delay),
                    values: { power: v.value === "on" },
                  });
                if (v.climateDevice) {
                  const climate = { season: v.season };
                  if (v.outdoor !== "") climate.outdoor = Number(v.outdoor);
                  if (v.fixedTarget !== "") climate.fixedTarget = Number(v.fixedTarget);
                  actions.push({ deviceId: v.climateDevice, climate });
                }
                await call("scenes", "POST", {
                  name: v.name,
                  actions,
                  ...(v.sensor
                    ? {
                        trigger: {
                          deviceId: v.sensor,
                          metric: "temperature",
                          above: Number(v.threshold),
                        },
                      }
                    : {}),
                });
              })
            }
          >
            <Field label="场景名称">
              <input name="name" required />
            </Field>
            <Field label="首项设备">
              <select name="first">{options}</select>
            </Field>
            <Field label="延时设备">
              <select name="second">
                <option value="">无</option>
                {options}
              </select>
            </Field>
            <Field label="延时秒数">
              <input
                type="number"
                min="0"
                max="86400"
                name="delay"
                defaultValue="5"
              />
            </Field>
            <select name="value" aria-label="场景动作">
              <option value="on">开启电源</option>
              <option value="off">关闭电源</option>
            </select>
            {devices.some((d) => d.capabilities.acMode) && (
              <Field label="附加温控设备">
                <select name="climateDevice" value={climateDevice}
                  onChange={(e) => setClimateDevice(e.target.value)}>
                  <option value="">无</option>
                  {devices.filter((d) => d.capabilities.acMode).map((d) => (
                    <option key={d.deviceId} value={d.deviceId}>{d.name}</option>
                  ))}
                </select>
              </Field>
            )}
            {climateDevice && (
              <fieldset>
                <legend>按设备所在房间的现场温湿度调温</legend>
                <Field label="季节">
                  <select name="season" defaultValue="summer">
                    <option value="spring">春季</option><option value="summer">夏季</option>
                    <option value="autumn">秋季</option><option value="winter">冬季</option>
                  </select>
                </Field>
                <Field label="室外温度（℃）"><input type="number" step="any" name="outdoor" /></Field>
                <Field label="固定目标（℃，留空自动计算）">
                  <input type="number" step="any" name="fixedTarget" />
                </Field>
              </fieldset>
            )}
            <Field label="温度触发设备">
              <select name="sensor">
                <option value="">手动运行</option>
                {options}
              </select>
            </Field>
            <Field label="高于温度">
              <input type="number" name="threshold" defaultValue="28" />
            </Field>
            <button>保存场景</button>
          </form>
        )}
        {scenes.map((s) => (
          <button
            key={s.id}
            onClick={() =>
              act(async () =>
                setRun((await call("scenes/" + s.id + "/runs", "POST")).id),
              )
            }
          >
            运行{s.name}
          </button>
        ))}
        {result?.map((r, i) => (
          <p key={i}>
            {r.deviceId} ·{" "}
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
      </section>
      {full && manage && (
        <section className="service-card">
          <h2>同屋业务备份</h2>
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
        </section>
      )}
    </div>
  );
}
