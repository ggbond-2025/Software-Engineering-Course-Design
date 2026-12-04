import React from "react";
import { ArrowRight, BookOpen, Plus, Search } from "lucide-react";
import { Art, CapPreview } from "./ui";

export function Preview({ spec, catalog, manage, register, copy }) {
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
      <CapPreview spec={spec} registry={catalog.capabilities} />
      {manage && (
        <footer>
          <button onClick={copy}>以此新建模板</button>
          <button className="primary" onClick={register}>
            <Plus size={16} />
            登记物品
          </button>
        </footer>
      )}
    </div>
  );
}

export function Catalog({ types, kind, setKind, typeSearch, setTypeSearch, catalog, onPreview }) {
  const shown = types.filter(
    (t) => (!kind || t.kind === kind) && t.name.toLowerCase().includes(typeSearch.toLowerCase()),
  );
  return (
    <>
      <div className="toolbar">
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
        <label className="search">
          <Search size={16} />
          <input
            aria-label="搜索模板"
            placeholder="搜索模板名称"
            value={typeSearch}
            onChange={(e) => setTypeSearch(e.target.value)}
          />
        </label>
      </div>
      <div className="section-label">
        模板清单 <b>{shown.length}</b>
      </div>
      <div className="cards">
        {shown.map((t) => (
          <button className="card" key={t.typeId} onClick={() => onPreview(t)}>
            <div className="artboard">
              <Art model id={t.images[0]} loading="lazy" decoding="async" />
            </div>
            <div className="card-text">
              <strong>
                {t.name}
                <ArrowRight size={15} />
              </strong>
              <small>
                {t.category} · {t.kind === "device" ? "智能电器" : "普通家具"}
              </small>
              <span>{t.size.join(" × ")} 米</span>
            </div>
          </button>
        ))}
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
