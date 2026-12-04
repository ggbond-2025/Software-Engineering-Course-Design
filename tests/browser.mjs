// 在独立进程和空数据库中从网页验收。保留本次运行的 JSON、数据库和结果。
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const { chromium } = createRequire(path.join(root, "frontend/package.json"))("playwright-core");
const out = path.join(root, "data", "acceptance", new Date().toISOString().replace(/[:.]/g, "-"));
await fs.mkdir(out, { recursive: true });
const db = path.join(out, "acceptance.sqlite3");
const python = path.join(
  root,
  ".venv",
  process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);
let port = 0,
  base,
  server,
  exited,
  browser,
  page;
const report = { version: "V1.0-alpha.1", checks: [], browsers: [] };
const errors = [];

async function start() {
  server = spawn(python, ["-m", "tests.live_server", String(port)], {
    cwd: root,
    env: { ...process.env, SMART_HOME_DB: db },
    stdio: ["pipe", "pipe", "inherit"],
    windowsHide: true,
  });
  exited = once(server, "exit");
  const first = await Promise.race([
    once(server.stdout, "data"),
    exited.then(() => {
      throw Error("验收服务启动失败");
    }),
  ]);
  port = Number(String(first[0]).trim());
  assert(port > 0);
  base = "http://127.0.0.1:" + port;
  for (let i = 0; i < 100; i++) {
    try {
      if ((await fetch(base + "/api/session")).status === 401) return;
    } catch {}
    await delay(100);
  }
  throw Error("验收服务未就绪");
}
async function stop() {
  if (!server) return;
  server.stdin.end();
  await exited;
  server = null;
}
async function capture(name, value) {
  await fs.writeFile(path.join(out, name), JSON.stringify(value, null, 2) + "\n");
}
function passed(name, actual) {
  report.checks.push({ name, actual });
  console.log("PASS", name);
}
async function request(client, method, route, data, status = 200, headers = {}) {
  const response = await client.fetch(base + "/api/" + route, { method, data, headers });
  const body = await response.text();
  assert.equal(response.status(), status, method + " " + route + " " + body);
  return body ? JSON.parse(body) : null;
}
const api = (method, route, data, status, headers) =>
  request(page.request, method, route, data, status, headers);
