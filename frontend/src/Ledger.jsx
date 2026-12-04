import React, { useRef } from "react";
import { Archive, ArrowRight, Box, Download, Search, Upload } from "lucide-react";
import { Art } from "./ui";

export function Ledger({
  rooms,
  types,
  filters,
  setFilters,
  clearFilters,
  rows,
  loading,
  manage,
  busy,
  importFile,
  exportFile,
  chooseType,
  onDetail,
}) {
  const file = useRef(null);
  const categories = [...new Set(types.map((t) => t.category))];
  const typeById = Object.fromEntries(types.map((t) => [t.typeId, t]));
  const roomName = (id) => rooms.find((r) => r.roomId === id)?.name || "未分房";
  return (
    <>
      <div className="toolbar ledger-tools">
        <label className="search">
          <Search size={16} />
          <input
            aria-label="名称关键词"
            placeholder="搜索物品名称"
            value={filters.keyword}
            onChange={(e) => setFilters({ ...filters, keyword: e.target.value })}
          />
        </label>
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
        <button onClick={clearFilters}>清空筛选</button>
      </div>
      <div className="row list-head">
        <div className="section-label">
          <Box size={16} />
          物品清单 <b>{loading ? "…" : rows.length}</b>
        </div>
        {manage && (
          <div className="inline">
            <input
              ref={file}
              type="file"
              hidden
              accept=".json,application/json"
              aria-label="台账文件"
              onChange={importFile}
            />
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
      {loading ? (
        <div className="empty">正在读取台账</div>
      ) : rows.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {["物品名称", "房间", "坐标", "布放状态", "启用状态", "资料"].map((s) => (
                  <th key={s}>{s}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <tr key={item.itemId}>
                  <td>
                    <div className="table-name">
                      {typeById[item.typeId] && <Art model id={typeById[item.typeId].icon} />}
                      <div>
                        <strong>{item.name}</strong>
                        <small>{item.category}</small>
                      </div>
                    </div>
                  </td>
                  <td>{roomName(item.roomId)}</td>
                  <td>
                    ({item.x}, {item.y})
                  </td>
                  <td>{item.placed ? "已布放" : "待布放"}</td>
                  <td>
                    <span className={item.enabled ? "state" : "state off"}>
                      {item.enabled ? "启用" : "停用"}
                    </span>
                  </td>
                  <td>
                    <button
                      disabled={!typeById[item.typeId]}
                      onClick={() => onDetail(item, typeById[item.typeId])}
                    >
                      查看
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="empty">
          <Archive size={32} />
          <strong>{Object.values(filters).some(Boolean) ? "没有符合条件的物品" : "台账还是空的"}</strong>
          {!Object.values(filters).some(Boolean) && manage && (
            <button onClick={chooseType}>
              前往家具库
              <ArrowRight size={15} />
            </button>
          )}
        </div>
      )}
    </>
  );
}
