import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, copyFile, readFile, rm } from "node:fs/promises";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";
import net from "node:net";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
const root = fileURLToPath(new URL("../", import.meta.url));
const { chromium } = createRequire(
  new URL("../frontend/package.json", import.meta.url),
)("playwright-core");
const folder = await mkdtemp(path.join(tmpdir(), "gateway-acceptance-"));
const db = path.join(folder, "acceptance.sqlite3");
await copyFile(path.join(root, "docs/验收/第一轮/住宅样本.sqlite3"), db);
const env = {
  ...process.env,
  SMART_HOME_DB: db,
  SMART_HOME_GATEWAY_CONFIG: folder,
};
const processes = [];
function launch(args) {
  const proc = spawn(path.join(root, ".venv/Scripts/python.exe"), args, {
    cwd: root,
    env,
    windowsHide: true,
    stdio: ["pipe", "pipe", "inherit"],
  });
  processes.push(proc);
  return proc;
}
const service = launch(["-m", "tests.live_server", "0"]);
const base =
  "http://127.0.0.1:" + String((await once(service.stdout, "data"))[0]).trim();
async function port() {
  const s = net.createServer();
  s.listen(0, "127.0.0.1");
  await once(s, "listening");
  const n = s.address().port;
  await new Promise((done) => s.close(done));
  return n;
}
async function station(id) {
  const n = await port(),
    url = "http://127.0.0.1:" + n;
  launch([
    "-m",
    "gateway.simulator",
    "--station",
    id,
    "--port",
    String(n),
    "--backend",
    base,
  ]);
  await until(
    async () => (await (await fetch(url + "/status")).json()).connected,
  );
  return url;
}
async function until(check) {
  let last;
  for (let i = 0; i < 75; i++) {
    try {
      last = await check();
      if (last) return last;
    } catch (e) {
      last = e;
    }
    await delay(120);
  }
  throw Error("等待状态超时 " + last);
}
const browser = await chromium.launch({ channel: "chrome" }),
  errors = [];
