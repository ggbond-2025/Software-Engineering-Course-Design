import React, { useRef, useState } from "react";
import { Archive, Box, Download, List, MapPinned, Plus, Search, Upload } from "lucide-react";
import { LedgerMap } from "./LedgerMap";
import { Art } from "./ui";
import { connectionLabel } from "./DeviceIdentification";

export function Ledger({
  house, initialSelection, onRename, allItems, editLedger, pendingCount,
  rooms,
  types,
  filters,
  setFilters,
  clearFilters,
  rows,
  loading,
  manage,
  editing,
  devices,
  busy,
  importFile,
  exportFile,
  register,
  create,
  onLocate,
  onEdit,
  onDelete,
  onDetail,
}) {
  const file = useRef(null);
  const [mapView, showMap] = useState(false);
  const [selected, select] = useState(initialSelection);
  const activeItem = rows.find((row) => row.itemId === selected) ?? rows[0];
  const categories = [...new Set(types.map((t) => t.category))];
  const typeById = Object.fromEntries(types.map((t) => [t.typeId, t]));
  const roomName = (id) => rooms.find((r) => r.roomId === id)?.name || "未分房";
  return (
    <>
      <div className="toolbar ledger-tools">
        <select
          aria-label="筛选房间"
          value={filters.roomId}
          onChange={(e) => setFilters({ ...filters, roomId: e.target.value })}
        >
          <option value="">全部房间</option>
          {rooms.map((r) => (
            <option key={r.roomId} value={r.roomId}>
              {r.name}
            </option>
          ))}
        </select>
        <select
          aria-label="筛选类别"
          value={filters.category}
          onChange={(e) => setFilters({ ...filters, category: e.target.value })}
        >
          <option value="">全部类别</option>
          {categories.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <label className="search">
          <Search size={16} />
          <input
            aria-label="名称关键词"
            placeholder="搜索名称或备注"
            value={filters.keyword}
            onChange={(e) => setFilters({ ...filters, keyword: e.target.value })}
          />
        </label>
        <button onClick={clearFilters}>清空筛选</button>
        <div className="tabs ledger-switch" role="group" aria-label="台账视图">
          <button aria-pressed={!mapView} className={!mapView ? "selected" : ""} onClick={() => showMap(false)}><List size={16} />表格</button>
          <button aria-pressed={mapView} className={mapView ? "selected" : ""} onClick={() => showMap(true)}><MapPinned size={16} />位置视图</button>
        </div>
      </div>
      <div className="row list-head">
        <div className="section-label">
          <Box size={16} />
          物品清单 <b>{loading ? "…" : rows.length}</b>
        </div>
        {manage && !editing && <button onClick={editLedger}>编辑台账{pendingCount ? " · 待处理 " + pendingCount : ""}</button>}
        {manage && editing && (
          <div className="inline ledger-actions">
            <input
              ref={file}
              type="file"
              hidden
              accept=".json,application/json"
              aria-label="台账文件"
              onChange={importFile}
            />
            <button className="primary" disabled={busy || !register} onClick={register}>
              <Plus size={16} />
              登记物品
            </button>
            <button disabled={busy || !create} onClick={create}>新增模板</button>
            <button disabled={busy} onClick={() => file.current.click()}>
              <Upload size={15} />
              导入
            </button>
            <button disabled={busy} onClick={exportFile}>
              <Download size={15} />
              导出
            </button>
          </div>
        )}
      </div>
      {loading && !rows.length ? (
        <div className="empty">正在读取台账</div>
      ) : rows.length && mapView ? (
        <LedgerMap {...{ house, rows, allItems, typeById, roomName, activeItem, select, manage, onRename, onDetail, onLocate }} />
      ) : rows.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {["名称与备注", "房间与位置", "类别与模板", "状态", "操作"].map((s) => (
                  <th key={s}>{s}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => {
                const spec = typeById[item.typeId];
                const device = devices.find((entry) => entry.itemId === item.itemId);
                const active = item.connected && item.enabled;
                return (
                  <tr key={item.itemId} className={selected === item.itemId ? "ledger-current" : ""}>
                    <td>
                      <div className="table-name">
                        {spec && <Art model id={spec.images[0]} />}
                        <div>
                          <strong>{item.name}</strong>
                          {item.note && <small className="ledger-note">{item.note}</small>}
                          {item.deviceId && <small className="ledger-id" title={item.deviceId}>设备尾号 {item.deviceId.slice(-6)}</small>}
                        </div>
                      </div>
                    </td>
                    <td>
                      <button className="ledger-position" onClick={() => { select(item.itemId); showMap(true); }}>
                        <MapPinned size={15} />{roomName(item.roomId)}
                      </button>
                      <small>{item.placed ? `(${item.x}, ${item.y}) · ${item.angle}°` : "待布放"}</small>
                    </td>
                    <td>{item.category}<small>{spec?.name}</small></td>
                    <td>
                      {item.deviceId ? (
                        <>
                          <span className={active ? "state" : "state off"}>{connectionLabel(item)}</span>
                          {item.connected && device?.mapping && !device.ready &&
                            <small>{device.online ? "待核实" : "离线"}</small>}
                        </>
                      ) : "—"}
                    </td>
                    <td>
                      <div className="ledger-row-actions">
                        <button disabled={!spec} onClick={() => onDetail(item, spec)}>查看</button>
                        {manage && !editing && <button disabled={!spec} onClick={() => { select(item.itemId); onRename(item, spec); }}>改名与备注</button>}
                        {(item.placed || manage) && (
                          <button onClick={() => onLocate(item)}>{item.placed ? "定位" : "布放"}</button>
                        )}
                        {manage && editing && <>
                          <button disabled={!spec} onClick={() => onEdit(item, spec)}>编辑</button>
                          <button className="text-danger" onClick={() => onDelete(item)}>删除</button>
                        </>}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="empty">
          <Archive size={32} />
          <strong>{Object.values(filters).some(Boolean) ? "没有符合条件的物品" : "台账还是空的"}</strong>
        </div>
      )}
    </>
  );
}
