import React, { useEffect, useRef, useState } from "react";
import {
  Archive,
  Grid2X2,
  House,
  Leaf,
  LayoutGrid,
  LogOut,
  Pencil,
  Router,
  ShieldCheck,
  Users,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { Art, Brand, Dialog, ErrorNotice } from "../components/ui";
import { ItemForm, TemplateForm } from "../components/forms";
import { HouseLayout } from "../components/HouseLayout";
import { Guardian } from "../components/Guardian";
import { RoomEnvironment } from "../components/RoomEnvironment";
import { Control, Equipment } from "../components/Devices";
import { observeVisible, useDevices } from "../stores/useDevices";
import { Catalog, Preview } from "../components/Catalog";
import { Ledger } from "../components/Ledger";

export function Workspace({ info, onSession, openAccount, landingPage }) {
  const [page, setPage] = useState(landingPage);
  const [editing, setEditing] = useState(false);
  const [environmentRoom, setEnvironmentRoom] = useState("");
  const [types, setTypes] = useState([]);
  const [catalog, setCatalog] = useState(null);
  const [rows, setRows] = useState([]);
  const [typeSearch, setTypeSearch] = useState("");
  const [kind, setKind] = useState("");
  const emptyFilters = { keyword: "", category: "", roomId: "" };
  const [filters, setFilters] = useState(emptyFilters);
  const [revision, setRevision] = useState(0);
  const [modal, setModal] = useState(null);
  const [ledgerOpen, setLedgerOpen] = useState(false);
  const [template, setTemplate] = useState(null);
  const [mapItem, setMapItem] = useState("");
  const [placement, setPlacement] = useState(null);
  const templateTitle = useRef(null);
  const templateTrigger = useRef(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const manage = info.role === "admin";
  const house = info.houseId;
  const devices = useDevices(house);
  const houseName = info.houses.find((h) => h.houseId === house)?.name;
  useEffect(() => {
    if (template) templateTitle.current?.focus();
  }, [template]);
  async function call(path, options = {}) {
    try {
      return await api(path, { ...options, house });
    } catch (e) {
      if (
        options.method &&
        options.method !== "GET" &&
        (!e.status || e.status >= 500)
      ) {
        setRevision((n) => n + 1);
        throw new Error(e.message + "。请先核对已保存的记录。");
      }
      throw e;
    }
  }
  const roomName = (id) =>
    info.rooms.find((r) => r.roomId === id)?.name || "未分房";
  useEffect(() => {
    let active = true;
    Promise.all([call("furniture-types"), call("catalog")])
      .then(([list, c]) => {
        if (active) {
          setTypes(list.items);
          setCatalog(c);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [house, revision]);
  useEffect(() => {
    let active = true;
    setLoading(true);
    const query = new URLSearchParams();
    for (const [k, v] of Object.entries(filters)) if (v) query.set(k, v);
    let initial = true;
    async function load() {
      try {
        const data = await call("furniture?" + query);
        if (active) setRows(data.items);
      } catch (e) {
        if (active && initial) {
          setError(e.message);
        }
      } finally {
        initial = false;
        if (active) setLoading(false);
      }
    }
    const stop = observeVisible(load, ledgerOpen ? 2000 : 0);
    return () => {
      active = false;
      stop();
    };
  }, [house, filters, revision, ledgerOpen]);
  function go(to) {
    setPage(to);
    setError("");
    setNotice("");
    setModal(null);
    setPlacement(null);
    setTemplate(null);
    if (to === "equipment") setEditing(false);
  }
  function beginEdit() {
    setEditing(manage);
    go("layout");
  }
  function toggleEdit() {
    if (editing) {
      setEditing(false);
      go("library");
    } else beginEdit();
  }
  function selectMap(itemId) {
    setTemplate(null);
    setMapItem(itemId);
  }
  function closeLedger() {
    setLedgerOpen(false);
    setError("");
    setNotice("");
  }
  function showLedger() {
    setError("");
    setNotice("");
    setLedgerOpen(true);
  }
  function close() {
    setModal(null);
  }
  function refresh(message) {
    setRevision((n) => n + 1);
    setNotice(message);
    setError("");
    close();
  }
  async function act(task) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await task();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function saveTemplate(data) {
    const result = await call("furniture-types", {
      method: "POST",
      body: data,
    });
    if (!ledgerOpen) {
      setKind("");
      setTypeSearch(result.name);
      setPage("library");
    }
    refresh("已保存模板「" + result.name + "」");
  }
  async function saveItem(data) {
    const edit = modal.item;
    const result = await call(
      edit ? "furniture/" + encodeURIComponent(edit.itemId) : "furniture",
      {
        method: edit ? "PUT" : "POST",
        body: data,
      },
    );
    setLedgerOpen(true);
    if (!ledgerOpen) setFilters(emptyFilters);
    refresh("已保存「" + result.name + "」");
  }
  async function placeTemplate(spec, point) {
    await act(async () => {
      const result = await call("furniture", {
        method: "POST",
        body: { ...point, name: spec.name, typeId: spec.typeId, placed: true },
      });
      setPlacement(null);
      selectMap(result.itemId);
      refresh("已布放「" + result.name + "」");
    });
  }
  async function placeItem(item, point) {
    await act(async () => {
      await call("furniture/" + encodeURIComponent(item.itemId), {
        method: "PUT",
        body: {
          ...point,
          name: item.name,
          angle: item.angle,
          enabled: item.enabled,
          placed: true,
        },
      });
      setPlacement(null);
      selectMap(item.itemId);
      refresh("已布放「" + item.name + "」");
    });
  }
  function locate(item) {
    closeLedger();
    go("library");
    selectMap(item.itemId);
    if (manage && !item.placed) setPlacement({ itemId: item.itemId });
  }
  async function exchange(e) {
    const selected = e.target.files[0];
    e.target.value = "";
    if (!selected) return;
    await act(async () => {
      const result = await call("furniture/import", {
        method: "POST",
        raw: await selected.text(),
      });
      setFilters(emptyFilters);
      refresh("已导入 " + result.count + " 条记录");
    });
  }
  async function download() {
    const data = await call("furniture/export");
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = house + "-台账.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setNotice("已导出全屋 " + data.items.length + " 条记录");
  }
  const library = page === "library";
  function openTemplate(spec, trigger) {
    setMapItem("");
    setPlacement(null);
    templateTrigger.current = trigger;
    setTemplate(spec);
  }
  function closeTemplate() {
    setTemplate(null);
    setPlacement(null);
    templateTrigger.current?.focus();
  }
  function renderModal() {
    if (!modal || !catalog) return null;
    const { view, spec, item } = modal;
    if (view === "type")
      return (
        <Dialog key="type" title="新建模板" close={close}>
          <TemplateForm
            source={spec}
            catalog={catalog}
            save={saveTemplate}
            close={close}
          />
        </Dialog>
      );
    if (view === "item")
      return (
        <Dialog key="item" title={item ? "编辑物品" : "登记物品"} close={close}>
          <ItemForm
            item={item}
            spec={spec}
            types={types}
            registry={catalog.capabilities}
            rooms={info.rooms}
            save={saveItem}
            close={close}
          />
        </Dialog>
      );
    if (view === "delete")
      return (
        <Dialog key="delete" title="删除物品" close={close}>
          <div className="editor">
            <p>
              确认从{houseName}的台账移除「{item.name}」？
            </p>
            <code>{item.itemId}</code>
            <ErrorNotice error={error} />
            <footer>
              <button onClick={close}>取消</button>
              <button
                className="danger"
                disabled={busy}
                onClick={() =>
                  act(async () => {
                    await call("furniture/" + encodeURIComponent(item.itemId), {
                      method: "DELETE",
                    });
                    refresh("已删除「" + item.name + "」");
                  })
                }
              >
                确认删除
              </button>
            </footer>
          </div>
        </Dialog>
      );
    return (
      <Dialog key="detail" title={item.name} close={close}>
        <div className="editor">
          <div className="item-summary">
            <Art model id={spec.icon} />
            <div>
              <strong>{spec.name}</strong>
              <small>{spec.category}</small>
            </div>
          </div>
          <dl className="details">
            {[
              ["物品编号", item.itemId],
              ...(item.deviceId ? [["设备编号", item.deviceId]] : []),
              ["房间", roomName(item.roomId)],
              ["坐标", "(" + item.x + ", " + item.y + ")"],
              ["朝向", item.angle + "°"],
              ["布放状态", item.placed ? "已布放" : "待布放"],
              ...(item.deviceId ? [["启用状态", item.enabled ? "启用" : "停用"]] : []),
            ].map(([k, v]) => (
              <React.Fragment key={k}>
                <dt>{k}</dt>
                <dd className={k.endsWith("编号") ? "identifier" : undefined}>
                  {v}
                </dd>
              </React.Fragment>
            ))}
          </dl>
          {item.deviceId && (
            <Control
              device={devices.find((d) => d.deviceId === item.deviceId)}
              house={house}
              registry={catalog?.capabilities}
              hideId
            />
          )}
          {manage && (
            <footer>
              <button onClick={() => setModal({ view: "delete", item })}>
                <Trash2 size={16} />
                删除物品
              </button>
              <button
                className="primary"
                onClick={() => setModal({ view: "item", item, spec })}
              >
                <Pencil size={16} />
                编辑物品
              </button>
            </footer>
          )}
        </div>
      </Dialog>
    );
  }
  const feedback = (
    <>
      <ErrorNotice error={error} />
      {notice && <p className="notice" role="status">{notice}</p>}
    </>
  );
  const navigation = (
    <>
      <nav aria-label={editing ? "房屋编辑步骤" : "住宅导航"}>
        <button
          onClick={beginEdit}
          aria-current={page === "layout" ? "page" : undefined}
          className={page === "layout" ? "active" : ""}
        >
          <Grid2X2 />
          {editing ? "户型与门窗" : "房屋户型"}
        </button>
        <button
          aria-current={library ? "page" : undefined}
          className={library ? "active" : ""}
          onClick={() => go("library")}
        >
          <LayoutGrid />
          {editing ? "家具与台账" : "家具库"}
        </button>
        {editing && (
          <>
            <button onClick={() => go("scenes")}
              aria-current={page === "scenes" ? "page" : undefined} className={page === "scenes" ? "active" : ""}>
              <Users /> 场景与授权
            </button>
            <button onClick={() => go("environment")}
              aria-current={page === "environment" ? "page" : undefined} className={page === "environment" ? "active" : ""}>
              <Leaf /> 环境策略
            </button>
          </>
        )}
        <button
          aria-haspopup="dialog"
          onClick={showLedger}
        >
          <Archive />
          物品台账
        </button>
        <button
          onClick={() => go("equipment")}
          aria-current={page === "equipment" ? "page" : undefined}
          className={page === "equipment" ? "active" : ""}
        >
          <Router />
          设备与网关
        </button>
        <button onClick={() => { setEditing(false); go("guard"); }}
          aria-current={page === "guard" ? "page" : undefined} className={page === "guard" ? "active" : ""}>
          <ShieldCheck /> 静默守护
        </button>
      </nav>
      {library && (
        <section className="library-panel">
          <h2>家具库</h2>
          {manage && <p>拖入家具即可布放，或点选后查看模板。</p>}
          <Catalog
            types={types}
            catalog={catalog}
            kind={kind}
            setKind={setKind}
            typeSearch={typeSearch}
            setTypeSearch={setTypeSearch}
            selected={template?.typeId}
            onPreview={openTemplate}
            onCreate={manage && catalog ? () => setModal({ view: "type" }) : undefined}
            onDrag={manage ? (e, spec) => {
              e.dataTransfer.effectAllowed = "copy";
              e.dataTransfer.setData("application/x-home-template", spec.typeId);
            } : undefined}
          />
        </section>
      )}
    </>
  );
  return (
    <div className="shell">
      <header className="home-topbar">
        <Brand />
        <div className="house-picker">
          <House aria-hidden="true" size={18} />{" "}
          <select
            aria-label="当前房屋"
            disabled={busy}
            value={house}
            onChange={(e) =>
              act(async () =>
                onSession(
                  await call("session/house", {
                    method: "PUT",
                    body: { houseId: e.target.value },
                  }),
                ),
              )
            }
          >
            {info.houses.map((h) => (
              <option value={h.houseId} key={h.houseId}>
                {h.name}
              </option>
            ))}
          </select>
        </div>
        <button onClick={openAccount}>家庭账户与成员</button>
        {manage && page !== "equipment" && (
          <button className={editing ? "primary" : undefined} onClick={toggleEdit}>
            {editing ? "完成编辑" : "编辑房屋"}
          </button>
        )}
        <div className="side-bottom">
          <span className="avatar">{manage ? "管" : "员"}</span>
          <div>
            <b>{info.username}</b>
            <small>{manage ? "管理员" : "普通成员"}</small>
          </div>
          <button
            className="icon"
            aria-label="退出登录"
            onClick={() =>
              act(async () => {
                await call("logout", { method: "POST" });
                onSession(null);
              })
            }
          >
            <LogOut size={17} />
          </button>
        </div>
      </header>
      <main className={page === "equipment" ? "workspace home-workspace equipment-workspace" : "workspace home-workspace"}>
        {page === "equipment" ? (
          <>
            <aside className="library-rail rail" aria-label="房屋导航">{navigation}</aside>
            <section className="content">
              {!ledgerOpen && feedback}
              <Equipment info={info} devices={devices} registry={catalog?.capabilities}
                onChange={() => setRevision((n) => n + 1)} />
            </section>
          </>
        ) : (
          <HouseLayout
            info={info}
            devices={devices}
            types={types}
            registry={catalog?.capabilities}
            revision={revision}
            editing={editing}
            step={page}
            navigation={navigation}
            onBeginEdit={beginEdit}
            onRoomFocus={page === "environment" ? setEnvironmentRoom : undefined}
            focusedRoom={page === "environment" ? environmentRoom : ""}
            selected={mapItem}
            onSelect={selectMap}
            placement={placement}
            onPlaceTemplate={placeTemplate}
            onPlaceItem={placeItem}
            cancelPlacement={() => setPlacement(null)}
            busy={busy}
            feedback={!ledgerOpen && feedback}
            onChange={() => setRevision((n) => n + 1)}
            preview={page === "environment" ? (
              <RoomEnvironment info={info} devices={devices}
                focusedRoom={environmentRoom} onRoomFocus={setEnvironmentRoom} />
            ) : page === "scenes" ? (
              <Equipment key="editor-scenes" view="scenes" info={info} devices={devices} registry={catalog?.capabilities}
                onChange={() => setRevision((n) => n + 1)} />
            ) : page === "guard" ? (
              <Guardian info={info} devices={devices} registry={catalog?.capabilities} select={(deviceId) => {
                const device = devices.find((item) => item.deviceId === deviceId);
                if (device) { go("layout"); selectMap(device.itemId); }
              }} />
            ) : template && catalog && (
              <section className="template-inspector" aria-label="模板预览">
                <div className="row">
                  <h2 tabIndex={-1} ref={templateTitle}>{template.name}</h2>
                  <button type="button" className="icon" aria-label="关闭模板预览" onClick={closeTemplate}>
                    <X size={19} />
                  </button>
                </div>
                <Preview spec={template} catalog={catalog} manage={manage}
                  copy={() => setModal({ view: "type", spec: template })}
                  register={() => setModal({ view: "item", spec: template })}
                  place={() => setPlacement({ spec: template })}
                />
              </section>
            )}
          />
        )}
      </main>
      {ledgerOpen && (
        <Dialog title="物品台账" close={closeLedger} className="ledger-sheet">
          <div className="ledger-body">
            {feedback}
            <Ledger
              rooms={info.rooms}
              types={types}
              filters={filters}
              setFilters={setFilters}
              clearFilters={() => setFilters(emptyFilters)}
              rows={rows}
              loading={loading}
              manage={manage}
              busy={busy}
              importFile={exchange}
              exportFile={() => act(download)}
              register={catalog && types.length ? () => setModal({ view: "item" }) : undefined}
              create={catalog ? () => setModal({ view: "type" }) : undefined}
              onLocate={locate}
              onEdit={(item, spec) => setModal({ view: "item", item, spec })}
              onDelete={(item) => setModal({ view: "delete", item })}
              onDetail={(item, spec) => setModal({ view: "detail", item, spec })}
            />
          </div>
        </Dialog>
      )}
      {renderModal()}
    </div>
  );
}
