/* Demo 的账号、现场网关和成员关系独立于可交换的布局。 */
const GatewayAccess = (() => {
  const key = DemoRun.key("habitat-gateway-access-v1");
  const recentKey = (actor) => DemoRun.key("habitat-recent-" + actor);
  const user = () => sessionStorage.getItem("habitat-login");
  function recent(actor = user()) {
    const houses = read().houses.filter((h) => h.members[actor]);
    return (
      houses.find(
        (h) => h.id === localStorage.getItem(recentKey(actor)),
      ) || houses[0]
    );
  }
  function read() {
    return (
      JSON.parse(localStorage.getItem(key)) || {
        accounts: [],
        houses: [],
        gateways: [],
        invites: [],
      }
    );
  }
  function requireValue(ok, message) {
    if (!ok) throw Error(message);
  }
  function role(houseId, actor = user()) {
    return read().houses.find((h) => h.id === houseId)?.members[actor] || null;
  }
  async function edit(action) {
    const write = async () => {
      const data = read();
      const result = await action(data);
      localStorage.setItem(key, JSON.stringify(data));
      return result;
    };
    return navigator.locks ? navigator.locks.request(key, write) : write();
  }
  async function hash(password, salt) {
    const encoder = new TextEncoder();
    const bytes = await crypto.subtle.digest(
      "SHA-256",
      encoder.encode(salt + password),
    );
    return Array.from(new Uint8Array(bytes), (x) =>
      x.toString(16).padStart(2, "0"),
    ).join("");
  }
  async function login(name, password, register) {
    requireValue(name.trim() && password, "请填写账号和口令");
    const actor = await edit(async (d) => {
      let a = d.accounts.find((a) => a.name === name);
      if (register) {
        requireValue(!a, "账号已存在");
        a = {
          id: "member-" + crypto.randomUUID(),
          name,
          salt: crypto.randomUUID(),
        };
        a.digest = await hash(password, a.salt);
        d.accounts.push(a);
      } else
        requireValue(
          a && a.digest === (await hash(password, a.salt)),
          "账号或口令不正确",
        );
      return a.id;
    });
    sessionStorage.setItem("habitat-login", actor);
  }
  function admin(d, id) {
    const h = d.houses.find((h) => h.id === id);
    requireValue(h?.members[user()] === "admin", "需要本屋管理员权限");
    return h;
  }
  function issue(d, g) {
    requireValue(!g.house && g.online, "网关已绑定或离线");
    do {
      g.code = String(
        crypto.getRandomValues(new Uint32Array(1))[0] % 1000000,
      ).padStart(6, "0");
    } while (d.gateways.some((x) => x !== g && x.code === g.code));
    g.expires = Date.now() + 300000;
  }
  function freeGateway(d, code) {
    const g = d.gateways.find(
      (g) => g.code === code && g.expires > Date.now() && !g.house && g.online,
    );
    requireValue(g, "现场码无效、过期或网关已绑定");
    return g;
  }
  function bind(g, h) {
    g.connection ||= crypto.randomUUID();
    g.house = h.id;
    g.code = null;
    h.binding = crypto.randomUUID();
    h.gateway = g.id;
  }
  function invite(d, id, name) {
    const h = admin(d, id),
      target = d.accounts.find((a) => a.name === name);
    requireValue(target && !h.members[target.id], "须指定尚未入屋的已注册账号");
    d.invites = d.invites.filter(
      (i) => i.house !== id || i.target !== target.id,
    );
    d.invites.push({
      id: crypto.randomUUID(),
      house: id,
      target: target.id,
      expires: Date.now() + 86400000,
    });
  }
  function member(d, id, target, next) {
    const h = admin(d, id);
    requireValue(h.members[target], "该账号尚未入屋");
    requireValue(
      h.members[target] !== "admin" ||
        next === "admin" ||
        Object.values(h.members).filter((r) => r === "admin").length > 1,
      "至少保留一名管理员",
    );
    if (next) h.members[target] = next;
    else {
      delete h.members[target];
      delete (h.grants || {})[target];
      d.invites = d.invites.filter(
        (i) => i.house !== id || i.target !== target,
      );
    }
  }
  return {
    key,
    user,
    recent,
    recentKey,
    read,
    role,
    edit,
    login,
    admin,
    issue,
    freeGateway,
    bind,
    invite,
    member,
    requireValue,
  };
})();
