const G = GatewayDevices;
function renderEquipment(d) {
  for (const el of root.querySelectorAll("[data-physical]")) {
    const g = d.gateways.find((g) => g.id === el.dataset.physical);
    el.innerHTML =
      btn("addLamp", "添置吸顶灯", g.id) +
      btn("addFloor", "添置落地灯", g.id) +
      btn("addReading", "添置阅读灯", g.id) +
      btn("connection", g.online ? "断开网关" : "重新连接", g.id) +
      g.children
        .map(
          (c) =>
            "<p>" +
            esc(c.name) +
            " · " +
            (c.values.power ? "开" : "关") +
            " · 下发 " +
            (c.executions || 0) +
            " 次 " +
            btn("snapshot", "发送本次快照", g.id, c.id) +
            btn("press", "现场开关", g.id, c.id) +
            btn("sample", "发送温度采样", g.id, c.id) +
            btn("late", "补送旧采样", g.id, c.id) +
            btn("childOnline", c.online ? "断开电器" : "连接电器", g.id, c.id) +
            "</p>",
        )
        .join("");
  }
  for (const el of root.querySelectorAll("[data-equipment]")) {
    const h = d.houses.find((h) => h.id === el.dataset.equipment),
      g = d.gateways.find((g) => g.id === h.gateway);
    if (h.members[A.user()] !== "admin") continue;
    let html =
      "<h2>本屋设备</h2>" +
      btn("sync", "同步清单", h.id) +
      (g ? btn("unbind", "解绑网关", h.id) : "") +
      "<form>" +
      field("code", "新网关现场码") +
      btn("replace", "绑定替换网关", h.id) +
      "</form>";
    if ((h.maps || []).filter((m) => m.binding === h.binding).length > 1) {
      const mapped = h.maps.filter((m) => m.binding === h.binding),
        opts = mapped
          .map(
            (m) =>
              '<option value="' +
              esc(m.version) +
              '">' +
              esc(g.children.find((c) => c.id === m.child)?.name) +
              " · " +
              esc(m.device.slice(-6)) +
              "</option>",
          )
          .join("");
      html +=
        '<form><label>保留逻辑设备<select name="original">' +
        opts +
        '</select></label><label>改指现场电器<select name="target">' +
        opts +
        "</select></label>" +
        btn("remap", "确认改指并释放原关联", h.id) +
        "</form>";
    }
    for (const c of g?.children || []) {
      const m = h.maps?.find(
        (m) => m.binding === h.binding && m.child === c.id,
      );
      if (h.deleted?.includes(g.id + "/" + c.id)) {
        html +=
          "<p>" +
          esc(c.name) +
          btn("rejoin", "确认重新接入", h.id, c.id) +
          "</p>";
        continue;
      }
      if (!m) {
        const routed = (h.maps || []).filter(
          (m) =>
            m.binding === h.binding &&
            G.ledger(h).find((i) => i.id === m.device)?.type === c.type,
        );
        html +=
          "<form>" +
          esc(c.name) +
          ' <select name="item" aria-label="指认台账">' +
          G.candidates(h, c)
            .map(
              (v) =>
                '<option value="' +
                esc(v.id) +
                '">' +
                esc(v.name || v.id) +
                "</option>",
            )
            .join("") +
          routed
            .map(
              (m) =>
                '<option value="remap/' +
                m.device +
                '">改指 ' +
                esc(m.device) +
                "</option>",
            )
            .join("") +
          G.templates(h, c)
            .map(
              (t) =>
                '<option value="new/' +
                esc(t.id) +
                '">新建台账 · ' +
                esc(t.name) +
                "</option>",
            )
            .join("") +
          "</select>" +
          btn("map", "确认指认", h.id, c.id) +
          "</form>";
        continue;
      }
      const r = G.route(d, h, m.device),
        last = h.history?.[m.device]?.at(-1);
      html +=
        '<div class="logical">' +
        esc(c.name) +
        " · " +
        esc(m.device) +
        " · " +
        (r.ready ? "已核实" : "待核实") +
        " · " +
        (last ? (last.values.power ? "开" : "关") : "尚无回报") +
        " " +
        btn("control", "切换开关", h.id, m.device) +
        btn("forget", "删除关联设备", h.id, m.device) +
        "</div>";
    }
    if (h.removed?.length) {
      html +=
        "<details><summary>已移除设备的历史</summary>" +
        h.removed
          .map(
            (id) =>
              "<p>" +
              esc(id) +
              " · " +
              esc(
                JSON.stringify(h.history?.[id]?.at(-1)?.values || "尚无回报"),
              ) +
              "</p>",
          )
          .join("") +
        "</details>";
    }
    el.innerHTML = html;
  }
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
      !input.item || G.candidates(h, c).some((f) => f.id === input.item),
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
  if (action === "control")
    return G.send(
      d,
      h,
      target,
      { power: !r.child.values.power },
      A.user(),
      r.stamp,
      crypto.randomUUID(),
    );
  if (action === "forget") {
    (h.deleted ||= []).push(g.id + "/" + r.child.id);
    (h.removed ||= []).push(target);
    h.maps = h.maps.filter((m) => m !== r.m);
  }
}