async function page() {
  const ctx = await browser.newContext(),
    p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(6500);
  return p;
}
async function api(p, method, route, data, house) {
  const r = await p.request.fetch(base + "/api/" + route, {
    method,
    data,
    headers: house ? { "X-Current-House": house } : {},
  });
  const result = r.status() === 204 ? null : await r.json();
  assert.ok(r.ok(), route + " " + JSON.stringify(result));
  return result;
}
async function account(name, register = true, password = "验收口令") {
  const p = await page();
  await p.goto(base);
  await p.getByLabel("账号", { exact: true }).fill(name);
  await p.getByLabel("密码", { exact: true }).fill(password);
  await p
    .getByRole("button", { name: register ? "注册账号" : "登录", exact: true })
    .click();
  await until(async () => (await p.request.get(base + "/api/session")).ok());
  return p;
}
async function pairing(site) {
  const p = await page();
  await p.goto(site);
  await p.getByText("生成现场配对码").click();
  return until(async () => await p.locator("code").textContent());
}
try {
  const site = await station("first");
  const a = await account("甲"),
    b = await account("乙"),
    c = await account("丙"),
    visitor = await account("访客");
  for (const p of [a, b, c, visitor]) {
    assert.deepEqual((await api(p, "GET", "session")).houses, []);
  }
  await a.getByText("尚未加入房屋").waitFor();
  await a.getByText("退出登录").click();
  await a.getByLabel("账号", { exact: true }).fill("甲");
  await a.getByLabel("密码", { exact: true }).fill("验收口令");
  await a.getByRole("button", { name: "登录", exact: true }).click();
  await a.getByText("尚未加入房屋").waitFor();
  await a.getByLabel("房屋名称").fill("验收新屋");
  const originalCode = await pairing(site);
  await a.getByLabel("现场配对码").fill(originalCode);
  await a.getByText("首绑并建屋").click();
  await a.getByRole("button", { name: "设置中心", exact: true }).click();
  await a.getByText("0 台电器", { exact: true }).waitFor();
  const house = (await api(a, "GET", "session")).houseId;
  const unauthorizedClaim = await visitor.request.post(base + "/api/houses/claim", {
    data: { requestId: "claim-original", pairingCode: originalCode, name: "试图接入原屋" },
  });
  assert.equal(unauthorizedClaim.status(), 409);
  assert.deepEqual((await api(visitor, "GET", "session")).houses, []);
  assert.equal((await visitor.request.get(base + "/api/furniture", {
    headers: { "X-Current-House": house },
  })).status(), 403);
  const beforeRename = await api(a, "GET", "house/gateway", undefined, house);
  await a.getByRole("button", { name: "修改房屋名称" }).click();
  const rename = a.getByRole("dialog", { name: "修改房屋名称" });
  await rename.getByLabel("房屋名称").fill("F3 验收住宅");
  await rename.getByRole("button", { name: "保存名称" }).click();
  await rename.waitFor({ state: "hidden" });
  await a.getByRole("button", { name: "F3 验收住宅", exact: true }).waitFor();
  await a.reload();
  await a.getByRole("button", { name: "设置中心" }).click();
  await a.getByRole("button", { name: "F3 验收住宅", exact: true }).waitFor();
  const renamed = await api(a, "GET", "session");
  assert.equal(renamed.houseId, house);
  assert.equal(renamed.houses.find((h) => h.houseId === house).name, "F3 验收住宅");
  assert.deepEqual(await api(a, "GET", "house/gateway", undefined, house), beforeRename);
  const invalidName = await a.request.patch(base + "/api/houses/" + house, { data: { name: "  " } });
  assert.equal(invalidName.status(), 422);
  const otherHouse = await a.request.patch(base + "/api/houses/home", { data: { name: "无权改名" } });
  assert.equal(otherHouse.status(), 403);
  await a.getByRole("button", { name: "成员与权限", exact: true }).click();
  for (const [p, name] of [
    [b, "乙"],
    [c, "丙"],
    [visitor, "访客"],
  ]) {
    await a.getByLabel("受邀账号").fill(name);
    await a.getByText("发送邀请").click();
    await p.getByRole("button", { name: "接受邀请" }).click();
    await until(async () => (await api(p, "GET", "session")).role === "member");
  }
  const memberRename = await c.request.patch(base + "/api/houses/" + house, { data: { name: "无权改名" } });
  assert.equal(memberRename.status(), 403);
  console.log("F3-01 房屋改名通过：刷新保留名称与原网关绑定，空名称、跨屋和普通成员写入被拒。");
  await a
    .locator(".member")
    .filter({ hasText: "乙" })
    .getByText("升为管理员")
    .click();
  await b.locator('.side-bottom').getByText('管理员', {exact:true}).waitFor();
  await b.getByRole("button", { name: "设置中心", exact: true }).click();
  await b.getByRole("button", { name: "成员与权限", exact: true }).click();
  await b
    .locator(".member")
    .filter({ hasText: "访客" })
    .getByText("升为管理员")
    .click();
  await until(async () => (await api(visitor, "GET", "session")).role === "admin");
  await b.locator(".member").filter({ hasText: "访客" }).getByText("降为成员").click();
  await until(async () => (await api(visitor, "GET", "session")).role === "member");
  assert.equal((await visitor.request.get(base + "/api/houses/" + house + "/members")).status(), 403);
  assert.equal((await c.request.put(base + "/api/houses/" + house + "/layout", { data: {} })).status(), 403);
  console.log("A01 首绑与邀请通过：四个独立账号，三人以成员入屋，第二位管理员能升降访客，孩子不能写户型。");
  const seed = await account("admin", false, "HomeAdmin123");
  await seed.getByRole("button", { name: "我的家", exact: true }).click();
  await seed.getByRole("heading", { name: "房屋平面图" }).waitFor();
  const ledger = await api(seed, "GET", "furniture/export");
  assert.doesNotMatch(JSON.stringify(ledger), /"(?:pairingCode|codeHash|gatewayId|bindingId|mappings|invitations|token|passwordHash)"\s*:/u);
  await api(
    a,
    "PUT",
    "houses/" + house + "/layout",
    {
      rooms: Object.entries(ledger.roomRefs).map(([roomId, name]) => ({
        roomId,
        name,
      })),
    },
    house,
  );
  const types = (await api(a, "GET", "furniture-types")).items;
  for (const [id, spec] of Object.entries(ledger.typeRefs))
    if (!types.some((t) => t.typeId === id))
      await api(a, "POST", "furniture-types", spec, house);
  await api(a, "POST", "furniture/import", ledger, house);
  const target = (await api(a, "GET", "furniture/export", undefined, house))
    .items;
  assert.deepEqual(
    target.map((i) => [i.itemId, i.deviceId]),
    ledger.items.map((i) => [i.itemId, i.deviceId]),
  );
  const another = await station("second"),
    raceCode = await pairing(another);
  const claims = await Promise.all(
    [c, visitor].map((p, i) =>
      p.request.post(base + "/api/houses/claim", {
        data: { requestId: "race-" + i, pairingCode: raceCode, name: "并发屋" },
      }),
    ),
  );
  assert.deepEqual(claims.map((r) => r.status()).sort(), [200, 409]);
  const winner = claims.findIndex((r) => r.ok()),
    race = await claims[winner].json(),
    w = [c, visitor][winner];
  const replay = await api(w, "POST", "houses/claim", {
    requestId: "race-" + winner,
    name: "并发屋",
    pairingCode: raceCode,
  });
  assert.equal(replay.houseId, race.houseId);
  assert.equal(
    (await api(w, "GET", "houses/" + race.houseId + "/members")).members.length,
    1,
  );
  const binding = await api(w, "GET", "house/gateway", undefined, race.houseId);
  assert.ok(binding.binding);
  assert.equal((await a.request.post(base + "/api/houses/claim", {
    data: { requestId: "used-code", pairingCode: raceCode, name: "重复建屋" },
  })).status(), 409);
  assert.equal((await api(a, "GET", "session")).houses.length, 1);
  console.log("A01 并发首绑通过：原屋普通成员与访客争用同码，200/409，原请求重放沿用房屋，已用码不能新建。");

  await api(c, "PUT", "session/house", { houseId: house });
  assert.equal((await api(c, "GET", "session")).role, "member");
  const originalLayout = await api(a, "GET", "houses/" + house + "/layout", undefined, house);
  const childStation = await station("child-home");
  const childHome = await api(c, "POST", "houses/claim", {
    requestId: "child-home", pairingCode: await pairing(childStation), name: "孩子的独立屋",
  });
  assert.equal(childHome.role, "admin");
  const self = base + "/api/houses/" + childHome.houseId + "/members/" + encodeURIComponent("丙");
  assert.equal((await c.request.patch(self, { data: { role: "member" } })).status(), 409);
  assert.equal((await c.request.delete(self)).status(), 409);
  assert.equal((await api(c, "GET", "session")).role, "admin");
  await api(c, "PUT", "session/house", { houseId: house });
  assert.deepEqual(await api(c, "GET", "houses/" + house + "/layout", undefined, house), originalLayout);
  const removed = await c.context().newPage();
  await removed.goto(base);
  await removed.getByRole("button", { name: "我的家", exact: true }).click();
  await removed.getByRole("heading", { name: "房屋平面图" }).waitFor();
  await a.locator(".member").filter({ hasText: "丙" }).getByText("移除成员").click();
  await removed.getByRole("heading", { name: "家庭账户", exact: true }).waitFor();
  assert.equal((await c.request.get(base + "/api/furniture", {
    headers: { "X-Current-House": house },
  })).status(), 403);
  await api(c, "POST", "logout");
  const relogin = await api(c, "POST", "login", { username: "丙", password: "验收口令" });
  assert.notEqual(relogin.houseId, house);
  assert.equal(relogin.role, "admin");
  assert(relogin.houses.some((entry) => entry.houseId === childHome.houseId));
  const freshInvite = await api(a, "POST", "houses/" + house + "/invitations", { username: "丙" }, house);
  assert.equal((await api(c, "POST", "invitations/" + freshInvite.id + "/accept")).role, "member");
  assert.equal((await api(c, "POST", "invitations/" + freshInvite.id + "/accept")).role, "member");
  assert.equal((await api(a, "GET", "houses/" + house + "/members", undefined, house))
    .members.filter((entry) => entry.username === "丙").length, 1);
  console.log("A01 多屋、管理员保护与重复邀请通过：原屋成员和新屋管理员角色独立，移除旧屋后重登有权屋，复邀仍只一条成员关系。");
  if (process.env.GATEWAY_F4 !== "0") {
    for (const name of ["丙", "访客"]) {
      await api(a, "DELETE", "houses/" + house + "/members/" + encodeURIComponent(name), undefined, house);
    }
  }
  const demotions = await Promise.all(
    [
      [a, "乙"],
      [b, "甲"],
    ].map(([p, n]) =>
      p.request.patch(
        base + "/api/houses/" + house + "/members/" + encodeURIComponent(n),
        { data: { role: "member" }, headers: { "X-Current-House": house } },
      ),
    ),
  );
  assert.equal(demotions.filter((r) => r.ok()).length, 1);
  const manager = (await api(a, "GET", "session")).role === "admin" ? a : b;
  console.log(
    "F3 正式应用通过：四个独立 Cookie、空屋重登、现场首绑、两级升任、旧页自动退出、并发首绑及重试、并发降级。首轮台账保留 " +
      target.length +
      " 条原编号。",
  );
  if (process.env.GATEWAY_F4 !== "0")
    await verifyF4({
      a: manager,
      b: manager === a ? b : a,
      c,
      house,
      site,
      station,
      pairing,
      api,
      until,
      base,
      page,
    });
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
  for (const proc of processes.reverse()) {
    if (proc.exitCode === null && proc.signalCode === null) {
      const finished = once(proc, "exit");
      if (proc === service) proc.stdin.end();
      else proc.kill();
      await finished;
    }
  }
  await rm(folder, { recursive: true, force: true, maxRetries: 8, retryDelay: 150 });
}

