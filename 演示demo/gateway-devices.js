const GatewayDevices = (() => {
  const A = GatewayAccess;
  function plan(h) {
    return (
      JSON.parse(localStorage.getItem(DemoRun.key("habitat-demo-261124-v1-" + h.id)))
        ?.plan || { furniture: [], templates: [] }
    );
  }
  function ledger(h) {
    const items = new Map((h.items || []).map((v) => [v.id, v]));
    for (const f of plan(h).furniture) items.set(f.id, f);
    return [...items.values()].filter((v) => !h.removed?.includes(v.id));
  }
  function route(d, h, id) {
    const g = d.gateways.find((g) => g.id === h.gateway),
      m = h.maps?.find((m) => m.device === id && m.binding === h.binding);
    const child = g?.children.find((c) => c.id === m?.child);
    const ready = Boolean(
      g?.online &&
        child?.online &&
        m?.verified === g.connection &&
        g.connection,
    );
    return {
      g,
      m,
      child,
      ready,
      stamp: m ? h.binding + "/" + m.version : null,
    };
  }
  function record(h, m, c, g, source) {
    m.verified = g.connection;
    h.history ||= {};
    const rows = (h.history[m.device] ||= []);
    rows.push({
      seq: (rows.at(-1)?.seq || 0) + 1,
      at: Date.now(),
      source,
      values: { ...c.values },
    });
    if (rows.length > 100) rows.shift();
  }
  function allowed(h, id, actor, keys, location = {}) {
    const item = ledger(h).find((i) => i.id === id);
    const grants = h.grants?.[actor],
      layout = plan(h);
    const all =
      h.members[actor] === "admin" ||
      grants?.devices?.includes(id) ||
      grants?.rooms?.includes(location.room || item?.roomId);
    const basic =
      location.basic ??
      (item?.type === "lamp" && item.roomId === layout.livingRoomId);
    return Boolean(
      item &&
        item.enabled !== false &&
        h.members[actor] &&
        (all ||
          (basic &&
            keys.every((k) =>
              ["power", "brightness"].includes(k),
            ))),
    );
  }
  function send(d, h, id, values, actor, stamp, requestId, location = {}) {
    const { child, m, g, ready, stamp: current } = route(d, h, id);
    A.requireValue(ready && stamp === current, "待核实，未向设备下发");
    A.requireValue(allowed(h, id, actor, Object.keys(values), location), "当前账号无权下发");
    if (requestId && child.requests?.includes(requestId)) return;
    Object.assign(child.values, values);
    child.executions = (child.executions || 0) + 1;
    if (requestId) (child.requests ||= []).push(requestId);
    record(h, m, child, g, "设备回报");
  }
  function candidates(h, c) {
    const templates = plan(h).templates || [];
    return ledger(h).filter(
      (i) =>
        (i.type === c.type ||
          templates.find((t) => t.id === i.type)?.base === c.type) &&
        !h.maps?.some((m) => m.binding === h.binding && m.device === i.id),
    );
  }
  function templates(h, c) {
    return [
      { id: c.type, name: c.name },
      ...plan(h).templates.filter((t) => t.base === c.type),
    ];
  }
  function map(h, c, id, type = c.type) {
    if (!id) {
      id = crypto.randomUUID();
      (h.items ||= []).push({
        id,
        type,
        name: c.name,
        x: 0,
        y: 0,
        angle: 0,
        placed: false,
      });
    }
    (h.maps ||= []).push({
      device: id,
      child: c.id,
      binding: h.binding,
      version: crypto.randomUUID(),
    });
  }
  function sync(d, h) {
    const g = d.gateways.find((x) => x.id === h.gateway);
    A.requireValue(g?.online, "网关离线，待同步");
    const children = g.children.filter((child) => child.online);
    h.inventory = children.map((child) => child.id);
    for (const child of children) {
      if (h.deleted?.includes(g.id + "/" + child.id) ||
          h.maps?.some((entry) => entry.binding === h.binding && entry.child === child.id)) continue;
      const compatible = templates(h, child);
      if (compatible.length === 1 && candidates(h, child).length === 0) {
        map(h, child, null, compatible[0].id);
      }
    }
  }
  function detach(d, h) {
    const old = d.gateways.find((g) => g.id === h.gateway);
    if (old) old.house = null;
    h.gateway = null;
    h.binding = null;
    h.inventory = [];
  }
  return {
    ledger,
    route,
    record,
    allowed,
    send,
    candidates,
    templates,
    map,
    sync,
    detach,
  };
})();
