import React, { useEffect, useRef } from "react";
import { X, House } from "lucide-react";

export function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark">
        <House size={23} />
      </span>
      栖居
    </div>
  );
}

export function Art({ id, model = false, ...props }) {
  const key = id.replace("builtin/", "");
  const src = model ? "/models/" + key + ".webp" : "/builtin/" + key + ".png";
  return <img src={src} alt="" {...props} />;
}

export function Dialog({ title, close, children, className }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={className}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      aria-label={title}
    >
      <header className="dialog-head">
        <h2>{title}</h2>
        <button type="button" className="icon" aria-label="关闭" onClick={close}>
          <X size={19} />
        </button>
      </header>
      {children}
    </dialog>
  );
}

export function Field({ label, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}

export function ErrorNotice({ error }) {
  const ref = useRef(null);
  useEffect(() => {
    if (error && ref.current?.closest("dialog")) {
      ref.current.scrollIntoView({ block: "nearest" });
      ref.current.focus({ preventScroll: true });
    }
  }, [error]);
  if (!error) return null;
  return (
    <div className="error" role="alert" tabIndex={-1} ref={ref}>
      {error}
    </div>
  );
}

const labels = {
  name: "名称",
  x: "横坐标",
  y: "纵坐标",
  roomId: "房间",
  images: "示意图",
  capabilities: "设备能力",
  kind: "类型",
  category: "类别",
  icon: "图标",
  enabled: "启用状态",
  account: "登录",
  file: "文件",
  itemId: "物品编号",
  deviceId: "设备编号",
  typeId: "模板",
  "size[0]": "宽度",
  "size[1]": "深度",
  "size[2]": "高度",
};

export async function api(path, { method = "GET", body, raw, house, etag, withVersion = false } = {}) {
  const headers = {};
  if (body !== undefined || raw !== undefined) headers["Content-Type"] = "application/json";
  if (house) headers["X-Current-House"] = house;
  if (etag) headers["If-Match"] = etag;
  const res = await fetch("/api/" + path, { method, headers, body: raw ?? JSON.stringify(body) });
  if (res.status === 204) return null;
  const data = await res.json();
  if (!res.ok) {
    const row = data.row ? "第 " + data.row + " 条 · " : "";
    const field = labels[data.field] || data.field || "请求";
    const failure = new Error(row + field + "：" + (data.message || "操作失败"));
    failure.status = res.status;
    if (res.status === 401 && path !== "login") window.dispatchEvent(new Event("session-ended"));
    throw failure;
  }
  return withVersion ? { data, version: res.headers.get("ETag") } : data;
}

export function CapPreview({ spec, registry }) {
  if (!spec.capabilities.length) return null;
  return (
    <section className="cap-preview">
      <h3>设备能力</h3>
      {spec.capabilities.map((cap) => {
        const base = registry[cap.key];
        return (
          <div key={cap.key} className="cap">
            <div>
              <strong>{base?.label || cap.key}</strong>
              <small>{cap.access === "read" ? "只读" : "可读写"}</small>
            </div>
            {cap.access === "read" ? (
              <span>尚无回报</span>
            ) : cap.valueType === "enum" ? (
              <select disabled aria-label={base.label + "示例"}>
                {cap.options.map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            ) : cap.valueType === "boolean" ? (
              <input type="checkbox" role="switch" disabled aria-label={base.label + "示例"} />
            ) : (
              <input
                type="range"
                disabled
                min={cap.min}
                max={cap.max}
                defaultValue={cap.min}
                aria-label={base.label + "示例"}
              />
            )}
            <small>
              {cap.valueType === "number"
                ? cap.min + " – " + cap.max + " " + cap.unit
                : cap.valueType === "enum"
                  ? cap.options.join(" / ")
                  : "开 / 关"}
            </small>
          </div>
        );
      })}
    </section>
  );
}
