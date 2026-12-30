import React, { useEffect, useState } from "react";
import { api, requestId } from "../api/client";
import { observeVisible } from "../stores/useDevices";
import { mismatchMessage } from "./deviceFeedback";
import { ErrorNotice, Field } from "./ui";

const commandLabels = {
  pending: "等待设备回报", sent: "等待设备回报", ok: "设备已确认",
  denied: "已拦截", failed: "设备拒绝执行", timeout: "超时未确认",
  mismatch: "已记录实际状态，未达到目标",
};

import { SpatialMap } from "./SpatialMap";

function commandMessage(result, registry) {
  if (result.status === "mismatch") return mismatchMessage(result.values, result.confirmedValues, registry);
  return commandLabels[result.status];
}

export function Assistant({ house, devices, registry, onSelect, go }) {
  const [target, setTarget] = useState("");
  const [pending, setPending] = useState(null);
  const [preferences, setPreferences] = useState(null);
  const [expanded, expand] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [chat, setChat] = useState([]);
  const [chatJob, setChatJob] = useState(null);
  const [chatBusy, setChatBusy] = useState(false);
  const selected = devices.find((device) => device.deviceId === target);
  useEffect(() => {
    if (!pending) return;
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const result = await api("devices/" + pending.device + "/commands/" + pending.requestId, { house });
        if (!active) return;
        setNotice(commandMessage(result, registry));
        if (!["pending", "sent"].includes(result.status)) setPending(null);
      } catch (failure) {
        if (active) { setError(failure.message); setPending(null); }
      }
    }, 500);
    return () => { active = false; stop(); };
  }, [pending, house, registry]);
  useEffect(() => {
    if (!expanded) return;
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const rows = await api("assistant/preferences", { house });
        if (active) setPreferences(rows);
      } catch (failure) {
        if (active) setError(failure.message);
      }
    });
    return () => { active = false; stop(); };
  }, [expanded, house]);
  useEffect(() => {
    if (!chatJob) return;
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const result = await api("assistant/ask/" + encodeURIComponent(chatJob.id), { house });
        if (!active || result.status !== "done") return;
        setChat((rows) => rows.map((row) => row.id === chatJob.answerId ? {
          ...row, text: result.answer, mode: result.mode, evidence: result.evidence || [],
        } : row));
        setChatJob(null);
        setChatBusy(false);
      } catch (failure) {
        if (!active) return;
        setChat((rows) => rows.map((row) => row.id === chatJob.answerId ? {
          ...row, text: "暂时无法取得回答：" + failure.message, mode: "error",
        } : row));
        setChatJob(null);
        setChatBusy(false);
      }
    }, 1200);
    return () => { active = false; stop(); };
  }, [chatJob, house]);

  async function act(task) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await task();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    const instruction = new FormData(event.currentTarget).get("instruction").trim();
    act(async () => {
      let device = selected;
      const named = devices.filter((entry) => instruction.includes(entry.name));
      if (named.length === 1) {
        device = named[0];
        setTarget(device.deviceId);
      }
      if (!device || named.length > 1) {
        setTarget("");
        setNotice("请先选择要查询或调节的设备。");
        return;
      }
      const text = instruction.replace(device.name, "").trim();
      const brightness = text.match(/^亮度\s*(\d+)\s*%?$/);
      const read = /^(查询|查看|现在|是否|.+(?:多少|了吗|有没有)[？?]?$)/.test(text);
      const follow = text === "再暗一点" || text === "再亮一点";
      let values;
      if (read || follow) {
        const result = await api("assistant/devices/" + encodeURIComponent(device.deviceId), { house });
        if (read) {
          const requested = Object.keys(device.capabilities).find((key) => text.includes(registry?.[key]?.label ?? key));
          const details = Object.entries(result.values).filter(([key]) => !requested || requested === key)
            .map(([key, value]) => (registry?.[key]?.label ?? key) + " " +
              (typeof value === "boolean" ? value ? "开启" : "关闭" : value + (registry?.[key]?.unit ?? "")));
          setNotice(result.name + " · " + (details.join("，") || "尚无对应确认值") +
            (result.at ? " · 最后确认 " + new Date(result.at * 1000).toLocaleString() : "") +
            (result.ready ? "" : " · 当前待核实"));
          return;
        }
        if (typeof result.values.brightness !== "number") throw new Error("当前设备缺少可用的亮度确认值。");
        const cap = device.capabilities.brightness;
        const next = result.values.brightness + (text === "再暗一点" ? -10 : 10);
        values = { brightness: Math.max(cap.min, Math.min(cap.max, next)) };
      } else if (text === "打开" || text === "关闭") {
        values = { power: text === "打开" };
      } else if (brightness) {
        values = { brightness: Number(brightness[1]) };
      } else {
        setTarget("");
        setNotice("请确认目标设备，并输入要查询的属性、打开、关闭或亮度数值。");
        return;
      }
      const id = requestId();
      const result = await api("assistant/commands", { house, method: "POST",
        body: { deviceId: device.deviceId, requestId: id, values } });
      onSelect(device.deviceId);
      setNotice(commandMessage(result, registry));
      if (["pending", "sent"].includes(result.status)) setPending({ device: device.deviceId, requestId: id });
    });
  }

  function askHouse(event) {
    event.preventDefault();
    if (chatBusy) return;
    const question = new FormData(event.currentTarget).get("question").trim();
    if (!question) return;
    const answerId = requestId();
    setChat((rows) => [...rows, { id: requestId(), role: "user", text: question },
      { id: answerId, role: "assistant", text: "正在本机查询可见的家庭记录…", mode: "pending" }]);
    event.currentTarget.reset();
    setChatBusy(true);
    api("assistant/ask", { house, method: "POST", body: { question } })
      .then((job) => setChatJob({ id: job.id, answerId }))
      .catch((failure) => {
        setChat((rows) => rows.map((row) => row.id === answerId ? {
          ...row, text: "暂时无法提问：" + failure.message, mode: "error",
        } : row));
        setChatBusy(false);
      });
  }

  function preference(device, body) {
    return act(async () => {
      const result = await api("assistant/preferences/" + device, { house, method: "POST", body });
      setPreferences(await api("assistant/preferences", { house }));
      setNotice(result.updated ? "已保存本人的亮度偏好" : result.status === "rejected" ? "已拒绝建议" : commandMessage(result, registry));
      if (result.id) onSelect(device);
    });
  }

  return <section className="service-card">
    <div className="house-actions"><button onClick={()=>go('journal')}>查看家中动态</button><button onClick={()=>go('plans')}>接下来的计划</button><button onClick={()=>go('alerts')}>查看提醒原因</button></div>
    <h2>设备查询与控制</h2>
    <form className="equipment-form" onSubmit={submit}>
      <Field label="管家目标">
        <select value={selected?.deviceId ?? ""} onChange={(event) => setTarget(event.target.value)}>
          <option value="">选择设备</option>
          {devices.map((device) => <option key={device.deviceId} value={device.deviceId}>{device.name}{device.note && " · " + device.note}</option>)}
        </select>
      </Field>
      <Field label="管家指令"><input name="instruction" placeholder="例如：查询亮度" required /></Field>
      <button type="submit" disabled={busy}>执行指令</button>
    </form>
    <button type="button" onClick={() => { setTarget(""); setPending(null); setNotice(""); setError(""); setChat([]); setChatJob(null); setChatBusy(false); }}>清空管家对话</button>
    <ErrorNotice error={error} />
    {notice && <p role="status">{notice}</p>}
    {selected && <SpatialMap title="当前目标" compact entries={[{id:target,deviceId:target,name:selected.name,text:selected.online?'在线':'状态待核实'}]}/>}
    <section className="house-chat" aria-label="家庭自然语言问答">
      <h3>问问家里的情况</h3>
      <p>可询问可见设备状态、近期动态、家庭计划和待处理提醒。回答仅依据本屋可见记录，不会执行控制。</p>
      <div className="house-chat-messages" aria-live="polite">
        {!chat.length && <p className="house-chat-empty">例如：客厅灯现在是什么状态？今天有什么提醒？接下来有哪些计划？</p>}
        {chat.map((row) => <article className={`house-chat-message ${row.role}`} key={row.id}>
          <b>{row.role === "user" ? "我" : "本地管家"}</b>
          <p>{row.text}</p>
          {row.mode === "pending" && <small>本地模型处理中，可继续使用其他功能。</small>}
          {row.mode === "fallback" && <small>本机模型暂不可用 · 以下为规则检索结果</small>}
          {row.mode === "local-model" && <small>本机 Qwen3 4B 回答</small>}
          {!!row.evidence?.length && <details>
            <summary>查看回答依据（{row.evidence.length}）</summary>
            <ul>{row.evidence.map((item) => <li key={item.id}>{item.text}</li>)}</ul>
          </details>}
        </article>)}
      </div>
      <form className="house-chat-form" onSubmit={askHouse}>
        <Field label="向家庭管家提问">
          <input name="question" maxLength="500" placeholder="例如：这周有哪些设备操作没有成功？" required />
        </Field>
        <button type="submit" disabled={chatBusy}>{chatBusy ? "正在查询…" : "提问"}</button>
      </form>
    </section>
    <details className="equipment-disclosure" onToggle={(event) => expand(event.currentTarget.open)}>
      <summary>我的亮度偏好</summary>
      {preferences?.length === 0 && <p>暂无可调光设备</p>}
      {preferences?.filter((item) => devices.some((device) => device.deviceId === item.deviceId && device.capabilities.brightness))
        .map((item) => <article className="device-row" key={item.deviceId}>
          <h3>{item.name}</h3>
          <p>{item.brightness == null ? "尚未保存亮度偏好" : "已保存 " + item.brightness + "%"}</p>
          <form className="equipment-form equipment-form-single" onSubmit={(event) => {
            event.preventDefault();
            preference(item.deviceId, { action: "edit", brightness: Number(new FormData(event.currentTarget).get("brightness")) });
          }}>
            <Field label={"修改偏好亮度 " + item.name}><input type="number" min="1" max="100" name="brightness" required /></Field>
            <button disabled={busy}>保存偏好</button>
          </form>
          {item.brightness != null && <button disabled={busy} onClick={() => preference(item.deviceId, { action: "apply" })}>沿用偏好</button>}
          {item.suggestion && <>
            <p>建议亮度 {item.suggestion.brightness}%</p>
            <ul>{item.suggestion.samples.map((sample) => <li key={sample.id}>
              {new Date(sample.at * 1000).toLocaleString()} · 已确认 {sample.brightness}%
            </li>)}</ul>
            <div className="scene-list-actions">
              <button disabled={busy} onClick={() => preference(item.deviceId, { action: "accept", evidence: item.suggestion.id })}>接受建议</button>
              <button disabled={busy} onClick={() => preference(item.deviceId, { action: "reject", evidence: item.suggestion.id })}>拒绝建议</button>
            </div>
          </>}
          {item.reviewStatus && <p role="status">{commandLabels[item.reviewStatus]}</p>}
        </article>)}
    </details>
  </section>;
}
