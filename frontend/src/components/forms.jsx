import React, { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Art, CapPreview, ErrorNotice, Field } from "./ui";

function decimal(value) {
  return value === "" ? null : Number(value);
}

function useSave(save) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event, data) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await save(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return { error, busy, submit };
}

export function TemplateForm({ source, catalog, save, close }) {
  const initial = {
    name: "",
    category: "",
    kind: "furniture",
    size: [1, 0.6, 0.75],
    icon: "desk",
    images: ["builtin/desk"],
    capabilities: [],
  };
  const [form, setForm] = useState(source ? { ...source, name: source.name + "副本" } : initial);
  const [key, setKey] = useState("");
  const [picture, setPicture] = useState("desk");
  const { error, busy, submit } = useSave(save);
  const change = (k, v) => setForm({ ...form, [k]: v });
  const caps = form.capabilities;
  const registry = catalog.capabilities;
  function addCap() {
    if (!key) return;
    const { label, ...value } = registry[key];
    change("capabilities", [...caps, { key, ...value }]);
    setKey("");
  }
  function editCap(i, field, value) {
    change(
      "capabilities",
      caps.map((c, j) => (i === j ? { ...c, [field]: value } : c)),
    );
  }
  function write(e) {
    const payload = {
      ...form,
      size: form.size.map(decimal),
      capabilities: caps.map((cap) =>
        cap.valueType === "number" ? { ...cap, min: decimal(cap.min), max: decimal(cap.max) } : cap,
      ),
    };
    delete payload.typeId;
    submit(e, payload);
  }
  const artOptions = Object.entries(catalog.art).map(([id, label]) => (
    <option key={id} value={id}>
      {label}
    </option>
  ));
  return (
    <form onSubmit={write} className="editor">
      <div className="form-grid">
        <Field label="模板名称">
          <input autoFocus value={form.name} onChange={(e) => change("name", e.target.value)} />
        </Field>
        <Field label="类别">
          <input
            value={form.category}
            placeholder="例如：照明"
            onChange={(e) => change("category", e.target.value)}
          />
        </Field>
        <Field label="物品类型">
          <select
            value={form.kind}
            onChange={(e) => setForm({ ...form, kind: e.target.value, capabilities: [] })}
          >
            <option value="furniture">普通家具</option>
            <option value="device">智能电器</option>
          </select>
        </Field>
        <Field label="图标">
          <select value={form.icon} onChange={(e) => change("icon", e.target.value)}>
            {artOptions}
          </select>
        </Field>
      </div>
      <div className="three">
        {["宽度（米）", "深度（米）", "高度（米）"].map((label, i) => (
          <Field key={label} label={label}>
            <input
              type="number"
              step="any"
              value={form.size[i]}
              onChange={(e) =>
                change(
                  "size",
                  form.size.map((n, j) => (i === j ? e.target.value : n)),
                )
              }
            />
          </Field>
        ))}
      </div>
      <div className="field">
        <span>示意图</span>
        <div className="picture-strip">
          {form.images.map((pic) => (
            <button
              type="button"
              key={pic}
              onClick={() =>
                change(
                  "images",
                  form.images.filter((p) => p !== pic),
                )
              }
              aria-label={"移除示意图 " + catalog.art[pic.slice(8)]}
            >
              <Art id={pic} /> ×
            </button>
          ))}
        </div>
        <div className="inline">
          <select aria-label="可选示意图" value={picture} onChange={(e) => setPicture(e.target.value)}>
            {artOptions}
          </select>
          <button
            type="button"
            onClick={() => change("images", [...new Set([...form.images, "builtin/" + picture])])}
          >
            添加示意图
          </button>
        </div>
      </div>
      {form.kind === "device" && (
        <section>
          <h3>设备能力</h3>
          {caps.map((cap, i) => (
            <div className="cap-editor" key={cap.key}>
              <div className="row">
                <strong>{registry[cap.key].label}</strong>
                <button
                  type="button"
                  className="icon"
                  aria-label={"移除能力 " + cap.key}
                  onClick={() =>
                    change(
                      "capabilities",
                      caps.filter((c) => c.key !== cap.key),
                    )
                  }
                >
                  <Trash2 size={16} />
                </button>
              </div>
              <div className="form-grid">
                <Field label="读写方式">
                  <select value={cap.access} onChange={(e) => editCap(i, "access", e.target.value)}>
                    {registry[cap.key].access === "readWrite" && (
                      <option value="readWrite">可读写</option>
                    )}
                    <option value="read">只读</option>
                  </select>
                </Field>
                {cap.valueType === "number" &&
                  ["min", "max"].map((k) => (
                    <Field key={k} label={(k === "min" ? "下限" : "上限") + "（" + cap.unit + "）"}>
                      <input
                        type="number"
                        step="any"
                        value={cap[k]}
                        onChange={(e) => editCap(i, k, e.target.value)}
                      />
                    </Field>
                  ))}
              </div>
              {cap.valueType === "enum" && (
                <div className="checks">
                  {registry[cap.key].options.map((o) => (
                    <label key={o}>
                      <input
                        type="checkbox"
                        checked={cap.options.includes(o)}
                        onChange={(e) =>
                          editCap(
                            i,
                            "options",
                            e.target.checked ? [...cap.options, o] : cap.options.filter((v) => v !== o),
                          )
                        }
                      />
                      {o}
                    </label>
                  ))}
                </div>
              )}
            </div>
          ))}
          <div className="inline">
            <select aria-label="可选能力" value={key} onChange={(e) => setKey(e.target.value)}>
              <option value="">选择已有能力</option>
              {Object.entries(registry)
                .filter(([k]) => !caps.some((c) => c.key === k))
                .map(([k, v]) => (
                  <option key={k} value={k}>
                    {v.label}
                  </option>
                ))}
            </select>
            <button type="button" disabled={!key} onClick={addCap}>
              <Plus size={15} />
              添加能力
            </button>
          </div>
        </section>
      )}
      <ErrorNotice error={error} />
      <footer>
        <button type="button" onClick={close}>
          取消
        </button>
        <button className="primary" disabled={busy}>
          保存模板
        </button>
      </footer>
    </form>
  );
}

