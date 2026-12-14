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
    const opener = document.activeElement;
    dialog.showModal();
    dialog.querySelector("[data-dialog-focus]")?.focus({ preventScroll: true });
    return () => {
      dialog.close();
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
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

export function DuplicateRoomNotice({ name, rooms }) {
  if (!rooms.some((room) => room.name === name.trim())) return null;
  return <p role="status" className="service-meta">
    已有同名房间「{name.trim()}」。新房间的编号不同，不会继承原房间的设备和授权。
  </p>;
}

export function ErrorNotice({ error, reveal = false }) {
  const ref = useRef(null);
  useEffect(() => {
    if (error && ref.current && (reveal || ref.current.closest("dialog"))) {
      ref.current.scrollIntoView({ block: reveal ? "center" : "nearest" });
      ref.current.focus({ preventScroll: true });
    }
  }, [error, reveal]);
  if (!error) return null;
  return (
    <div className="error" role="alert" tabIndex={-1} ref={ref}>
      {error}
    </div>
  );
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
