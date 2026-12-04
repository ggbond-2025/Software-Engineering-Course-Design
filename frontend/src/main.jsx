import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Archive,
  House,
  LayoutGrid,
  LogOut,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { api, Art, Brand, Dialog, ErrorNotice } from "./ui";
import { ItemForm, TemplateForm } from "./forms";
import { HouseLayout } from "./HouseLayout";
import { Control, Equipment, useDevices } from "./Devices";
import { HouseAccess } from "./HouseAccess";
import { Login } from "./Login";
import { Catalog, Preview } from "./Catalog";
import { Ledger } from "./Ledger";
import "./style.css";

function Workspace({ info, onSession, openAccount }) {
  const [page, setPage] = useState("library");
  const [types, setTypes] = useState([]);
  const [catalog, setCatalog] = useState(null);
  const [rows, setRows] = useState([]);
  const [typeSearch, setTypeSearch] = useState("");
  const [kind, setKind] = useState("");
  const emptyFilters = { keyword: "", category: "", roomId: "" };
  const [filters, setFilters] = useState(emptyFilters);
  const [revision, setRevision] = useState(0);
  const [modal, setModal] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const manage = info.role === "admin";
  const house = info.houseId;
  const devices = useDevices(house);
  const houseName = info.houses.find((h) => h.houseId === house)?.name;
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
    call("furniture?" + query)
      .then((data) => {
        if (active) setRows(data.items);
      })
      .catch((e) => {
        if (active) {
          setRows([]);
          setError(e.message);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [house, filters, revision]);
  function go(to) {
    setPage(to);
    setError("");
    setNotice("");
    setModal(null);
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
    setKind("");
    setTypeSearch(result.name);
    setPage("library");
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
    setPage("ledger");
    setFilters(emptyFilters);
    refresh("已保存「" + result.name + "」");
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
  function chooseType() {
    go("library");
    setTypeSearch("");
    setKind("");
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
    if (view === "preview")
      return (
        <Dialog key="preview" title={spec.name} close={close}>
          <Preview
            spec={spec}
            catalog={catalog}
            manage={manage}
            copy={() => setModal({ view: "type", spec })}
            register={() => setModal({ view: "item", spec })}
          />
        </Dialog>
      );
    if (view === "item")
      return (
        <Dialog key="item" title={item ? "编辑物品" : "登记物品"} close={close}>
          <ItemForm
            item={item}
            spec={spec}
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
              ["设备编号", item.deviceId || "无"],
              ["房间", roomName(item.roomId)],
              ["坐标", "(" + item.x + ", " + item.y + ")"],
              ["朝向", item.angle + "°"],
              ["布放状态", item.placed ? "已布放" : "待布放"],
              ["启用状态", item.enabled ? "启用" : "停用"],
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
  return (
    <div className="shell">
      <aside className="sidebar">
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
        <div className="side-label">住宅管理</div>
        <nav aria-label="住宅导航">
          <button
            onClick={() => go("equipment")}
            className={page === "equipment" ? "active" : ""}
          >
            设备与网关
          </button>
          <button
            onClick={() => go("layout")}
            className={page === "layout" ? "active" : ""}
          >
            房屋户型
          </button>
          <button
            aria-current={library ? "page" : undefined}
            className={library ? "active" : ""}
            onClick={() => go("library")}
          >
            <LayoutGrid />
            家具库
          </button>
          <button
            aria-current={page === "ledger" ? "page" : undefined}
            className={page === "ledger" ? "active" : ""}
            onClick={() => go("ledger")}
          >
            <Archive />
            物品台账
          </button>
        </nav>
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
      </aside>
      <main className="workspace">
        <section className="content">
          {page === "equipment" ? (
            <Equipment
              info={info}
              devices={devices}
              onChange={() => setRevision((n) => n + 1)}
            />
          ) : page === "layout" ? (
            <HouseLayout
              info={info}
              devices={devices}
              onChange={() => setRevision((n) => n + 1)}
            />
          ) : (
            <>
              <div className="page-head">
                <div>
                  <h1>{library ? "家具库" : "物品台账"}</h1>
                  <p>
                    {library
                      ? "选择家具或电器模板，查看尺寸和能力后登记。"
                      : "按房间、类别或名称查找家中的物品。"}
                  </p>
                </div>
                {manage && (
                  <button
                    className="primary"
                    disabled={!catalog}
                    onClick={() =>
                      library ? setModal({ view: "type" }) : chooseType()
                    }
                  >
                    <Plus size={17} />
                    {library ? "新建模板" : "登记物品"}
                  </button>
                )}
              </div>
              <ErrorNotice error={error} />
              {notice && (
                <p className="notice" role="status">
                  {notice}
                </p>
              )}
              {library ? (
                <Catalog
                  types={types}
                  catalog={catalog}
                  kind={kind}
                  setKind={setKind}
                  typeSearch={typeSearch}
                  setTypeSearch={setTypeSearch}
                  onPreview={(spec) => setModal({ view: "preview", spec })}
                />
              ) : (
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
                  chooseType={chooseType}
                  onDetail={(item, spec) =>
                    setModal({ view: "detail", item, spec })
                  }
                />
              )}
            </>
          )}
        </section>
      </main>
      {renderModal()}
    </div>
  );
}

function App() {
  const [info, setInfo] = useState(undefined);
  const [error, setError] = useState("");
  const [access, setAccess] = useState(false);
  useEffect(() => {
    if (!info) return;
    let active = true;
    const refresh = () =>
      api("session")
        .then((current) => {
          if (active)
            setInfo((previous) =>
              JSON.stringify(previous) === JSON.stringify(current)
                ? previous
                : current,
            );
        })
        .catch(() => {});
    const timer = setInterval(refresh, 1200);
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [info?.username]);
  useEffect(() => {
    const ended = () => setInfo(null);
    window.addEventListener("session-ended", ended);
    api("session")
      .then(setInfo)
      .catch((e) => {
        if (e.status !== 401) setError(e.message);
      });
    return () => window.removeEventListener("session-ended", ended);
  }, []);
  if (info === undefined)
    return (
      <main className="empty">
        {error || "正在连接本地服务"}
        {error && <button onClick={() => location.reload()}>重试</button>}
      </main>
    );
  if (info && (access || !info.houseId))
    return (
      <HouseAccess
        key={info.username + "/" + info.houseId}
        info={info}
        onSession={(next, claimed) => {
          if (claimed) setAccess(true);
          setInfo(next);
        }}
        close={() => setAccess(false)}
      />
    );
  return info ? (
    <Workspace
      key={info.username + "/" + info.houseId + "/" + info.role}
      info={info}
      onSession={setInfo}
      openAccount={() => setAccess(true)}
    />
  ) : (
    <Login onLogin={setInfo} />
  );
}

createRoot(document.getElementById("root")).render(<App />);