export function ItemForm({ item, spec, types, rooms, registry, save, close }) {
  const [typeId, setTypeId] = useState(spec?.typeId || types[0]?.typeId || "");
  const selected = spec || types.find((type) => type.typeId === typeId);
  const [form, setForm] = useState(
    item || { name: spec?.name || "", roomId: "", x: 0, y: 0, angle: 0, placed: false, enabled: true },
  );
  const { error, busy, submit } = useSave(save);
  const change = (k, v) => setForm({ ...form, [k]: v });
  function write(e) {
    const payload = {
      name: form.name,
      roomId: form.roomId || null,
      x: decimal(form.x),
      y: decimal(form.y),
      angle: decimal(form.angle),
      placed: form.placed,
      enabled: form.enabled,
    };
    if (!item) payload.typeId = typeId;
    submit(e, payload);
  }
  return (
    <form onSubmit={write} className="editor">
      {!spec && (
        <Field label="类型模板">
          <select required value={typeId} onChange={(e) => setTypeId(e.target.value)}>
            {types.map((type) => <option key={type.typeId} value={type.typeId}>{type.name}</option>)}
          </select>
        </Field>
      )}
      {selected && (
        <div className="item-summary">
          <Art model id={selected.images[0]} />
          <div>
            <strong>{selected.name}</strong>
            <small>{selected.category} · {selected.size.join(" × ")} 米</small>
          </div>
        </div>
      )}
      <div className="form-grid">
        <Field label="物品名称">
          <input autoFocus value={form.name} onChange={(e) => change("name", e.target.value)} />
        </Field>
        <Field label="所属房间">
          <select value={form.roomId || ""} onChange={(e) => change("roomId", e.target.value)}>
            <option value="">未分房</option>
            {rooms.map((r) => (
              <option key={r.roomId} value={r.roomId}>
                {r.name}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <div className="three">
        {[
          ["x", "横坐标"],
          ["y", "纵坐标"],
          ["angle", "朝向（°）"],
        ].map(([k, label]) => (
          <Field key={k} label={label}>
            <input
              type="number"
              step="any"
              value={form[k]}
              onChange={(e) => change(k, e.target.value)}
            />
          </Field>
        ))}
      </div>
      <div className="checks">
        <label>
          <input
            type="checkbox"
            checked={form.placed}
            onChange={(e) => change("placed", e.target.checked)}
          />
          已布放
        </label>
        {selected?.kind === "device" && <label>
          <input
            type="checkbox"
            checked={form.enabled}
            onChange={(e) => change("enabled", e.target.checked)}
          />
          启用物品
        </label>}
      </div>
      {selected && <CapPreview spec={selected} registry={registry} />}
      <ErrorNotice error={error} />
      <footer>
        <button type="button" onClick={close}>
          取消
        </button>
        <button className="primary" disabled={busy || !selected}>
          保存物品
        </button>
      </footer>
    </form>
  );
}
