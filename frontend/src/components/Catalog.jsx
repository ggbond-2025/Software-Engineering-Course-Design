import React from "react";
import { BookOpen, Plus, Search, Zap } from "lucide-react";
import { Art, CapPreview } from "./ui";

export function Preview({ spec, catalog, manage, register, copy, place, registeredItems = [], placeExisting }) {
  const waiting = registeredItems.filter((item) => item.typeId === spec.typeId && !item.placed);
  return (
    <div className="editor">
      <div className="preview-art">
        {spec.images.map((pic) => (
          <Art key={pic} model id={pic} alt={spec.name + "示意图"} />
        ))}
      </div>
      <dl className="details">
        <dt>类别</dt>
        <dd>{spec.category}</dd>
        <dt>类型</dt>
        <dd>{spec.kind === "device" ? "智能电器" : "普通家具"}</dd>
        <dt>宽 × 深 × 高</dt>
        <dd>{spec.size.join(" × ")} 米</dd>
        <dt>图标</dt>
        <dd>
          <Art id={spec.icon} className="tiny" />
        </dd>
        <dt>模板编号</dt>
        <dd className="identifier">{spec.typeId}</dd>
      </dl>
      {manage && (
        <footer>
          <button className="primary" onClick={place}>布放新物品</button>
          <button onClick={register}>登记物品</button>
          <button onClick={copy}>以此新建模板</button>
        </footer>
      )}
      {manage && placeExisting && waiting.length > 0 && <section className="catalog-waiting">
        <h3>已登记的待布放物品</h3>
        <ul>
          {waiting.map((item) => <li key={item.itemId}>
            <button type="button" onClick={() => placeExisting(item)}>布放 {item.name}</button>
          </li>)}
        </ul>
      </section>}
      <CapPreview spec={spec} registry={catalog.capabilities} />
    </div>
  );
}

export function Catalog({
  types, kind, setKind, typeSearch, setTypeSearch, catalog, onPreview,
  onCreate, onDrag, selected, registeredItems = [],
}) {
  const [registration, setRegistration] = React.useState("");
  const categories = [...new Set(types.map((t) => t.category))];
  const counts = new Map();
  for (const item of registeredItems) {
    counts.set(item.typeId, (counts.get(item.typeId) ?? 0) + 1);
  }
  const shown = types.filter(
    (t) =>
      (!kind || t.kind === kind || "category:" + t.category === kind) &&
      (!registration || counts.has(t.typeId) === (registration === "registered")) &&
      t.name.toLowerCase().includes(typeSearch.trim().toLowerCase()),
  );
  return (
    <>
      <div className="catalog-tools">
        <label className="search">
          <Search size={16} />
          <input
            aria-label="搜索模板"
            placeholder="搜索家具或设备"
            value={typeSearch}
            onChange={(e) => setTypeSearch(e.target.value)}
          />
        </label>
        <div className="tabs" role="group" aria-label="模板类型">
          {[
            ["", "全部模板"],
            ["furniture", "普通家具"],
            ["device", "智能电器"],
          ].map(([k, label]) => (
            <button
              key={k}
              aria-pressed={k === kind}
              className={k === kind ? "selected" : ""}
              onClick={() => setKind(k)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="catalog-filters" role="group" aria-label="登记情况">
          {[
            ["", "全部"],
            ["registered", "已有登记"],
            ["unregistered", "尚无登记"],
          ].map(([value, label]) => <button key={value} type="button"
            aria-pressed={registration === value} onClick={() => setRegistration(value)}>{label}</button>)}
        </div>
        <div className="catalog-filters" role="group" aria-label="家具分类">
          {categories.map((category) => {
            const filter = "category:" + category;
            return (
              <button key={category} type="button" aria-pressed={kind === filter}
                onClick={() => setKind(kind === filter ? "" : filter)}>
                {category}
              </button>
            );
          })}
        </div>
      </div>
      <div className="section-label">
        模板清单 <b>{shown.length}</b>
      </div>
      <div className="cards">
        {shown.map((t) => (
          <button className="card" key={t.typeId} onClick={(e) => onPreview(t, e.currentTarget)}
            aria-pressed={selected === t.typeId} draggable={Boolean(onDrag)}
            onDragStart={onDrag ? (e) => onDrag(e, t) : undefined}>
            <div className="artboard">
              <Art model id={t.images[0]} loading="lazy" decoding="async" draggable={false} />
            </div>
            <div className="card-text">
              <strong>{t.name}</strong>
              {counts.has(t.typeId) && <small>已登记 {counts.get(t.typeId)} 件</small>}
            </div>
            {t.kind === "device" && <Zap className="smart-badge" size={14} aria-label="智能电器" />}
          </button>
        ))}
        {onCreate && (
          <button type="button" className="card add-card" onClick={onCreate}>
            <Plus size={21} />
            新建模板
          </button>
        )}
      </div>
      {!shown.length && (
        <div className="empty">
          <BookOpen />
          {catalog ? "没有符合条件的模板" : "正在读取家具库"}
        </div>
      )}
    </>
  );
}
