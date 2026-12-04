const G = GatewayDevices;
function renderEquipment(d) {
  for (const el of root.querySelectorAll("[data-physical]")) {
    const g = d.gateways.find((g) => g.id === el.dataset.physical);
    el.innerHTML =
      '<h3>现场设备</h3><div class="service-actions">' + btn("addLamp", "添置吸顶灯", g.id) +
      btn("addFloor", "添置落地灯", g.id) +
      btn("addReading", "添置阅读灯", g.id) +
      btn("connection", g.online ? "断开网关" : "重新连接", g.id) + "</div>" +
      g.children
        .map(
          (c) =>
            '<div class="device-row"><p>' +
            esc(c.name) +
            " · " +
            (c.values.power ? "开" : "关") +
            " · 下发 " +
            (c.executions || 0) +
            ' 次</p><div class="service-actions">' +
            btn("snapshot", "发送本次快照", g.id, c.id) +
            btn("press", "现场开关", g.id, c.id) +
            btn("sample", "发送温度采样", g.id, c.id) +
            btn("late", "补送旧采样", g.id, c.id) +
            btn("childOnline", c.online ? "断开电器" : "连接电器", g.id, c.id) +
            "</div></div>",
        )
        .join("");
  }
  for (const el of root.querySelectorAll("[data-equipment]")) {
    const h = d.houses.find((h) => h.id === el.dataset.equipment),
      g = d.gateways.find((g) => g.id === h.gateway);
    const manager = h.members[A.user()] === "admin";
    let gateway = manager ?
      '<section class="service-card"><h2>本屋网关</h2><p class="service-meta">' +
      (g ? (g.online ? "已连接" : "网关离线") + " · " + (h.inventory || []).length + " 台已发现电器" : "已解绑") +
      '</p><div class="service-actions">' +
      btn("sync", "同步清单", h.id) + (g ? btn("unbind", "解绑网关", h.id) : "") +
      '</div><form class="service-form">' + field("code", "新网关现场码") +
      btn("replace", "绑定替换网关", h.id) + '</form>' : "";
    const routes = (h.maps || []).filter((m) => m.binding === h.binding);
    const pending = [], mapped = [];
    if (manager && g && routes.length > 1) {
      const opts = routes.map((m) => option(m.version,
        g.children.find((c) => c.id === m.child)?.name + " · " + m.device.slice(-6))).join("");
      gateway += '<form class="service-form"><label>保留逻辑设备 <select name="original">' +
        opts + '</select></label><label>改指现场电器 <select name="target">' + opts +
        "</select></label>" + btn("remap", "确认改指并释放原关联", h.id) + "</form>";
    }
    for (const c of g?.children || []) {
      const m = routes.find((row) => row.child === c.id);
      if (!manager && (!m || !G.allowed(h, m.device, A.user(), ["power"]))) continue;
      if (!m && !h.inventory?.includes(c.id)) continue;
      if (h.deleted?.includes(g.id + "/" + c.id)) {
        pending.push('<div class="device-row service-actions">' +
          esc(c.name) + btn("rejoin", "确认重新接入", h.id, c.id) + "</div>");
        continue;
      }
      if (!m) {
        const routed = routes.filter((row) => G.ledger(h).find((i) => i.id === row.device)?.type === c.type);
        pending.push('<form class="service-form device-row">' + esc(c.name) +
          ' <select name="item" aria-label="指认台账" required><option value="" disabled selected>选择关联方式</option>' +
          G.candidates(h, c).map((v) => option(v.id, (v.name || v.id) + " · 原编号 " + v.id.slice(-6))).join("") +
          routed.map((row) => option("remap/" + row.device, "改指原设备 · " + row.device.slice(-6))).join("") +
          G.templates(h, c).map((t) => option("new/" + t.id, "新建台账 · " + t.name)).join("") +
          "</select>" + btn("map", "确认指认", h.id, c.id) + "</form>");
        continue;
      }
      const state = G.route(d, h, m.device), last = h.history?.[m.device]?.at(-1);
      mapped.push('<div class="logical device-row"><p>' +
        esc(c.name) + " · " + esc(m.device) + " · " + (state.ready ? "已核实" : "待核实") +
        " · " + (last ? (last.values.power ? "开" : "关") : "尚无回报") +
        '</p><div class="service-actions">' + btn("control", "切换开关", h.id, m.device) +
        (manager ? btn("forget", "删除关联设备", h.id, m.device) : "") + "</div></div>");
    }
    let history = "";
    if (manager && h.removed?.length) {
      history = "<details><summary>已移除设备的历史</summary>" +
        h.removed.map((id) => "<p>" + esc(id) + " · " +
          esc(JSON.stringify(h.history?.[id]?.at(-1)?.values || "尚无回报")) + "</p>").join("") +
        "</details>";
    }
    el.innerHTML = (manager ? gateway + "</section>" : "") +
      (manager && g ? '<section class="service-card"><h2>待指认电器</h2>' +
        (pending.join("") || "<p>暂无待指认电器</p>") + "</section>" : "") +
      '<section class="service-card"><h2>设备清单</h2>' +
      (mapped.join("") || "<p>暂无可用设备</p>") + history + "</section>";
  }
}
function option(value, label) {
  return '<option value="' + esc(value) + '">' + esc(label) + "</option>";
}
function equipmentAction(d, action, id, target, input) {
  if (
    [
      "addLamp",
      "addFloor",
      "addReading",
      "connection",
      "snapshot",
      "press",
      "childOnline",
      "sample",
      "late",
    ].includes(action)
  ) {
    const g = d.gateways.find((g) => g.id === id),
      h = d.houses.find((h) => h.id === g.house);
    if (action.startsWith("add")) {
      const [type, label] = {
        addLamp: ["lamp", "吸顶灯"],
        addFloor: ["floorLamp", "落地灯"],
        addReading: ["readingLamp", "阅读灯"],
      }[action];
      g.children.push({
        id: crypto.randomUUID(),
        type,
        name: label + " " + (g.children.length + 1),
        online: true,
        values: { power: false, brightness: 50, kelvin: 3000 },
      });
      return;
    }
    if (action === "connection") {
      g.online = !g.online;
      g.connection = crypto.randomUUID();
      return;
    }
    const c = g.children.find((c) => c.id === target),
      m = h?.maps?.find((m) => m.binding === h.binding && m.child === target);
    if (action === "childOnline") {
      c.online = !c.online;
      if (m) m.verified = null;
      return;
    }
    if (action === "sample" || action === "late") {
      if (action === "sample") {
        A.requireValue(
          h && m && G.route(d, h, m.device).ready,
          "先关联并发送快照",
        );
        g.lastSample = {
          id: crypto.randomUUID(),
          device: m.device,
          stamp: h.binding + "/" + m.version,
          connection: g.connection,
          reading: { temperature: 26, humidity: null, lux: null },
        };
      }
      const sample = g.lastSample;
      A.requireValue(
        h &&
          sample &&
          G.route(d, h, sample.device).stamp === sample.stamp &&
          sample.connection === g.connection,
        "旧连接采样已忽略",
      );
      h.sample = sample;
      return;
    }
    if (action === "press") c.values.power = !c.values.power;
    if (
      g.online &&
      c.online &&
      m &&
      (action === "snapshot" || m.verified === g.connection)
    )
      G.record(h, m, c, g, action === "snapshot" ? "连接快照" : "现场开关");
    return;
  }
  if (action === "control") {
    const house = d.houses.find((entry) => entry.id === id && entry.members[A.user()]);
    A.requireValue(house, "当前账号无权访问此房屋");
    const current = G.route(d, house, target);
    return G.send(d, house, target, { power: !current.child?.values.power }, A.user(),
      current.stamp, crypto.randomUUID());
  }
  const h = A.admin(d, id),
    g = d.gateways.find((g) => g.id === h.gateway);
  if (action === "remap") {
    const from = h.maps.find(
        (m) => m.binding === h.binding && m.version === input.original,
      ),
      to = h.maps.find(
        (m) => m.binding === h.binding && m.version === input.target,
      );
    const child = g.children.find((c) => c.id === to?.child);
    A.requireValue(
      from &&
        to &&
        from !== to &&
        child.type === g.children.find((c) => c.id === from.child)?.type,
      "请选择另一台同型电器",
    );
    h.maps = h.maps.filter((m) => m !== from && m !== to);
    G.map(h, child, from.device);
    return;
  }
  if (action === "sync") return G.sync(d, h);
  if (action === "unbind") return G.detach(d, h);
  if (action === "replace") {
    const fresh = A.freeGateway(d, input.code);
    G.detach(d, h);
    A.bind(fresh, h);
    return G.sync(d, h);
  }
  const c = g.children.find((x) => x.id === target);
  if (action === "map") {
    A.requireValue(c && h.inventory?.includes(c.id), "请先同步本次设备清单");
    A.requireValue(
      !h.maps?.some((m) => m.binding === h.binding && m.child === target),
      "已关联",
    );
    if (input.item?.startsWith("new/")) {
      const type = input.item.slice(4);
      A.requireValue(
        G.templates(h, c).some((t) => t.id === type),
        "请指定兼容模板",
      );
      G.map(h, c, null, type);
      return;
    }
    if (input.item?.startsWith("remap/")) {
      const id = input.item.slice(6),
        old = G.route(d, h, id);
      A.requireValue(old.child?.type === c.type, "设备类型不匹配");
      h.maps = h.maps.filter((m) => m !== old.m);
      G.map(h, c, id);
      return;
    }
    A.requireValue(
      G.candidates(h, c).some((f) => f.id === input.item),
      "台账不可指认",
    );
    G.map(h, c, input.item);
    return;
  }
  if (action === "rejoin") {
    h.deleted = h.deleted.filter((x) => x !== g.id + "/" + c.id);
    G.map(h, c);
    return;
  }
  const r = G.route(d, h, target);
  if (action === "forget") {
    (h.deleted ||= []).push(g.id + "/" + r.child.id);
    (h.removed ||= []).push(target);
    h.maps = h.maps.filter((m) => m !== r.m);
  }
}
