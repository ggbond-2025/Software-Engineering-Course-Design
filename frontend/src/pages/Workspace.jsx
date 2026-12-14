import React, { useEffect, useRef, useState } from "react";
import {
  History, Sparkles, Settings, MessagesSquare,
  Archive,
  Grid2X2,
  House,

  LayoutGrid,
  LogOut,
  Pencil,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { Art, Brand, Dialog, ErrorNotice } from "../components/ui";
import { ItemForm, RenameForm, TemplateForm } from "../components/forms";
import { HouseLayout } from "../components/HouseLayout";
import { Plans } from "../components/Plans";
import { Journal, Learning } from "../components/Household";
import { Guardian } from "../components/Guardian";
import { RoomEnvironment } from "../components/RoomEnvironment";
import { Control, Equipment } from "../components/Devices";
import { observeVisible, useDevices } from "../stores/useDevices";
import { Catalog, Preview } from "../components/Catalog";
import { Ledger } from "../components/Ledger";
import { connectionLabel, ItemIdentification, PendingDevices } from "../components/DeviceIdentification";

import { Briefing } from "../components/Briefing";
import { Assistant } from "../components/Assistant";
import { FloorProvider } from "../components/SpatialMap";
import { HouseAccess } from "./HouseAccess";

const emptyInventory = { pending: [], children: [], binding: null, synced: false };

export function Workspace({ info, onSession }) {
  const [page, setPage] = useState("briefing");
  const [context, setContext] = useState({});
  const [asking, setAsking] = useState(false);
  const [preset, setPreset] = useState(null);
  const fullPage = !["layout", "library"].includes(page);
  const [editing, setEditing] = useState(false);
  const [environmentRoom, setEnvironmentRoom] = useState("");
  const [types, setTypes] = useState([]);
  const [catalog, setCatalog] = useState(null);
  const [rows, setRows] = useState([]);
  const [registeredItems, setRegisteredItems] = useState([]);
  const [inventory, setInventory] = useState(emptyInventory);
  const [drawnRooms, setDrawnRooms] = useState([]);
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
  const ledgerRooms = [...new Map([...info.rooms, ...drawnRooms].map((room) => [room.roomId, room])).values()];
  const roomName = (id) =>
    ledgerRooms.find((r) => r.roomId === id)?.name || "未分房";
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
        const [data, all] = await Promise.all([
          call(query.size ? "furniture?" + query : "furniture"),
          query.size ? call("furniture") : null,
        ]);
        if (active) {
          setRows(data.items);
          setRegisteredItems((all ?? data).items);
        }
      } catch (e) {
        if (active && initial) {
          setError(e.message);
        }
      } finally {
        initial = false;
        if (active) setLoading(false);
      }
    }
    const stop = observeVisible(load, ledgerOpen || page === "library" ? 2000 : 0);
    return () => {
      active = false;
      stop();
    };
  }, [house, filters, revision, ledgerOpen, page]);
  useEffect(() => {
    if (!manage || !(editing || ledgerOpen || page === "equipment")) return;
    let active = true;
    const stop = observeVisible(async () => {
      try {
        const next = await api("house/gateway/pending", { house });
        if (active) setInventory(next);
      } catch {
        if (active) setInventory(emptyInventory);
      }
    });
    return () => { active = false; stop(); };
  }, [house, manage, editing, ledgerOpen, page, revision]);
  function go(to, options = {}) {
    setContext(options);
    setAsking(false);
    if (to !== "plans") setPreset(null);
    if (to === "environment") setEnvironmentRoom(options.roomId || "");
    setPage(to);
    if (to !== page) window.scrollTo(0, 0);
    setError("");
    setNotice("");
    setModal(null);
    setPlacement(null);
    setTemplate(null);
    if (!["layout", "library"].includes(to)) setEditing(false);
  }
  function beginEdit() {
    if (!manage) return;
    setEditing(true);
    go("layout");
  }
  function toggleEdit() {
    if (editing) {
      setEditing(false);
      go("layout");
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
  function editLedger() {
    beginEdit();
    showLedger();
  }
  async function identifyDevice(action, payload) {
    await call("house/gateway/" + action, { method: "POST", body: payload });
    setRevision((number) => number + 1);
    setNotice(action === "remap" ? "已改指设备，等待当前连接核实" : "已完成指认，等待当前连接核实");
    setError("");
  }
  function identification(item, allowRemap = false) {
    if (!editing || !manage || !item?.deviceId) return null;
    const latest = registeredItems.find((entry) => entry.itemId === item.itemId) ?? item;
    const spec = types.find((type) => type.typeId === latest.typeId);
    const currentDevice = devices.find((device) => device.deviceId === latest.deviceId);
    return <ItemIdentification key={latest.itemId + "-" + inventory.binding} item={latest} icon={spec?.icon}
      currentDevice={currentDevice} inventory={inventory} save={identifyDevice}
      busy={busy} allowRemap={allowRemap} />;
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
    if (!modal.fromMap) {
      setLedgerOpen(true);
      if (!ledgerOpen) setFilters(emptyFilters);
    }
    refresh("已保存「" + result.name + "」");
  }
  async function placeTemplate(spec, point) {
    if (!manage || !editing) return;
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
    if (!manage || !editing) return;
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
    if (!item.placed && manage) {
      beginEdit();
      setPlacement({ itemId: item.itemId });
    } else {
      go("layout");
    }
    selectMap(item.itemId);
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
  const library = editing && page === "library";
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
    if (view === "rename" && manage)
      return <Dialog key="rename" title="修改名称和备注" close={close}>
        <RenameForm item={item} spec={spec} room={roomName(item.roomId)} close={close} save={async (body) => {
          const updated = await call("furniture/" + encodeURIComponent(item.itemId), { method: "PATCH", body });
          const matches = [updated.name, updated.note ?? ""].some((text) =>
            text.toLowerCase().includes(filters.keyword.toLowerCase()));
          refresh(`已保存「${updated.name}」的名称和备注` + (matches ? "" : "。新内容不符合当前筛选，清空筛选即可查看。"));
        }} />
      </Dialog>;
    if (view === "item" && editing && manage)
      return (
        <Dialog key="item" title={item ? "编辑物品" : "登记物品"} close={close}>
          <ItemForm
            item={item}
            spec={spec}
            types={types}
            registry={catalog.capabilities}
            rooms={ledgerRooms}
            save={saveItem}
            close={close}
            identification={identification(item, true)}
          />
        </Dialog>
      );
    if (view === "delete" && editing && manage)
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
                    if (mapItem === item.itemId) selectMap("");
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
              ["备注", item.note || "暂无备注"],
              ["坐标", "(" + item.x + ", " + item.y + ")"],
              ["朝向", item.angle + "°"],
              ["布放状态", item.placed ? "已布放" : "待布放"],
              ...(item.deviceId ? [["接入状态", connectionLabel(item)]] : []),
            ].map(([k, v]) => (
              <React.Fragment key={k}>
                <dt>{k}</dt>
                <dd className={k.endsWith("编号") ? "identifier" : undefined}>
                  {v}
                </dd>
              </React.Fragment>
            ))}
          </dl>
          {!editing && item.deviceId && (
            <Control
              device={devices.find((d) => d.deviceId === item.deviceId)}
              house={house}
              registry={catalog?.capabilities}
              hideId
            />
          )}
          {manage && editing && (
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
  function locateDevice(id) {
    const target = registeredItems.find(item => item.deviceId === id);
    if (target?.placed) { go("layout"); selectMap(target.itemId); }
    else go("equipment", { deviceId: id });
  }
  const groups = [
    ["家庭管家", Sparkles, [["briefing"]]],
    ["我的家", House, [["layout", "房屋户型"], ["ledger", "物品台账"], ["equipment", "设备接入"]]],
    ["智能生活", LayoutGrid, [["scenes", "我的场景"], ["plans", "家庭计划"], ...(manage ? [["environment", "环境策略"], ["learning", "场景学习"]] : [])]],
    ["家庭守护", ShieldCheck, [["guard", "当前守护"], ["alerts", "巡检与提醒"], ...(manage ? [["guard-settings", "守护规则"]] : [])]],
    ["家庭记录", History, [["journal"]]],
    ["设置中心", Settings, [["settings", "房屋管理"], ["members", "成员与权限"], ...(manage ? [["gateway", "网关管理"], ["backup", "数据备份"]] : [])]],
  ];
  const group = groups.find(([, , tabs]) => tabs.some(([id]) => id === (library ? "layout" : page)));
  const tabs = group[2].length > 1 && <nav className="section-tabs" aria-label={group[0] + "栏目"}>
    {group[2].map(([id, text]) => <button key={id} aria-current={id === page ? "page" : undefined}
      className={id === page ? "active" : ""} onClick={() => id === "ledger" ? showLedger() : go(id)}>{text}</button>)}
  </nav>;
  const navigation = (
    <>
      {!editing && <nav className="primary-nav" aria-label="住宅导航">
        {groups.map(([title, Icon, sections]) => <button key={title} aria-current={title === group[0] ? "page" : undefined}
          className={title === group[0] ? "active" : ""} onClick={() => go(sections[0][0])}><Icon />{title}</button>)}
      </nav>}
      {!editing && !fullPage && tabs}
      {editing && <nav aria-label="房屋编辑步骤">
        <button className={!library ? "active" : ""} onClick={() => go("layout")}><Grid2X2 />户型与门窗</button>
        <button className={library ? "active" : ""} onClick={() => go("library")}><LayoutGrid />家具库</button>
        <button aria-haspopup="dialog" onClick={showLedger}><Archive />物品台账</button>
      </nav>}
      {library && (
        <section className="library-panel">
          <h2>家具库</h2>
          {manage && <p>拖入家具即可布放，或点选后查看模板。</p>}
          <Catalog
            types={types}
            catalog={catalog}
            registeredItems={registeredItems}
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
        {!editing && <button className="ask" onClick={()=>setAsking(true)}><MessagesSquare size={16}/>问管家</button>}
        {manage && (editing || page === "layout") && (
          <button className={editing ? "primary" : undefined} onClick={toggleEdit}>
            {editing ? "完成编辑" : "编辑户型"}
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
      <FloorProvider house={house} items={registeredItems} types={types} devices={devices}>
      <main className={fullPage ? "workspace home-workspace equipment-workspace" : "workspace home-workspace"}>
        {fullPage ? (
          <>
            <aside className="library-rail rail" aria-label="房屋导航">{navigation}</aside>
            <section key={page} className="content desk">
              {tabs}
              {!ledgerOpen && feedback}
              {page === "briefing" && <Briefing registry={catalog?.capabilities} info={info} devices={devices} go={go} locate={locateDevice} ask={()=>setAsking(true)} />}
              {page === "plans" && <Plans info={info} devices={devices} registry={catalog?.capabilities} preset={preset} />}
              {page === "journal" && <Journal info={info} devices={devices} registry={catalog?.capabilities} go={go} locate={locateDevice} />}
              {page === "learning" && <Learning info={info} devices={devices} registry={catalog?.capabilities}
                schedule={(suggestion) => { setPreset(suggestion); go("plans"); }} />}
              {page === "environment" && <RoomEnvironment info={info} devices={devices} rooms={ledgerRooms}
                focusedRoom={environmentRoom} onRoomFocus={setEnvironmentRoom} />}
              {["guard", "alerts", "guard-settings"].includes(page) && <Guardian initialDevice={context.deviceId} mode={page === "guard-settings" ? "settings" : page === "alerts" ? "alerts" : "daily"}
                info={info} devices={devices} registry={catalog?.capabilities} select={locateDevice} />}
              {["settings", "members"].includes(page) && <HouseAccess section={page} info={info} onSession={onSession} />}
              {page === "backup" && <section className="service-card house-actions"><button onClick={beginEdit}>户型导入与导出</button><button onClick={editLedger}>台账导入与导出</button></section>}
              {["equipment", "scenes", "gateway", "backup", "members"].includes(page) && <Equipment view={page} info={info} devices={devices} rooms={ledgerRooms}
                registry={catalog?.capabilities} pendingCount={inventory.pending.length} openLedger={editLedger} go={go}
                focusedDevice={context.deviceId} initialScene={context.sceneId} initialRun={context.runId}
                onChange={() => setRevision((n) => n + 1)} />}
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
            onLayoutRoomsChange={setDrawnRooms}
            renderIdentification={(item) => identification(item)}
            selected={mapItem}
            onSelect={selectMap}
            placement={placement}
            onPlaceTemplate={placeTemplate}
            onPlaceItem={placeItem}
            onEditItem={(item, spec) => setModal({ view: "item", item, spec, fromMap: true })}
            onDeleteItem={(item) => setModal({ view: "delete", item })}
            cancelPlacement={() => setPlacement(null)}
            busy={busy}
            feedback={!ledgerOpen && feedback}
            onChange={() => setRevision((n) => n + 1)}
            preview={template && catalog && (
              <section className="template-inspector" aria-label="模板预览">
                <div className="row">
                  <h2 tabIndex={-1} ref={templateTitle}>{template.name}</h2>
                  <button type="button" className="icon" aria-label="关闭模板预览" onClick={closeTemplate}>
                    <X size={19} />
                  </button>
                </div>
                <Preview spec={template} catalog={catalog} manage={manage} registeredItems={registeredItems}
                  placeExisting={locate}
                  copy={() => setModal({ view: "type", spec: template })}
                  register={() => setModal({ view: "item", spec: template })}
                  place={() => setPlacement({ spec: template })}
                />
              </section>
            )}
          />
        )}
      </main>
      {asking && <Dialog title="问管家" close={()=>setAsking(false)} className="ask-dialog">
        <Assistant house={house} devices={devices} registry={catalog?.capabilities} onSelect={id=>selectMap(devices.find(d=>d.deviceId===id)?.itemId)} go={go} />
      </Dialog>}
      </FloorProvider>
      {ledgerOpen && (
        <Dialog title="物品台账" close={closeLedger} className="ledger-sheet">
          <div className="ledger-body">
            {feedback}
            {manage && editing && <PendingDevices inventory={inventory} rooms={ledgerRooms} types={types} busy={busy}
              save={(action, body) => act(() => identifyDevice(action, body))} />}
            <Ledger
              editLedger={editLedger}
              pendingCount={inventory.pending.length}
              house={house}
              allItems={registeredItems}
              initialSelection={mapItem}
              onRename={(item, spec) => setModal({ view: "rename", item, spec })}
              rooms={ledgerRooms}
              types={types}
              filters={filters}
              setFilters={setFilters}
              clearFilters={() => setFilters(emptyFilters)}
              rows={rows}
              loading={loading}
              manage={manage}
              editing={editing}
              devices={devices}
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