async function verifyF4({
  a,
  b,
  c,
  house,
  site,
  station,
  pairing,
  api,
  until,
  base,
  page,
}) {
  const list = () => api(a, "GET", "devices", undefined, house);
  const state = async (site) => await (await fetch(site + "/status")).json();
  async function physical(site, action, extra = {}) {
    const r = await fetch(site + "/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, ...extra }),
    });
    assert.ok(r.ok, action + " " + (await r.text()));
  }
  const link = async (site, childId) => physical(site, "snapshot", { childId });
  const send = (id, requestId, values) =>
    api(a, "POST", "devices/" + id + "/commands", { requestId, values }, house);
  const manual = await api(a, "POST", "furniture", {
    typeId: "lamp", name: "首次指认验收灯", x: 0, y: 0,
  }, house);
  await physical(site, "add", { type: "lamp" });
  const firstChild = (await state(site)).children[0];
  const identifyPage = await a.context().newPage();
  await identifyPage.goto(base);
  await identifyPage.getByRole("button", { name: "我的家", exact: true }).click();
  await identifyPage.getByRole("button", { name: "物品台账", exact: true }).click();
  const manualRow = identifyPage.getByRole("row").filter({ hasText: manual.name });
  await manualRow.getByText("未接入", { exact: true }).waitFor();
  await identifyPage.getByRole("button", { name: /编辑台账/ }).click();
  await identifyPage.getByRole("dialog", { name: "物品台账", exact: true })
    .getByRole("button", { name: "关闭", exact: true }).click();
  const inspector = identifyPage.getByRole("complementary", { name: "选中项" });
  await inspector.getByLabel("台账物品").selectOption(manual.itemId);
  await inspector.getByLabel("选择现场设备").selectOption(firstChild.childId);
  assert.equal(await inspector.getByRole("button", { name: "确认指认" }).isEnabled(), true);
  await identifyPage.getByRole("button", { name: "物品台账", exact: true }).click();
  const pendingRow = identifyPage.locator(".identification-list form").filter({ hasText: firstChild.childId.slice(-6) });
  await pendingRow.getByText(/未指认/).waitFor();
  await pendingRow.getByRole("combobox").selectOption(JSON.stringify(["deviceId", manual.deviceId]));
  await pendingRow.getByRole("button", { name: "确认指认", exact: true }).click();
  await manualRow.getByText("已启用", { exact: true }).waitFor();
  assert.equal((await list()).find((device) => device.childId === firstChild.childId).itemId, manual.itemId);
  await identifyPage.close();
  console.log("台账指认通过：识别未接入物品，选择待指认电器，原物品编号保留并显示已启用。");
  await physical(site, "add", { type: "lamp" });
  const children = (await state(site)).children;
  const pending = await api(a, "POST", "house/gateway/sync", {}, house);
  let remaining = pending.pending;
  while (remaining.length) {
    const child = remaining[0];
    const body = { childId: child.childId };
    if (child.candidates.length) body.deviceId = child.candidates[0].deviceId;
    else body.typeId = "lamp";
    await api(a, "POST", "house/gateway/map", body, house);
    remaining = (await api(a, "POST", "house/gateway/sync", {}, house)).pending;
  }
  const discovered = (await list()).filter((r) => r.mapping);
  assert.equal(discovered.length, 2);
  await api(a, "POST", "house/gateway/sync", {}, house);
  assert.equal((await list()).filter((r) => r.mapping).length, 2);
  const [one, two] = children.map((c) =>
    discovered.find((i) => i.childId === c.childId),
  );
  await link(site, one.childId);
  await link(site, two.childId);
  await send(one.deviceId, "one-on", { power: true });
  await until(
    async () =>
      (await list()).find((d) => d.deviceId === one.deviceId).values?.power ===
      true,
  );
  await send(one.deviceId, "one-on", { power: true });
  assert.deepEqual(
    (await state(site)).children.map((c) => c.executions),
    [1, 0],
  );
  await physical(site, "press", { childId: two.childId });
  await until(
    async () =>
      (await list()).find((d) => d.deviceId === two.deviceId).values?.power ===
      true,
  );
  const existingLayout = await api(
    a,
    "GET",
    "houses/" + house + "/layout",
    undefined,
    house,
  );
  existingLayout.placements = [
    { itemId: one.itemId, x: 4, y: 4, angle: 45, roomId: null },
    { itemId: two.itemId, x: 12, y: 4, angle: 0, roomId: existingLayout.rooms[0].roomId },
  ];
  await api(a, "PUT", "houses/" + house + "/layout", existingLayout, house);
  const devicePage = await a.context().newPage(),
    mapPage = await a.context().newPage();
  const pushed = [];
  mapPage.on("websocket", (socket) =>
    socket.on("framereceived", (frame) =>
      pushed.push(JSON.parse(frame.payload)),
    ),
  );
  await devicePage.goto(base);
  await mapPage.goto(base);
  await devicePage.getByRole("button", { name: "我的家", exact: true }).click();
  await devicePage.getByRole("button", { name: "设备接入", exact: true }).click();
  await devicePage
    .getByRole("button", { name: new RegExp(one.name + ".*已核实.*最后确认开") })
    .click();
  await mapPage.getByRole("button", { name: "我的家", exact: true }).click();
  await mapPage.getByText(/每格 0.20 米/).waitFor();
  await mapPage
    .locator("svg.plan-map text")
    .filter({ hasText: one.name })
    .first()
    .click();
  await mapPage.getByRole("button", { name: "关闭开关" }).waitFor();
  await devicePage.getByRole("button", { name: "关闭开关" }).click();
  await devicePage.getByText("设备已确认", { exact: true }).waitFor();
  await mapPage.getByRole("button", { name: "开启开关" }).waitFor();
  assert.deepEqual(
    (await state(site)).children.map((c) => c.values.power),
    [false, true],
  );
  await mapPage.getByRole("button", { name: "开启开关" }).click();
  await devicePage.getByRole("button", { name: "关闭开关" }).waitFor();
  const mapControl = mapPage.getByRole("complementary", { name: "选中项" }).locator(".control");
  await mapControl.getByRole("button", { name: "查看状态历史" }).click();
  const receipt = mapControl.getByRole("listitem").filter({ hasText: "命令回报 · 开关 开启" }).first();
  await receipt.waitFor();
  assert.doesNotMatch(await receipt.innerText(), /\b(?:receipt|power|true)\b/);
  await mapControl.getByRole("button", { name: "收起历史" }).click();
  // A previous ON receipt is already in history. Wait for the map command itself.
  await until(async () => (await state(site)).children[0].executions === 3);
  const delivered = (await state(site)).children[0].executions;
  assert.ok(
    pushed.some((rows) =>
      rows.some(
        (d) => d.deviceId === one.deviceId && d.values?.power === false,
      ),
    ),
  );
  await devicePage.close();
  await mapPage.close();
  await physical(site, "disconnect");
  await physical(site, "reconnect");
  const blocked = await a.request.post(
    base + "/api/devices/" + one.deviceId + "/commands",
    { data: { requestId: "before-snapshot", values: { power: false } } },
  );
  assert.equal(blocked.status(), 409);
  assert.equal((await state(site)).children[0].executions, delivered);
  await link(site, one.childId);
  await link(site, two.childId);
  const scene = await api(
    a,
    "POST",
    "scenes",
    {
      name: "两灯延时",
      actions: [
        { deviceId: one.deviceId, values: { power: false }, delay: 0 },
        { deviceId: two.deviceId, values: { power: false }, delay: 5 },
      ],
    },
    house,
  );
  const run = await api(a, "POST", "scenes/" + scene.id + "/runs", {}, house);
  await until(
    async () => (await state(site)).children[0].executions === delivered + 1,
  );
  await physical(site, "hold-sample", { childId: two.childId });
  await physical(site, "hold-report", { childId: two.childId });
  const next = await station("replacement");
  await physical(next, "add", { type: "lamp" });
  await api(
    a,
    "POST",
    "house/gateway/replace",
    { pairingCode: await pairing(next) },
    house,
  );
  const newChild = (await state(next)).children[0];
  await api(
    a,
    "POST",
    "house/gateway/map",
    { childId: newChild.childId, deviceId: two.deviceId },
    house,
  );
  await link(next, newChild.childId);
  const completed = await until(async () => {
    const r = await api(a, "GET", "scene-runs/" + run.id, undefined, house);
    return (
      r.actions.every((a) => ["ok", "denied", "skipped"].includes(a.status)) &&
      r
    );
  });
  assert.deepEqual(
    completed.actions.map((a) => a.status),
    ["ok", "denied"],
  );
  assert.equal((await state(next)).children[0].executions, 0);
  await api(
    a,
    "POST",
    "scenes",
    {
      name: "温度采样联动",
      trigger: { deviceId: two.deviceId, metric: "temperature", above: 24 },
      actions: [{ deviceId: two.deviceId, values: { power: true } }],
    },
    house,
  );
  const beforeLogs = await api(
    a,
    "GET",
    "devices/" + two.deviceId + "/state-logs",
    undefined,
    house,
  );
  for (const action of ["release-sample", "release-report"]) {
    const stale = await fetch(site + "/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
    assert.equal(stale.status, 409);
  }
  assert.deepEqual(
    await api(
      a,
      "GET",
      "devices/" + two.deviceId + "/state-logs",
      undefined,
      house,
    ),
    beforeLogs,
  );
  assert.equal((await state(next)).children[0].executions, 0);
  await physical(next, "sample", { childId: newChild.childId });
  await until(async () => (await state(next)).children[0].executions === 1);

  assert.equal(
    (await api(a, "GET", "houses/" + house + "/members")).members.length,
    2,
  );
  await physical(next, "add", { type: "lamp" });
  const spare = (await state(next)).children[1];
  if (!(await list()).some((device) => device.childId === spare.childId)) {
    await api(a, "POST", "house/gateway/map", { deviceId: one.deviceId, childId: spare.childId }, house);
  }
  const remapPage = await a.context().newPage();
  await remapPage.goto(base);
  await remapPage.getByRole("button", { name: "我的家", exact: true }).click();
  await remapPage.getByRole("button", { name: "编辑户型", exact: true }).click();
  await remapPage.getByRole("button", { name: "物品台账", exact: true }).click();
  const originalLedgerRow = remapPage.getByRole("row").filter({ hasText: "设备尾号 " + two.deviceId.slice(-6) });
  assert.equal(await originalLedgerRow.locator(".ledger-id").getAttribute("title"), two.deviceId);
  await originalLedgerRow.getByRole("button", { name: "编辑", exact: true }).click();
  const editor = remapPage.getByRole("dialog", { name: "编辑物品", exact: true });
  await editor.getByLabel("改指现场电器").selectOption(spare.childId);
  await editor.getByRole("button", { name: "改指设备", exact: true }).click();
  await editor.getByText(/将失去当前接入关系/).waitFor();
  const remapScene = await api(
    a,
    "POST",
    "scenes",
    {
      name: "同网关改指",
      actions: [
        { deviceId: two.deviceId, values: { power: false } },
        { deviceId: two.deviceId, values: { power: true }, delay: 4 },
      ],
    },
    house,
  );
  const remapRun = await api(
    a,
    "POST",
    "scenes/" + remapScene.id + "/runs",
    {},
    house,
  );
  await until(async () => (await state(next)).children[0].executions === 2);
  const remapped = remapPage.waitForResponse((response) => response.url().endsWith("/house/gateway/remap")
    && response.request().method() === "POST");
  await editor.getByRole("button", { name: "确认改指并释放原关联", exact: true }).click();
  assert.equal((await remapped).status(), 200);
  assert.equal((await list()).find((device) => device.deviceId === two.deviceId).childId, spare.childId);
  await remapPage.close();
  await link(next, spare.childId);
  await until(
    async () =>
      (await api(a, "GET", "scene-runs/" + remapRun.id, undefined, house))
        .actions[1].status === "denied",
  );
  assert.equal((await state(next)).children[1].executions, 0);
  const username = (await api(b, "GET", "session")).username;
  await api(
    a,
    "POST",
    "grants",
    { username, kind: "device", target: two.deviceId },
    house,
  );
  assert.ok(
    (await api(b, "GET", "devices", undefined, house)).some(
      (d) => d.deviceId === two.deviceId,
    ),
  );
  const assistant = await b.context().newPage();
  await assistant.goto(base);
  await assistant.getByRole("button", { name: "问管家", exact: true }).click();
  await assistant.getByLabel("管家目标").selectOption(two.deviceId);
  await assistant.getByLabel("管家指令").fill("关闭");
  await assistant.getByRole("button", { name: "执行指令" }).click();
  await until(async () => (await state(next)).children[1].executions === 1);
  await assistant.close();
  const ordinary = await api(
    a,
    "POST",
    "furniture",
    { typeId: "desk", name: "备份书桌", x: 1, y: 1 },
    house,
  );
  // A member who owns another house retains their current role in both houses.
  const initialLayout = await api(
    a,
    "GET",
    "houses/" + house + "/layout",
    undefined,
    house,
  );
  const assignRoom = async (roomId) => {
    const data = structuredClone(initialLayout);
    if (!data.rooms.some((r) => r.roomId === "living"))
      data.rooms.push({ roomId: "living", name: "客厅" });
    data.placements = data.placements.filter((p) => p.itemId !== two.itemId);
    data.placements.push({ itemId: two.itemId, x: 12, y: 4, angle: 0, roomId });
    await api(a, "PUT", "houses/" + house + "/layout", data, house);
  };
  await assignRoom("living");
  const access = (await api(a, "GET", "house/grants", undefined, house)).find(
    (g) => g.username === username,
  );
  const roomGrant = await api(
    a,
    "POST",
    "grants",
    { username, kind: "room", target: "living" },
    house,
  );
  await api(a, "DELETE", "grants/" + access.id, undefined, house);
  assert.ok(
    (await api(b, "GET", "devices", undefined, house)).find(
      (d) => d.deviceId === two.deviceId,
    ).capabilities.kelvin,
  );
  await api(a, "DELETE", "grants/" + roomGrant.id, undefined, house);
  assert.deepEqual(
    Object.keys(
      (await api(b, "GET", "devices", undefined, house)).find(
        (d) => d.deviceId === two.deviceId,
      ).capabilities,
    ).sort(),
    ["brightness", "power"],
  );
  assert.ok(
    (
      await api(
        b,
        "GET",
        "devices/" + two.deviceId + "/state-logs",
        undefined,
        house,
      )
    ).every((r) => !("kelvin" in r.values)),
  );
  await assignRoom(null);
  await api(
    a,
    "POST",
    "grants",
    { username, kind: "device", target: two.deviceId },
    house,
  );
  const independent = await station("independent");
  const memberHome = await api(b, "POST", "houses/claim", {
    requestId: "member-house",
    pairingCode: await pairing(independent),
    name: "成员的独立屋",
  });
  assert.equal(memberHome.role, "admin");
  const lockA = await api(
    a,
    "POST",
    "furniture",
    { typeId: "smartLock", name: "前门锁", x: 1, y: 1 },
    house,
  );
  const lockB = await api(
    a,
    "POST",
    "furniture",
    { typeId: "smartLock", name: "后门锁", x: 2, y: 2 },
    house,
  );
  const sourceLayout = await api(
    a,
    "GET",
    "houses/" + house + "/layout",
    undefined,
    house,
  );
  sourceLayout.walls = [
    { id: "wall-a", x1: 0, y1: 0, x2: 30, y2: 0 },
    { id: "wall-b", x1: 30, y1: 0, x2: 30, y2: 20 },
    { id: "wall-c", x1: 30, y1: 20, x2: 0, y2: 20 },
    { id: "wall-d", x1: 0, y1: 20, x2: 0, y2: 0 },
  ];
  sourceLayout.roomOutlines = [{
    roomId: sourceLayout.rooms[0].roomId, wallIds: sourceLayout.walls.map((wall) => wall.id),
  }];
  sourceLayout.openings = [lockA, lockB].map((lock, i) => ({
    id: "door-" + i,
    wallId: "wall-a",
    type: "door",
    offset: 0.25 + i * 0.5,
    lockItemId: lock.itemId,
  }));
  await api(a, "PUT", "houses/" + house + "/layout", sourceLayout, house);
  const exchange = await api(
    a,
    "GET",
    "houses/" + house + "/layout/export",
    undefined,
    house,
  );
  const defaults = (
    await api(b, "GET", "furniture-types", undefined, memberHome.houseId)
  ).items;
  for (const [type, spec] of Object.entries(exchange.ledger.typeRefs)) {
    if (!defaults.some((d) => d.typeId === type))
      await api(b, "POST", "furniture-types", spec, memberHome.houseId);
  }
  const copyPath = "houses/" + memberHome.houseId + "/layout";
  const exportPage = await a.context().newPage();
  await exportPage.goto(base);
  await exportPage.getByRole("button", { name: "我的家", exact: true }).click();
  await exportPage.getByRole("button", { name: "编辑户型", exact: true }).click();
  const gotFile = exportPage.waitForEvent("download");
  await exportPage.getByRole("button", { name: "导出完整布局" }).click();
  const layoutFile = await (await gotFile).path();
  assert.deepEqual(JSON.parse(await readFile(layoutFile, "utf8")), exchange);
  assert.equal(exchange.ledger.coordinateSystem, "top-left-grid");
  assert.doesNotMatch(JSON.stringify(exchange), /"(?:pairingCode|codeHash|gatewayId|bindingId|mappings|invitations|token|passwordHash)"\s*:/u);
  const emptyLayout = await api(b, "GET", copyPath, undefined, memberHome.houseId);
  const drawnWall = { id: "existing-wall", x1: 0, y1: 0, x2: 5, y2: 0 };
  await api(b, "PUT", copyPath, { ...emptyLayout, walls: [drawnWall] }, memberHome.houseId);
  const occupied = await b.request.post(base + "/api/" + copyPath + "/import", {
    data: exchange, headers: { "X-Current-House": memberHome.houseId },
  });
  assert.equal(occupied.status(), 409);
  assert.deepEqual((await api(b, "GET", copyPath, undefined, memberHome.houseId)).walls, [drawnWall]);
  await api(b, "PUT", copyPath, emptyLayout, memberHome.houseId);
  const invalid = structuredClone(exchange);
  invalid.layout.openings[1].lockItemId = "missing-lock";
  const bad = await b.request.post(base + "/api/" + copyPath + "/import", {
    data: invalid,
    headers: { "X-Current-House": memberHome.houseId },
  });
  assert.equal(bad.status(), 422);
  assert.equal(
    (await api(b, "GET", "furniture", undefined, memberHome.houseId)).items
      .length,
    0,
  );
  await b.goto(base);
  await b.getByRole("button", { name: "我的家", exact: true }).click();
  await b.getByRole("button", { name: "编辑户型", exact: true }).click();
  const submitted = b.waitForResponse((response) =>
    response.url() === base + "/api/" + copyPath + "/import" && response.request().method() === "POST"
  );
  await b.getByLabel("导入完整布局").setInputFiles({
    name: "住宅布局.json", mimeType: "application/json", buffer: await readFile(layoutFile),
  });
  assert.equal((await submitted).status(), 200);
  await exportPage.close();
  const imported = await api(b, "GET", copyPath, undefined, memberHome.houseId);
  assert.deepEqual(imported.rooms, exchange.layout.rooms);
  assert.deepEqual(imported.walls, exchange.layout.walls);
  assert.deepEqual(imported.openings, exchange.layout.openings);
  assert.deepEqual(imported.roomOutlines, exchange.layout.roomOutlines);
  assert.deepEqual(imported.placements, exchange.layout.placements);
  assert.ok(
    (await api(b, "GET", "devices", undefined, memberHome.houseId)).every(
      (d) => !d.mapping && !d.ready && !d.confirmedAt,
    ),
  );
  for (const lock of [lockA, lockB]) {
    await physical(independent, "add", { type: "smartLock" });
    const child = (await state(independent)).children.at(-1);
    await api(b, "POST", "house/gateway/map", { childId: child.childId, deviceId: lock.deviceId }, memberHome.houseId);
    await link(independent, child.childId);
  }
  await b.reload();
  await b.getByRole("button", { name: "我的家", exact: true }).click();
  const canvas = b.locator("svg.plan-map");
  for (const [index, lock] of [lockA, lockB].entries()) {
    const point = await canvas.evaluate((el, x) => {
      const target = new DOMPoint(x, 0).matrixTransform(el.getScreenCTM());
      return { x: target.x, y: target.y };
    }, imported.openings[index].offset * 30);
    await b.mouse.click(point.x, point.y);
    const door = b.getByRole("complementary", { name: "选中项" }).locator(".control");
    await door.getByRole("heading", { name: lock.name, exact: true }).waitFor();
    assert.equal(await b.getByLabel("户型中的物品").inputValue(), lock.itemId);
    await door.getByRole("button", { name: "开启门已上锁", exact: true }).click();
    await until(async () => (await state(independent)).children[index].values.locked);
    assert.equal((await state(independent)).children[1 - index].values.locked, false);
    await door.getByRole("button", { name: "关闭门已上锁", exact: true }).click();
    await until(async () => !(await state(independent)).children[index].values.locked);
  }
  assert.deepEqual((await state(independent)).children.map((d) => d.executions), [2, 2]);
  console.log("A01/A02 两门两锁通过：布局导入新屋，分别指认、发送快照、点门查看原编号，逐把上锁和解锁。");

  assert.equal(
    (await api(b, "PUT", "session/house", { houseId: house })).role,
    "member",
  );
  await physical(next, "add", { type: "tv" });
  const television = (await state(next)).children.find((c) => c.type === "tv");
  let tv = (await list()).find((d) => d.childId === television.childId);
  assert.ok(tv);
  await link(next, television.childId);
  await api(a, "POST", "house/gateway/sync", {}, house);
  assert.equal(
    (await list()).filter((d) => d.childId === television.childId).length,
    1,
  );
  await physical(next, "child-online", { childId: television.childId });
  assert.equal(
    (await list()).find((d) => d.deviceId === tv.deviceId).online,
    false,
  );
  assert.equal(
    (await list()).find((d) => d.deviceId === two.deviceId).ready,
    true,
  );
  await physical(next, "child-online", { childId: television.childId });
  assert.equal(
    (await list()).find((d) => d.deviceId === tv.deviceId).ready,
    false,
  );
  await link(next, television.childId);
  await api(a, "PUT", "furniture/" + tv.itemId, {
    name: tv.name, roomId: null, x: 6, y: 5, angle: 0, enabled: true, placed: true,
  }, house);
  const tvPanel = await a.context().newPage();
  const tvFloor = await a.context().newPage();
  await Promise.all([tvPanel.goto(base), tvFloor.goto(base)]);
  await tvPanel.getByRole("button", { name: "我的家", exact: true }).click();
  await tvPanel.getByRole("button", { name: "设备接入", exact: true }).click();
  await tvFloor.getByRole("button", { name: "我的家", exact: true }).click();
  const tvEquipmentRow = tvPanel.getByRole("group", { name: "选择设备" }).getByRole("button")
    .filter({ has: tvPanel.getByText(tv.name, { exact: true }) });
  await tvEquipmentRow.click();
  await tvFloor.getByLabel("户型中的物品").selectOption(tv.itemId);
  const tvControl = tvPanel.locator(".control");
  const floorControl = tvFloor.getByRole("complementary", { name: "选中项" }).locator(".control");
  await physical(next, "reject-next", { childId: television.childId });
  await tvControl.getByRole("button", { name: "开启开关", exact: true }).click();
  await tvControl.getByText("执行失败", { exact: true }).waitFor();
  await tvControl.getByText("设备拒绝命令", { exact: true }).waitFor();
  assert.equal(
    (await state(next)).children.find((c) => c.childId === television.childId)
      .executions,
    0,
  );
  await tvControl.getByRole("button", { name: "重试原请求", exact: true }).click();
  await tvControl.getByText("设备已确认", { exact: true }).waitFor();
  await tvControl.getByRole("button", { name: "关闭开关", exact: true }).waitFor();
  const deliveredBeforeTimeout = (await state(next)).children.find((c) => c.childId === television.childId).deliveries;
  await physical(next, "silent-next", { childId: television.childId });
  await tvControl.getByRole("button", { name: "关闭开关", exact: true }).click();
  await Promise.all([
    tvControl.getByText(/^(处理中|已下发，等待回报)$/).waitFor(),
    tvEquipmentRow.getByText("处理中", { exact: true }).waitFor(),
    floorControl.getByText("处理中", { exact: true }).waitFor(),
  ]);
  await tvControl.getByText("超时，结果未确认", { exact: true }).waitFor({ timeout: 12000 });
  await tvEquipmentRow.getByText("处理中", { exact: true }).waitFor({ state: "hidden" });
  await floorControl.getByText("处理中", { exact: true }).waitFor({ state: "hidden" });
  const afterTimeout = (await state(next)).children.find((c) => c.childId === television.childId);
  assert.equal(afterTimeout.deliveries - deliveredBeforeTimeout, 1);
  assert.equal(afterTimeout.executions, 1);
  assert.equal(
    (await list()).find((d) => d.deviceId === tv.deviceId).values.power,
    true,
  );
  await Promise.all([tvPanel.close(), tvFloor.close()]);
  console.log("A02 直控异常通过：设备拒绝有原因，三处同步等待，超时只下发 1 次并保留上次确认状态。");
  await api(a, "DELETE", "furniture/" + tv.itemId, undefined, house);
  let inventory = await api(a, "POST", "house/gateway/sync", {}, house);
  assert.equal(
    inventory.pending.find((p) => p.childId === television.childId).removed,
    true,
  );
  const revived = await api(
    a,
    "POST",
    "house/gateway/map",
    { childId: television.childId, typeId: "tv", rejoin: true },
    house,
  );
  assert.notEqual(revived.deviceId, tv.deviceId);
  assert.ok(
    (
      await api(
        a,
        "GET",
        "devices/" + tv.deviceId + "/state-logs",
        undefined,
        house,
      )
    ).length,
  );

  await link(next, television.childId);
  const restoredTv = (await list()).find((device) => device.deviceId === revived.deviceId);
  await api(a, "PUT", "furniture/" + restoredTv.itemId, {
    name: restoredTv.name, roomId: null, x: 6, y: 5, angle: 0, enabled: true, placed: true,
  }, house);
  const guarded = await api(
    a,
    "POST",
    "scenes",
    {
      name: "到期重查授权",
      actions: [
        { deviceId: two.deviceId, values: { power: true } },
        { deviceId: revived.deviceId, values: { power: false }, delay: 3 },
      ],
    },
    house,
  );
  const sceneGrant = await api(
    a,
    "POST",
    "grants",
    { username, kind: "scene", target: guarded.id },
    house,
  );
  const before = (await state(next)).children.map((c) => c.executions);
  const rejected = await b.request.post(
    base + "/api/scenes/" + guarded.id + "/runs",
  );
  assert.equal(rejected.status(), 403);
  assert.deepEqual(
    (await state(next)).children.map((c) => c.executions),
    before,
  );
  const tvGrant = await api(
    a,
    "POST",
    "grants",
    { username, kind: "device", target: revived.deviceId },
    house,
  );
  const began = await api(
    b,
    "POST",
    "scenes/" + guarded.id + "/runs",
    {},
    house,
  );
  await until(
    async () => (await state(next)).children[1].executions === before[1] + 1,
  );
  await api(a, "DELETE", "grants/" + tvGrant.id, undefined, house);
  await until(
    async () =>
      (await api(a, "GET", "scene-runs/" + began.id, undefined, house))
        .actions[1].status === "denied",
  );
  assert.equal((await state(next)).children[2].executions, before[2]);
  await api(a, "DELETE", "grants/" + sceneGrant.id, undefined, house);
  const liveBackup = await api(a, "POST", "house/backups", {}, house);
  await api(
    a,
    "POST",
    "house/backups/" + liveBackup.id + "/restore",
    {},
    house,
  );
  assert.ok(!(await list()).find((d) => d.deviceId === two.deviceId).ready);
  await until(async () => {
    try {
      await link(next, spare.childId);
      return true;
    } catch {
      return false;
    }
  });
  assert.ok((await list()).find((d) => d.deviceId === two.deviceId).ready);
  const reading = (
    await api(a, "GET", "furniture", undefined, house)
  ).items.find((i) => i.name === "测试设备甲");
  const original = {
    itemId: reading.itemId,
    x: 19,
    y: 12,
    angle: 45,
    roomId: "kids",
  };
  const withReading = await api(
    a,
    "GET",
    "houses/" + house + "/layout",
    undefined,
    house,
  );
  withReading.placements = withReading.placements
    .filter((p) => p.itemId !== reading.itemId)
    .concat(original);
  await api(a, "PUT", "houses/" + house + "/layout", withReading, house);
  await physical(next, "add", { type: "readingLamp" });
  const readingChild = (await state(next)).children.find(
    (c) => c.type === "readingLamp",
  );
  await api(
    a,
    "POST",
    "house/gateway/map",
    { childId: readingChild.childId, deviceId: reading.deviceId },
    house,
  );
  await link(next, readingChild.childId);
  const positions = (
    await api(a, "GET", "houses/" + house + "/layout", undefined, house)
  ).placements;
  assert.deepEqual(
    positions.find((p) => p.itemId === reading.itemId),
    original,
  );
  assert.equal(
    (await list()).find((d) => d.childId === readingChild.childId).deviceId,
    reading.deviceId,
  );

  const panel = await page();
  await panel.goto(next);
  const tvRow = panel.locator(".device-row").filter({ hasText: television.childId });
  const removeTv = tvRow.getByRole("button", { name: "删除设备", exact: true });
  const confirmation = panel.getByRole("dialog", { name: "删除现场设备" });
  const confirm = confirmation.getByRole("button", { name: "确认删除" });
  await removeTv.click();
  await confirmation.getByText(television.name, { exact: false }).waitFor();
  assert.equal(await panel.evaluate(() => document.activeElement.textContent.trim()), "取消");
  await panel.keyboard.press("Escape");
  await confirmation.waitFor({ state: "hidden" });
  assert.equal(await removeTv.evaluate((button) => button === document.activeElement), true);
  assert.ok((await state(next)).children.some((child) => child.childId === television.childId));

  await panel.route("**/action", (route) => route.fulfill({
    status: 409,
    json: { detail: "测试：网关暂时无法保存" },
  }), { times: 1 });
  await removeTv.click();
  await confirm.click();
  await confirmation.getByRole("alert").getByText("测试：网关暂时无法保存").waitFor();
  assert.ok((await state(next)).children.some((child) => child.childId === television.childId));
  await confirm.click();
  await confirmation.waitFor({ state: "hidden" });
  await tvRow.waitFor({ state: "detached" });
  await panel.reload();
  await panel.locator(".device-row").filter({ hasText: spare.childId }).waitFor();
  assert.equal(await tvRow.count(), 0);
  await until(async () => (await list()).some((device) => device.deviceId === revived.deviceId && !device.online));
  assert.ok((await list()).some((device) => device.deviceId === two.deviceId && device.ready));
  const afterRemoval = (await api(a, "GET", "furniture", undefined, house)).items;
  assert.ok(afterRemoval.some((item) => item.deviceId === revived.deviceId));
  assert.ok((await api(a, "GET", "devices/" + revived.deviceId + "/state-logs", undefined, house)).length);
  await panel.close();
  console.log("网关删除通过：自定义确认、键盘取消、失败重试、刷新持久化，保留原台账和历史。");

  const ci = await api(
    a,
    "POST",
    "houses/" + house + "/invitations",
    { username: "丙" },
    house,
  );
  await api(c, "POST", "invitations/" + ci.id + "/accept");
  await api(
    a,
    "PATCH",
    "houses/" + house + "/members/" + encodeURIComponent("丙"),
    { role: "admin" },
    house,
  );
  assert.equal(
    (await api(c, "POST", "invitations/" + ci.id + "/accept")).role,
    "admin",
  );
  const backup = await api(a, "POST", "house/backups", {}, house);
  await api(
    a,
    "PATCH",
    "houses/" + house + "/members/" + encodeURIComponent("丙"),
    { role: "member" },
    house,
  );
  await api(a, "DELETE", "furniture/" + ordinary.itemId, undefined, house);
  const added = await api(
    a,
    "POST",
    "furniture",
    { typeId: "desk", name: "备份后增加", x: 2, y: 2 },
    house,
  );
  const grants = await api(a, "GET", "house/grants", undefined, house);
  await api(
    a,
    "DELETE",
    "grants/" + grants.find((g) => g.username === username).id,
    undefined,
    house,
  );
  const deniedAssistant = await b.request.post(
    base + "/api/assistant/commands",
    {
      data: {
        deviceId: two.deviceId,
        requestId: "after-revoke",
        values: { power: true },
      },
    },
  );
  assert.equal(deniedAssistant.status(), 403);
  await api(
    a,
    "DELETE",
    "houses/" + house + "/members/" + encodeURIComponent(username),
    undefined,
    house,
  );
  await api(a, "DELETE", "house/gateway", undefined, house);
  await api(a, "POST", "house/backups/" + backup.id + "/restore", {}, house);
  assert.equal(
    (await api(a, "GET", "house/gateway", undefined, house)).binding,
    null,
  );
  assert.equal(
    (await api(a, "GET", "house/grants", undefined, house)).length,
    0,
  );
  assert.equal((await api(b, "GET", "session")).role, null);
  assert.equal((await api(c, "GET", "session")).role, "member");
  const restored = (await api(a, "GET", "furniture", undefined, house)).items;
  assert.ok(restored.some((i) => i.itemId === ordinary.itemId));
  assert.ok(!restored.some((i) => i.itemId === added.itemId));
  assert.ok(
    (
      await api(
        a,
        "GET",
        "devices/" + two.deviceId + "/state-logs",
        undefined,
        house,
      )
    ).length,
  );
  console.log(
    "F4/F5/E4 正式应用通过：两灯独立，原请求去重，现场回报，重连等待，换机沿用编号，延时项拒绝，旧备份保留撤权及解绑。",
  );
}
