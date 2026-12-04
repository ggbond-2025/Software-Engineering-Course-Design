const A = GatewayAccess,
  root = document.getElementById("content"),
  site = location.search === "?site";
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const btn = (action, label, id = "", target = "") =>
  '<button data-action="' +
  action +
  '" data-id="' +
  esc(id) +
  '" data-target="' +
  esc(target) +
  '">' +
  label +
  "</button>";
const field = (name, label, type = "text") =>
  '<input name="' +
  name +
  '" aria-label="' +
  label +
  '" placeholder="' +
  label +
  '" type="' +
  type +
  '" required>';
function render() {
  const d = A.read(),
    actor = A.user(),
    account = d.accounts.find((a) => a.id === actor);
  document.getElementById("title").textContent = site
    ? "网关现场面板"
    : account
      ? account.name + "的家庭账户"
      : "登录或注册";
  if (site) {
    root.innerHTML =
      btn("newGateway", "启动空网关") +
      d.gateways
        .map(
          (g, i) =>
            "<section><h2>网关 " +
            (i + 1) +
            "</h2><code>" +
            esc(g.code && g.expires > Date.now() ? g.code : "无有效配对码") +
            "</code> " +
            (g.house ? "已绑定" : btn("code", "刷新现场码", g.id)) +
            " · " +
            g.children.length +
            ' 台电器<div data-physical="' +
            esc(g.id) +
            '"></div></section>',
        )
        .join("");
  } else if (!account) {
    root.innerHTML =
      "<form><section>" +
      field("name", "账号") +
      field("password", "口令", "password") +
      btn("login", "登录") +
      btn("register", "注册") +
      "</section></form>";
  } else {
    const houses = d.houses.filter((h) => h.members[actor]);
    let html =
      btn("logout", "退出登录") +
      "<form><section><h2>接入新房屋</h2>" +
      field("houseName", "房屋名称") +
      field("code", "现场配对码") +
      btn("claim", "首绑并建屋") +
      "</section></form>";
    for (const inv of d.invites.filter(
      (i) => i.target === actor && !i.used && i.expires > Date.now(),
    )) {
      html +=
        "<section>" +
        esc(d.houses.find((h) => h.id === inv.house).name) +
        " " +
        btn("accept", "接受邀请", inv.id) +
        "</section>";
    }
    if (!houses.length) html += "<p>尚未加入房屋</p>";
    for (const h of houses) {
      const manager = h.members[actor] === "admin",
        g = d.gateways.find((g) => g.id === h.gateway);
      html +=
        '<section data-house="' +
        esc(h.id) +
        '"><h2>' +
        esc(h.name) +
        "</h2><p>" +
        (manager ? "管理员" : "普通成员") +
        " · " +
        (g ? g.children.length + " 台电器" : "已解绑") +
        '</p><a href="demo.html?house=' +
        encodeURIComponent(h.id) +
        '">进入户型</a>';
      if (manager) {
        html +=
          "<form>" +
          field("name", "受邀账号") +
          btn("invite", "发送邀请", h.id) +
          "</form>";
        for (const i of d.invites.filter(
          (i) => i.house === h.id && !i.used && i.expires > Date.now(),
        ))
          html +=
            "<div>" +
            esc(d.accounts.find((a) => a.id === i.target).name) +
            btn("cancel", "撤销邀请", i.id) +
            "</div>";
        for (const [id, r] of Object.entries(h.members)) {
          html +=
            '<div class="member">' +
            esc(d.accounts.find((a) => a.id === id).name) +
            " · " +
            (r === "admin" ? "管理员" : "普通成员") +
            btn(
              r === "admin" ? "demote" : "promote",
              r === "admin" ? "降为成员" : "升为管理员",
              h.id,
              id,
            ) +
            btn("remove", "移除成员", h.id, id) +
            "</div>";
        }
      }
      html += '<div data-equipment="' + esc(h.id) + '"></div></section>';
    }
    root.innerHTML = html;
  }
  if (typeof renderEquipment === "function") renderEquipment(d);
}
function claim(d, code, name, requestId) {
  const actor = A.user();
  A.requireValue(
    d.accounts.some((a) => a.id === actor),
    "请先登录",
  );
  const prior = d.houses.find(
    (h) => h.creator === actor && h.requestId === requestId,
  );
  if (prior) {
    A.requireValue(prior.members[actor], "已失去房屋访问权");
    return prior;
  }
  const g = A.freeGateway(d, code),
    h = {
      id: crypto.randomUUID(),
      name,
      members: { [actor]: "admin" },
      creator: actor,
      requestId,
    };
  A.bind(g, h);
  d.houses.push(h);
  GatewayDevices.sync(d, h);
  return h;
}
root.addEventListener("submit", (e) => e.preventDefault());
root.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-action]");
  if (!button) return;
  const { action, id, target } = button.dataset,
    form = button.closest("form");
  e.preventDefault();
  if (form && !form.reportValidity()) return;
  const input = form ? Object.fromEntries(new FormData(form)) : {};
  const msg = document.getElementById("msg");
  try {
    if (action === "register" || action === "login") {
      await A.login(input.name.trim(), input.password, action === "register");
      if (action === "login" && A.recent()) {
        location.href = "demo.html?house=" + A.recent().id;
        return;
      }
    } else if (action === "logout") sessionStorage.removeItem("habitat-login");
    else
      await A.edit((d) => {
        if (action === "newGateway") {
          const g = { id: crypto.randomUUID(), online: true, children: [] };
          d.gateways.push(g);
          A.issue(d, g);
        } else if (action === "code")
          A.issue(
            d,
            d.gateways.find((g) => g.id === id),
          );
        else if (action === "claim") {
          form.dataset.requestId ||= crypto.randomUUID();
          const h = claim(
            d,
            input.code,
            input.houseName.trim(),
            form.dataset.requestId,
          );
          sessionStorage.setItem("habitat-enter-after-write", h.id);
        } else if (action === "invite") A.invite(d, id, input.name.trim());
        else if (action === "cancel") {
          const i = d.invites.find((i) => i.id === id);
          A.admin(d, i.house);
          d.invites = d.invites.filter((x) => x !== i);
        } else if (action === "accept") {
          const i = d.invites.find((i) => i.id === id);
          A.requireValue(
            i?.target === A.user() && i.expires > Date.now(),
            "邀请无效",
          );
          if (!i.used) {
            const h = d.houses.find((h) => h.id === i.house);
            h.members[i.target] ||= "member";
            i.used = true;
          }
          sessionStorage.setItem("habitat-enter-after-write", i.house);
        } else if (["demote", "promote", "remove"].includes(action))
          A.member(
            d,
            id,
            target,
            { demote: "member", promote: "admin" }[action],
          );
        else if (typeof equipmentAction === "function")
          equipmentAction(d, action, id, target, input);
      });
    const entered = sessionStorage.getItem("habitat-enter-after-write");
    if (entered) {
      sessionStorage.removeItem("habitat-enter-after-write");
      if (A.role(entered))
        localStorage.setItem("habitat-recent-" + A.user(), entered);
    }
    msg.textContent = "";
    render();
  } catch (error) {
    msg.textContent = error.message;
  }
});
window.addEventListener("storage", (e) => {
  if (e.key !== A.key) return;
  const entered = new Map();
  function fieldKey(input) {
    return (
      (input.closest("[data-house]")?.dataset.house || "") + "/" + input.name
    );
  }
  for (const input of root.querySelectorAll("input"))
    entered.set(fieldKey(input), input.value);
  render();
  for (const input of root.querySelectorAll("input"))
    if (entered.has(fieldKey(input)))
      input.value = entered.get(fieldKey(input));
});
render();
