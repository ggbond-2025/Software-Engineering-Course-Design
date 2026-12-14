const labels = {
  name: "名称",
  note: "物品备注",
  x: "横坐标",
  y: "纵坐标",
  roomId: "房间",
  images: "示意图",
  capabilities: "设备能力",
  kind: "类型",
  category: "类别",
  trigger: "场景条件",
  icon: "图标",
  enabled: "启用状态",
  account: "登录",
  pairingCode: "现场配对码",
  gateway: "网关",
  file: "文件",
  itemId: "物品编号",
  deviceId: "设备编号",
  device: "设备",
  time: "计划时间",
  scheduledAt: "定时时间",
  requestId: "请求编号",
  typeId: "模板",
  "size[0]": "宽度",
  "size[1]": "深度",
  "size[2]": "高度",
};

export function requestId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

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
    failure.detail = data;
    if (res.status === 401 && path !== "login") window.dispatchEvent(new Event("session-ended"));
    throw failure;
  }
  return withVersion ? { data, version: res.headers.get("ETag") } : data;
}