const exported = () => api("GET", "furniture/export");
const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const dialog = () => page.getByRole("dialog");
async function login(accountLabel) {
  await page.goto(base);
  await button(accountLabel).click();
  await button("登录").click();
  await page.getByRole("heading", { name: "家具库", exact: true }).waitFor();
}
async function goLedger() {
  await button("物品台账").click();
  await page.getByRole("heading", { name: "物品台账", exact: true }).waitFor();
}
async function preview(name) {
  await button("家具库").click();
  await page.getByLabel("搜索模板").fill(name);
  await page
    .locator(".card")
    .filter({ has: page.getByText(name, { exact: true }) })
    .click();
}
async function cloneType(source, name, invalid = false) {
  await preview(source);
  await button("以此新建模板", dialog()).click();
  await page.getByLabel("模板名称").fill(name);
  if (invalid) {
    await page.getByRole("button", { name: "移除示意图 " + source }).click();
    await button("保存模板").click();
    await page.getByRole("alert").filter({ hasText: "至少选择一张" }).waitFor();
    assert.equal(await page.getByLabel("模板名称").inputValue(), name);
    await page.getByLabel("可选示意图").selectOption("readingLamp");
    await button("添加示意图").click();
    await page.getByLabel("宽度（米）").fill("0");
    await button("保存模板").click();
    await page.getByRole("alert").filter({ hasText: "尺寸必须大于" }).waitFor();
    await page.getByLabel("宽度（米）").fill("0.24");
    await page.getByLabel("下限（%）", { exact: true }).fill("90");
    await page.getByLabel("上限（%）", { exact: true }).fill("80");
    await button("保存模板").click();
    await page.getByRole("alert").filter({ hasText: "上下限" }).waitFor();
    await page.getByLabel("下限（%）", { exact: true }).fill("1");
  }
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/furniture-types") && r.request().method() === "POST",
  );
  await button("保存模板").click();
  const res = await saved;
  assert.equal(res.status(), 201);
  await dialog().waitFor({ state: "hidden" });
  return res.json();
}
async function register(type, name, room, x, y) {
  await preview(type);
  await button("登记物品", dialog()).click();
  await page.getByLabel("物品名称").fill(name);
  await page.getByLabel("所属房间").selectOption(room);
  await page.getByLabel("横坐标").fill(String(x));
  await page.getByLabel("纵坐标").fill(String(y));
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/furniture") && r.request().method() === "POST",
  );
  await button("保存物品").click();
  const res = await saved;
  assert.equal(res.status(), 201);
  await page.getByRole("heading", { name: "物品台账", exact: true }).waitFor();
  return res.json();
}
async function detail(name) {
  await page
    .getByRole("row")
    .filter({ has: page.getByText(name, { exact: true }) })
    .getByRole("button", { name: "查看" })
    .click();
}
async function edit(name, modify) {
  await detail(name);
  await button("编辑物品", dialog()).click();
  await modify();
  await button("保存物品").click();
  await dialog().waitFor({ state: "hidden" });
}
async function countRows(n) {
  await page.waitForFunction(
    (count) =>
      document.querySelectorAll("tbody tr").length === count &&
      document.querySelector(".list-head b")?.textContent === String(count),
    n,
  );
}
async function switchHouse(id) {
  const switched=page.waitForResponse(r=>r.url().endsWith("/api/session/house")&&r.request().method()==="PUT");
  await page.getByLabel("当前房屋").selectOption(id);
  assert.equal((await switched).status(),200);
  await page.getByRole("heading", { name: "家具库", exact: true }).waitFor();
  assert.equal((await api("GET", "session")).houseId, id);
}
async function upload(name, data, expected) {
  const received = page.waitForResponse((r) => r.url().endsWith("/api/furniture/import"));
  await page
    .getByLabel("台账文件")
    .setInputFiles({ name, mimeType: "application/json", buffer: Buffer.from(data) });
  const response = await received;
  assert.equal(response.status(), expected);
  return response.json();
}
async function openBrowser(channel, size) {
  browser = await chromium.launch({ channel, headless: true });
  page = await browser.newPage({ viewport: size });
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => errors.push(String(e)));
}
async function test() {
  await start();
  await openBrowser("chrome", { width: 1366, height: 768 });
  await login("另一屋管理员");
  const deskType = await cloneType("书桌", "联调书桌");
  const lightType = await cloneType("阅读灯", "联调阅读灯");
  const desk = await register(deskType.name, "靠窗书桌", "kids", 8, 5);
  const light = await register(lightType.name, "靠窗阅读灯", "kids", 12, 8);
  assert.equal(desk.deviceId, null);
  assert(light.deviceId);
  assert.notEqual(light.itemId, desk.itemId);
  const integration = await exported();
  await page.reload();
  await goLedger();
  await countRows(2);
  await stop();
  await start();
  await page.reload();
  await goLedger();
  await countRows(2);
  assert.deepEqual(await exported(), integration);
  await button("家具库").click();
  await button("新建模板").click();
  await page.getByLabel("模板名称").fill("多能力测试电器");
  await page.getByLabel("类别", { exact: true }).fill("测试");
  await page.getByLabel("物品类型").selectOption("device");
  for (const key of ["power", "mode", "fridgeReading"]) {
    await page.getByLabel("可选能力").selectOption(key);
    await button("添加能力").click();
  }
  const newType = page.waitForResponse(
    (r) => r.url().endsWith("/api/furniture-types") && r.request().method() === "POST",
  );
  await button("保存模板").click();
  assert.equal((await newType).status(), 201);
  await dialog().waitFor({ state: "hidden" });
  await preview("多能力测试电器");
  assert.equal(await dialog().getByRole("switch").count(), 1);
  assert.deepEqual(await dialog().getByLabel("运行模式示例").locator("option").allTextContents(), [
    "标准",
    "节能",
  ]);
  assert.equal(await dialog().getByText("尚无回报", { exact: true }).count(), 1);
  await button("关闭").click();
  const registry = (await api("GET", "catalog")).capabilities;
  const builtins = (await api("GET", "furniture-types")).items.filter(
    (t) => !t.typeId.startsWith("t-") && t.kind === "device",
  );
  for (const spec of builtins) {
    await preview(spec.name);
    assert.equal(await dialog().locator(".cap").count(), spec.capabilities.length);
    for (const cap of spec.capabilities) {
      const entry = dialog()
        .locator(".cap")
        .filter({ has: page.getByText(registry[cap.key].label, { exact: true }) });
      const text = await entry.innerText();
      assert(text.includes(cap.access === "read" ? "只读" : "可读写"));
      if (cap.valueType === "number") assert(text.includes(cap.min + " – " + cap.max + " " + cap.unit));
      if (cap.valueType === "enum") assert(text.includes(cap.options.join(" / ")));
    }
    assert.equal(
      await dialog()
        .locator("img")
        .first()
        .evaluate((img) => img.complete && img.naturalWidth > 0),
      true,
    );
    await button("关闭").click();
    const saved = await api(
      "POST",
      "furniture",
      { name: "联调 " + spec.name, typeId: spec.typeId, roomId: "kids", x: 1, y: 1 },
      201,
    );
    const query = await api("GET", "furniture?keyword=" + encodeURIComponent(saved.name));
    assert(query.items.some((r) => r.deviceId === saved.deviceId && r.itemId === saved.itemId));
  }
  passed("首次联调与进程重启", {
    house: "other",
    account: "other",
    items: [desk.itemId, light.itemId],
    deviceTemplates: builtins.length,
  });
  await button("退出登录").click();
  await login("管理员");
  const custom = await cloneType("阅读灯", "可调阅读灯", true);
  passed("模板字段校验与配置扩展", {
    house: "home",
    account: "admin",
    typeId: custom.typeId,
    invalid: ["缺图", "零尺寸", "上下限颠倒"],
  });
  const target = await register(custom.name, "测试初名", "kids", 12, 8);
  const control = await register(custom.name, "对照设备", "kids", 4, 3);
  assert.notEqual(target.deviceId, control.deviceId);
  assert.notEqual(target.itemId, control.itemId);
  await edit(target.name, async () => {
    await page.getByLabel("物品名称").fill("测试设备甲");
    await page.getByLabel("横坐标").fill("16");
    await page.getByLabel("纵坐标").fill("9");
  });
  await edit(control.name, () => page.getByLabel("启用物品").uncheck());
  assert.equal((await exported()).items.find((i) => i.itemId === control.itemId).enabled, false);
  await edit(control.name, () => page.getByLabel("启用物品").check());
  const pair = await exported();
  await stop();
  await start();
  await page.reload();
  await goLedger();
  await countRows(2);
  assert.deepEqual(await exported(), pair);
  assert.deepEqual(pair.items[0], { ...stripCategory(target), name: "测试设备甲", x: 16, y: 9 });
  assert.deepEqual(pair.items[1], stripCategory(control));
  passed("同模板隔离、停启和重启持久化", {
    house: "home",
    account: "admin",
    target: pair.items[0],
    control: pair.items[1],
  });
  await register("智能吸顶灯", "客厅顶灯", "living", 3, 6);
  await register("书桌", "儿童书桌", "kids", 8, 5);
  await page.getByLabel("筛选房间").selectOption("kids");
  await countRows(3);
  await button("清空筛选").click();
  await countRows(4);
  await page.getByLabel("筛选类别").selectOption("照明");
  await countRows(3);
  await button("清空筛选").click();
  await countRows(4);
  await page.getByLabel("名称关键词").fill("测试设备甲");
  await countRows(1);
  await page.getByLabel("筛选房间").selectOption("living");
  await countRows(0);
  assert.equal(await page.getByLabel("名称关键词").inputValue(), "测试设备甲");
  const download = page.waitForEvent("download");
  await button("导出").click();
  const backup = path.join(out, "四件物品.json");
  await (await download).saveAs(backup);
  const four = JSON.parse(await fs.readFile(backup, "utf8"));
  assert.equal(four.items.length, 4);
  assert.deepEqual((await api("GET", "furniture?keyword=%25")).items, []);
  await button("清空筛选").click();
  await countRows(4);
  await page.screenshot({ path: path.join(out, "四件物品台账.png") });
  passed("独立与组合筛选、全屋导出", {
    house: "home",
    account: "admin",
    kids: 3,
    lighting: 3,
    keyword: 1,
    intersection: 0,
    export: 4,
  });
  await switchHouse("copy");
  await goLedger();
  await countRows(0);
  const { typeId, ...definition } = custom;
  const equivalent = await api("POST", "furniture-types", definition, 201);
  assert.notEqual(typeId, equivalent.typeId);
  for (let i = 0; i < 2; i++) {
    assert.equal((await upload("台账.json", JSON.stringify(four), 200)).count, 4);
    await countRows(4);
  }
  const restored = await exported();
  assert.deepEqual(
    restored.items,
    four.items.map((i) => ({
      ...i,
      typeId: i.typeId === typeId ? equivalent.typeId : i.typeId,
      placed: false,
    })),
  );
  await capture("成功副本.json", restored);
  const damaged = '{"items": [';
  await fs.writeFile(path.join(out, "损坏文件.json"), damaged);
  await upload("损坏文件.json", damaged, 400);
  await page.getByRole("alert").filter({ hasText: "损坏" }).waitFor();
  assert.deepEqual(await exported(), restored);
  const invalid = structuredClone(four);
  invalid.items[0].name = "回滚检查";
  invalid.items[1].roomId = "unknown-room";
  await capture("第二条无效房间.json", invalid);
  const err = await upload("坏引用.json", JSON.stringify(invalid), 422);
  assert.deepEqual([err.row, err.field, err.itemId], [2, "roomId", control.itemId]);
  await page.getByRole("alert").filter({ hasText: "第 2 条" }).waitFor();
  assert.deepEqual(await exported(), restored);
  const duplicate = structuredClone(four);
  duplicate.items[1].itemId = duplicate.items[0].itemId;
  assert.equal((await upload("重复编号.json", JSON.stringify(duplicate), 409)).row, 2);
  assert.deepEqual(await exported(), restored);
  passed("交换、引用映射、重导与整批回滚", {
    house: "copy",
    account: "admin",
    counts: [4, 4],
    errors: [400, 422, 409],
    badRow: err.row,
    changedAfterFailure: 0,
  });
  await switchHouse("home");
  await goLedger();
  await countRows(4);
  await detail("测试设备甲");
  await button("编辑物品", dialog()).click();
  await page.getByLabel("物品名称").fill("  ");
  await button("保存物品").click();
  await page.getByRole("alert").filter({ hasText: "名称" }).waitFor();
  await page.getByLabel("物品名称").fill("测试设备甲");
  await page.getByLabel("横坐标").fill("-1");
  await button("保存物品").click();
  await page.getByRole("alert").filter({ hasText: "横坐标" }).waitFor();
  await button("取消").click();
  const client = await browser.newContext();
  try {
    const add = { typeId: "desk", name: "无权操作", x: 1, y: 1 };
    await request(client.request, "POST", "furniture", add, 401);
    await request(client.request, "POST", "login", { username: "member", password: "HomeMember123" });
    for (const [method, route, body] of [
      ["POST", "furniture", add],
      ["PUT", "furniture/" + target.itemId, {}],
      ["DELETE", "furniture/" + target.itemId],
      ["GET", "furniture/export"],
      ["POST", "furniture/import", four],
      ["POST", "furniture-types", definition],
    ]) {
      await request(client.request, method, route, body, 403);
    }
    await request(client.request, "PUT", "session/house", { houseId: "other" }, 403);
    await request(client.request, "POST", "login", { username: "other", password: "OtherAdmin123" });
    await request(client.request, "DELETE", "furniture/" + target.itemId, undefined, 404);
    await api("POST", "furniture", { ...add, roomId: "absent" }, 422);
    await api("POST", "furniture", add, 409, { "X-Current-House": "copy" });
    assert.deepEqual(await exported(), four);
  } finally {
    await client.close();
  }
  passed("错误输入、成员权限与跨屋隔离", {
    accounts: ["未登录", "member", "other", "admin"],
    http: [401, 403, 404, 422, 409],
    homeUnchanged: true,
  });
  await detail(control.name);
  await button("删除物品").click();
  assert((await dialog().innerText()).includes(control.itemId));
  await button("确认删除").click();
  await countRows(3);
  await page.reload();
  await goLedger();
  await countRows(3);
  const final = await exported();
  assert.deepEqual(
    final.items,
    four.items.filter((i) => i.itemId !== control.itemId),
  );
  await capture("原屋删除后.json", final);
  await switchHouse("copy");
  assert.deepEqual(await exported(), restored);
  passed("原屋删除与副本移交", {
    original: 3,
    copy: 4,
    f3Item: target.itemId,
    f4Devices: [target.deviceId, control.deviceId],
  });
  await browser.close();
  browser = null;
  let lastHouse="copy";
  for (const channel of ["chrome", "msedge"]) {
    for (const size of [
      { width: 1366, height: 768 },
      { width: 1920, height: 1080 },
    ]) {
      await openBrowser(channel, size);
      await login("管理员");
      assert.equal((await api("GET","session")).houseId,lastHouse);
      if(lastHouse!=="home")await switchHouse("home");
      lastHouse="home";
      await page.locator(".card").first().waitFor();
      await fits();
      await preview("智能冰箱");
      await dialog().getByText("冷藏实测温度", { exact: true }).waitFor();
      await button("关闭").click();
      await goLedger();
      await countRows(3);
      await fits();
      await detail("测试设备甲");
      await dialog().getByText(target.deviceId, { exact: true }).waitFor();
      await button("关闭").click();
      report.browsers.push({
        channel,
        version: browser.version(),
        ...size,
        libraryClicks: 1,
        ledgerClicks: 1,
      });
      await browser.close();
      browser = null;
    }
  }
  await openBrowser("chrome", { width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce", contrast: "more" });
  await login("管理员");
  await fits();
  await button("智能电器").click();
  assert.equal(await button("智能电器").getAttribute("aria-pressed"), "true");
  await preview("智能冰箱");
  const sheet = await dialog().boundingBox();
  assert(sheet && sheet.x >= 0 && sheet.x + sheet.width <= 390 && sheet.y + sheet.height <= 845);
  assert.equal(
    await dialog()
      .locator(".dialog-head")
      .evaluate((el) => getComputedStyle(el).backdropFilter),
    "none",
  );
  assert.equal(await button("关闭").evaluate((el) => getComputedStyle(el).transitionDuration), "0s");
  await page.keyboard.press("Escape");
  await dialog().waitFor({ state: "hidden" });
  await goLedger();
  await countRows(3);
  await fits();
  await detail("测试设备甲");
  await dialog().getByText(target.deviceId, { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await dialog().waitFor({ state: "hidden" });
  report.mobile = {
    width: 390,
    height: 844,
    reducedMotion: true,
    highContrast: true,
    keyboardDismiss: true,
  };
  await browser.close();
  browser = null;
  assert.deepEqual(errors, []);
  await capture("验收数据.json", report);
  console.log("验收材料", out);
}
async function fits() {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  for (const label of ["家具库", "物品台账"]) {
    const box = await button(label).boundingBox();
    assert(box && box.y >= 0 && box.y + box.height <= (await page.evaluate(() => innerHeight)));
  }
}
function stripCategory(item) {
  const { category, ...rest } = item;
  return rest;
}
try {
  await test();
} finally {
  if (browser) await browser.close();
  await stop();
}
