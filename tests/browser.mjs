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
const report = { version: null, checks: [], browsers: [] };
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
async function assertAligned(input, action) {
  const field = await input.boundingBox();
  const control = await action.boundingBox();
  assert(field && control, "输入框和按钮均可见");
  assert(field.x + field.width <= control.x, "输入框在操作按钮左侧");
  assert(Math.abs(field.y - control.y) < 1, "输入框和按钮顶部对齐");
  assert(Math.abs(field.y + field.height - control.y - control.height) < 1, "输入框和按钮底部对齐");
}
const dialog = () => page.locator("dialog[open]:not(.ledger-sheet)");
const ledger = () => page.locator(".ledger-sheet[open]");
const inspector = () => page.getByRole("region", { name: "模板预览" });
async function closeLedger() {
  if (await ledger().isVisible()) await button("关闭", ledger()).click();
}
async function login(accountLabel) {
  await page.goto(base);
  await button(accountLabel).click();
  await button("登录").click();
  await page.getByRole("navigation", { name: "住宅导航" }).waitFor();
  assert.equal(await button("家庭管家").getAttribute("aria-current"), "page");
  assert.equal(await page.locator('.primary-nav button').count(), 6);
  await page.locator('.welcome').waitFor();
  await button("我的家").click();
  assert.equal(await button("房屋户型").getAttribute("aria-current"), "page");
  assert.equal(await button("家具库").count(), 0);
}
async function ensureEditing() {
  await page.getByRole("navigation", { name: /住宅导航|房屋编辑步骤/ }).waitFor();
  if (await button("我的家").isVisible()) await button("我的家").click();
  if (await button("编辑户型").isVisible()) await button("编辑户型").click();
  await page.getByRole("navigation", { name: "房屋编辑步骤" }).waitFor();
}
async function leaveEditing() {
  await closeLedger();
  if (await button("完成编辑").isVisible()) await button("完成编辑").click();
  await page.getByRole("navigation", { name: "住宅导航" }).waitFor();
}
async function goLedger({ editing = false } = {}) {
  if (editing) {
    await closeLedger();
    await ensureEditing();
  }
  if (!await ledger().isVisible() && !await button("物品台账").isVisible()) await button("我的家").click();
  if (!await ledger().isVisible()) await button("物品台账").click();
  await page.getByRole("heading", { name: "物品台账", exact: true }).waitFor();
}
async function preview(name) {
  await closeLedger();
  await ensureEditing();
  await button("家具库").click();
  await page.getByLabel("搜索模板").fill(name);
  await page
    .locator(".card")
    .filter({ has: page.getByText(name, { exact: true }) })
    .click();
}
async function cloneType(source, name, invalid = false) {
  await preview(source);
  await button("以此新建模板", inspector()).click();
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
  await button("登记物品", inspector()).click();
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
  await closeLedger();
  const switched=page.waitForResponse(r=>r.url().endsWith("/api/session/house")&&r.request().method()==="PUT");
  await page.getByLabel("当前房屋").selectOption(id);
  assert.equal((await switched).status(),200);
  await page.getByRole("navigation", { name: "住宅导航" }).waitFor();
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
async function checkPicker(field, duration) {
  const select = page.getByLabel(field, { exact: true });
  await select.focus();
  await page.keyboard.press("Space");
  await page.locator("select:open").waitFor();
  assert.equal(await select.evaluate((el) =>
    getComputedStyle(el, "::picker(select)").transitionDuration.split(",")[0],
  ), duration);
  await page.keyboard.press("Escape");
  await page.locator("select:open").waitFor({ state: "hidden" });
}

async function checkDemoPath() {
  await closeLedger();
  await preview("书桌");
  const map = page.locator("svg.plan-map");
  const dragResult = page.waitForResponse((r) =>
    r.url().endsWith("/api/furniture") && r.request().method() === "POST");
  await page.locator(".card").filter({ has: page.getByText("书桌", { exact: true }) })
    .dragTo(map);
  const dragResponse = await dragResult;
  assert.equal(dragResponse.status(), 201);
  const dragged = await dragResponse.json();
  assert.equal(dragged.placed, true);
  await map.getByText("书桌", { exact: true }).waitFor();
  await preview("阅读灯");
  await inspector().getByText("宽 × 深 × 高", { exact: true }).waitFor();
  await page.screenshot({ path: path.join(out, "家具库与户型.png") });
  await goLedger({ editing: true });
  await button("登记物品", ledger()).click();
  const type = dialog().getByRole("combobox", { name: "类型模板" });
  await type.fill("书桌");
  await type.press("ArrowDown");
  await dialog().getByRole("option", { name: /^书桌/ }).click();
  assert.equal(await type.inputValue(), "书桌");
  await dialog().getByLabel("物品名称").fill("从台账登记的书桌");
  await dialog().getByLabel("所属房间").selectOption("kids");
  await button("保存物品", dialog()).click();
  await dialog().waitFor({ state: "hidden" });
  await leaveEditing();
  await goLedger();
  const row = ledger().getByRole("row").filter({ hasText: "从台账登记的书桌" });
  await button("布放", row).click();
  await page.getByRole("navigation", { name: "房屋编辑步骤" }).waitFor();
  await map.click({ position: { x: 160, y: 165 } });
  await map.getByText("从台账登记的书桌", { exact: true }).waitFor();
  await leaveEditing();
  await goLedger();
  await button("定位", row).click();
  assert.equal(await page.getByLabel("户型中的物品").locator("option:checked").textContent(), "从台账登记的书桌");
  assert.equal(await button("移动物品").count(), 0);
  assert.equal(await button("旋转 45°").count(), 0);
  const registered = (await exported()).items.find((item) => item.name === "从台账登记的书桌");
  assert.equal(registered.placed, true);
  assert.equal(registered.roomId, "kids");
  passed("Demo 操作路径与正式台账", { drag: dragged.itemId, registerAndLocate: registered.itemId });

  await preview("电饭煲");
  const riceResponse = page.waitForResponse((r) =>
    r.url().endsWith("/api/furniture") && r.request().method() === "POST");
  await page.locator(".card").filter({ has: page.getByText("电饭煲", { exact: true }) })
    .dragTo(map, { targetPosition: { x: 225, y: 185 } });
  const response = await riceResponse;
  assert.equal(response.status(), 201);
  const rice = await response.json();
  assert.equal(rice.connected, false);
  await leaveEditing();
  const selectedItem = page.getByRole("complementary", { name: "选中项" });
  const riceControl = selectedItem.locator(".control");
  await riceControl.getByRole("heading", { name: "电饭煲" }).waitFor();
  const selectedText = await selectedItem.innerText();
  assert(!selectedText.includes(rice.deviceId), "户型详情不显示逻辑设备编号");
  assert(!selectedText.includes(rice.itemId), "户型详情不显示物品编号");
  assert.deepEqual(await riceControl.locator(".cap-row b").allTextContents(), ["当前阶段", "电饭煲状态"]);
  assert.equal(await button("设置电饭煲状态", riceControl).isDisabled(), true);
  await assertAligned(riceControl.getByLabel("电饭煲状态"), button("设置电饭煲状态", riceControl));
  passed("户型右栏使用中文能力名称并隐藏编号", { device: rice.name });
}
async function checkHouseEditor() {
  const route = "houses/home/layout";
  const lock = await api("POST", "furniture", { name: "验收门锁", typeId: "smartLock", x: 0, y: 0 }, 201);
  await ensureEditing();
  const steps = page.getByRole("navigation", { name: "房屋编辑步骤" });
  for (const label of ["户型与门窗", "家具库", "物品台账"]) {
    await button(label, steps).waitFor();
  }
  const map = page.locator("svg.plan-map");
  function screen(x, y) {
    return map.evaluate((el, [a, b]) => {
      const point = new DOMPoint(a, b).matrixTransform(el.getScreenCTM());
      return { x: point.x, y: point.y };
    }, [x, y]);
  }
  async function click(x, y) {
    const point = await screen(x, y);
    await page.mouse.click(point.x, point.y);
  }
  async function drag(x1, y1, x2, y2) {
    const from = await screen(x1, y1);
    const to = await screen(x2, y2);
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(to.x, to.y, { steps: 5 });
    await page.mouse.up();
  }
  function status(message) {
    return page.locator(".floor-foot").getByText(message, { exact: true }).waitFor();
  }
  await button("编辑名称").click();
  await dialog().getByLabel("房间名称").fill("验收书房");
  await button("保存名称", dialog()).click();
  await button("正方形").click();
  await click(4, 3);
  await status("已绘制房间");
  await button("长方形").click();
  await click(29, 3);
  await map.locator("[data-outline]").nth(1).waitFor();
  const drawn = await api("GET", route);
  const left = drawn.roomOutlines[0];
  assert.equal(drawn.roomOutlines.length, 2);
  await button("墙体").click();
  await click(6, 30);
  await click(24, 30);
  await status("已保存墙段");
  await button("门").click();
  await click(12, 3);
  await status("已添加门");
  await page.getByLabel("绑定门锁").selectOption(lock.itemId);
  await status("已保存门锁关联");
  await button("窗").click();
  await click(4, 13);
  await status("已添加窗");
  await drag(12, 12, 14, 15);
  await status("已移动房间");
  await drag(26, 15, 28, 15);
  await status("已调整房间尺寸");
  const resized = await api("GET", route);
  assert.deepEqual(resized.walls.find((wall) => wall.id === left.wallIds[0]),
    { id: left.wallIds[0], x1: 6, y1: 6, x2: 28, y2: 6 });
  assert.equal(resized.openings.find((entry) => entry.type === "door").lockItemId, lock.itemId);
  await button("撤销").click();
  await status("已撤销户型操作");
  assert.equal((await api("GET", route)).walls.find((wall) => wall.id === left.wallIds[0]).x2, 26);
  await button("重做").click();
  await status("已重做户型操作");
  assert.deepEqual(await api("GET", route), resized);
  await button("放大").click();
  assert.equal(await button("重置缩放").textContent(), "120%");
  await button("适应画布").click();
  await page.screenshot({ path: path.join(out, "正式房屋编辑.png") });
  await button("完成编辑").click();
  await button("智能生活").click();
  await button("环境策略").click();
  const roomPicker = page.getByLabel("房间", { exact: true });
  await roomPicker.locator('option[value="' + left.roomId + '"]').waitFor({ state: "attached" });
  await page.locator('.spatial-list button').filter({hasText:'验收书房'}).click();
  assert.equal(await roomPicker.inputValue(), left.roomId);
  await page.getByRole("heading", { name: "规则与读数" }).waitFor();
  await button("我的场景").click();
  await button("成员授权").click();
  await page.getByRole("heading", { name: "成员授权" }).waitFor();
  await page.reload();
  await button("我的家").click();
  await map.getByText("验收书房", { exact: true }).waitFor();
  assert.deepEqual(await api("GET", route), resized);
  const previous = await page.request.get(base + "/api/" + route);
  const etag = previous.headers().etag;
  await api("PUT", route, { ...resized, openings: resized.openings.slice(0, 1) });
  const stale = await page.request.put(base + "/api/" + route, { data: resized, headers: { "If-Match": etag } });
  assert.equal(stale.status(), 409);
  assert.equal((await api("GET", route)).openings.length, 1);
  passed("四步房屋编辑、画布操作与并发保存", { outlines: 2, lock: lock.itemId, staleWrite: 409 });
}
async function checkCanvasItem() {
  const item = await api("POST", "furniture", {
    typeId: "desk", name: "画布临时物品", x: 42, y: 18, placed: true,
  }, 201);
  await page.reload();
  await ensureEditing();
  const pane = page.getByRole("complementary", { name: "选中项" });
  const picker = pane.getByLabel("台账物品");
  await picker.selectOption(item.itemId);
  await button("编辑物品", pane).click();
  await dialog().getByLabel("物品名称").fill("画布改名物品");
  await button("保存物品", dialog()).click();
  await dialog().waitFor({ state: "hidden" });
  await pane.getByRole("option", { name: "画布改名物品", exact: true }).waitFor({ state: "attached" });
  assert.equal(await ledger().count(), 0);
  assert((await api("GET", "furniture")).items.some((row) => row.itemId === item.itemId && row.name === "画布改名物品"));
  await button("删除物品", pane).click();
  await button("取消", dialog()).click();
  assert.equal(await picker.inputValue(), item.itemId);
  await button("删除物品", pane).click();
  await button("确认删除", dialog()).click();
  await pane.getByRole("option", { name: "画布改名物品", exact: true }).waitFor({ state: "detached" });
  await page.reload();
  assert(!(await api("GET", "furniture")).items.some((row) => row.itemId === item.itemId));
  assert(!(await api("GET", "houses/home/layout")).placements.some((row) => row.itemId === item.itemId));
  passed("F3-04 画布编辑、取消和确认删除与台账同步", { itemId: item.itemId });
}
async function checkReferencePlan() {
  await page.reload();
  await button("我的家").click();
  await ensureEditing();
  const steps = page.getByRole("navigation", { name: "房屋编辑步骤" });
  const importButton = button("导入参考户型");
  const importBox = await importButton.boundingBox();
  const uploadBox = await button("导入户型").boundingBox();
  assert(importBox && uploadBox && importBox.y === uploadBox.y && importBox.width === uploadBox.width);
  const editorRail = page.getByRole("complementary", { name: "房屋工具与家具库" });
  const viewport = page.viewportSize();
  await page.setViewportSize({ ...viewport, height: 550 });
  const navigationStaysVisible = await editorRail.evaluate((rail) => {
    const tools = rail.querySelector(".drawing-tools");
    const scroller = tools.scrollHeight > tools.clientHeight ? tools : rail;
    scroller.scrollTop = scroller.scrollHeight;
    const navigation = rail.querySelector("nav").getBoundingClientRect();
    const sidebar = rail.getBoundingClientRect();
    return scroller.scrollTop > 0 && navigation.top >= sidebar.top && navigation.bottom <= sidebar.bottom;
  });
  await page.setViewportSize(viewport);
  assert(navigationStaysVisible, "滚动户型工具后，编辑步骤应完整留在左栏顶部");
  const map = page.locator("svg.plan-map");
  const layoutRoute = "houses/home/layout";
  async function clearPlan() {
    await button("清空户型").click();
    await button("确认清空", dialog()).click();
    await page.locator(".floor-foot").getByText("已清空户型").waitFor();
    assert.equal(await map.locator("[data-opening]").count(), 0);
    assert.equal((await api("GET", layoutRoute)).placements.length, 0);
  }
  async function loadReference() {
    await importButton.click({ timeout: 3000 });
    await dialog().locator(".reference-summary").getByText("28", { exact: true }).first().waitFor();
    const devices = dialog().locator("details.reference-devices");
    if (!(await devices.evaluate((entry) => entry.open))) await devices.locator("summary").click();
    const confirmationVisible = await button("确认导入", dialog()).evaluate((element) => {
      const buttonBox = element.getBoundingClientRect();
      const dialogBox = element.closest("dialog").getBoundingClientRect();
      return buttonBox.top >= dialogBox.top && buttonBox.bottom <= dialogBox.bottom;
    });
    assert(confirmationVisible, "展开参考户型的电器清单后，确认导入仍应可见");
    await page.screenshot({ path: path.join(out, "参考户型弹窗.png") });
    const imported = page.waitForResponse((response) =>
      response.url().endsWith("/layout/reference") && response.request().method() === "POST");
    await button("确认导入", dialog()).click();
    const response = await imported;
    assert.equal(response.status(), 200, await response.text());
    await page.locator(".floor-foot").getByText("已导入参考户型").waitFor();
    return api("GET", layoutRoute);
  }
  await clearPlan();
  const sample = await loadReference();
  assert.equal(await map.locator("[data-outline]").count(), 6);
  assert.equal(await map.locator("[data-opening]").count(), 11);
  assert.equal(sample.placements.length, 28);
  assert.equal(Object.keys(sample.referenceSlots).length, 28);
  assert(!sample.referenceItems?.length);
  assert.equal(sample.roomOutlines.find((row) => row.roomId === "living").wallIds.length, 6);
  await compareWithDemo(sample, map);
  const entryLock = sample.referenceSlots["entry-lock"];
  assert.equal(await map.locator('[data-opening="entry-door"]').locator('[data-item="' + entryLock + '"]').count(), 1);
  assert.equal(await map.locator('[data-item="' + entryLock + '"]').count(), 1);
  await clearPlan();
  assert.deepEqual((await loadReference()).referenceSlots, sample.referenceSlots);
  await map.locator(".map-item image").evaluateAll(async (icons) => {
    await Promise.all(icons.map(async (icon) => {
      const asset = new Image();
      asset.src = icon.getAttribute("href");
      await asset.decode();
    }));
  });
  await map.screenshot({ path: path.join(out, "正式参考户型.png") });
  const sofaIcon = map.locator(".map-item").filter({ has: page.getByText("客厅沙发", { exact: true }) }).locator("image");
  await sofaIcon.click();
  const furniture = map.locator(".map-item.is-selected image");
  assert.equal(await furniture.getAttribute("data-art"), "sofa");
  const original = Number(await furniture.getAttribute("width"));
  await assertAligned(page.getByLabel("图标大小（%）"), button("应用大小"));
  await page.getByLabel("图标大小（%）").fill("150");
  await button("应用大小").click();
  await page.locator(".floor-foot").getByText("已调整图标大小").waitFor();
  assert(Math.abs(Number(await furniture.getAttribute("width")) - original * 1.5) < 0.001);
  const layoutFile = await api("GET", layoutRoute + "/export");
  assert.equal(layoutFile.layout.placements.find((item) => item.itemId === sample.referenceSlots["living-sofa"]).iconScale, 150);
  assert.deepEqual(layoutFile.layout.referenceSlots, sample.referenceSlots);
  const importedItems = layoutFile.ledger.items.filter((item) => Object.values(sample.referenceSlots).includes(item.itemId));
  assert.equal(importedItems.length, 28);
  assert.equal(importedItems.filter((item) => item.deviceId).length, 17);
  await button("撤销").click();
  await page.locator(".floor-foot").getByText("已撤销户型操作").waitFor();
  assert.equal(Number(await furniture.getAttribute("width")), original);
  assert.equal((await api("GET", layoutRoute)).placements.find((row) => row.itemId === sample.referenceSlots["child-curtain"]).openingId, "child-window");
  await button("重做").click();
  await page.locator(".floor-foot").getByText("已重做户型操作").waitFor();
  await page.screenshot({ path: path.join(out, "图标缩放.png") });
  await page.reload();
  await button("我的家").click();
  await sofaIcon.click();
  assert(Math.abs(Number(await furniture.getAttribute("width")) - original * 1.5) < 0.001);
  assert.equal(await button("移动物品").count(), 0);
  assert.equal(await button("旋转 45°").count(), 0);
  await goLedger({ editing: true });
  const sofa = ledger().getByRole("row").filter({ hasText: "客厅沙发" });
  await ledger().getByRole("row").filter({ hasText: "客厅空调" }).getByText("未接入", { exact: true }).waitFor();
  await sofa.waitFor();
  assert.equal(await sofa.getByText(/启用|停用/).count(), 0);
  await button("编辑", sofa).click();
  assert.equal(await dialog().getByLabel("启用物品").count(), 0);
  await button("取消", dialog()).click();
  await closeLedger();
  await leaveEditing();
  await button("设备接入").click();
  assert.equal(await button("新建场景").count(), 0);
  assert.equal(await page.locator(".equipment-device-list").getByText("客厅沙发").count(), 0);
  await button("房屋户型").click();
  assert.equal(await steps.count(), 0);
  await button("智能生活").click();
  await button("新建场景").waitFor();
  await button("家庭守护").click();
  await button("守护规则").click();
  await page.getByRole("heading", { name: "巡检目标", exact: true }).waitFor();
  assert.equal(await page.getByLabel("入户门锁").locator("option").count(), 1);
  assert.equal(await page.getByRole("group", { name: "关注的设备" }).getByRole("checkbox").count(), 0);
  passed("参考户型完整入账、重复导入及日常与编辑分离", { rooms: 6, openings: 11, items: 28, devices: 17, iconScale: 150 });
}

async function checkLedgerNames() {
  await leaveEditing();
  const { roomId } = (await api("GET", "furniture")).items.find((item) => item.name === "客厅吸顶灯");
  const addLamp = (x, y, placed = true) => api("POST", "furniture", {
    typeId: "lamp", name: "沙发灯", roomId, x, y, placed,
  }, 201);
  const first = await addLamp(25, 36);
  const second = await addLamp(28, 36);
  await addLamp(0, 0, false);
  await goLedger();
  const keyword = ledger().getByLabel("名称关键词");
  await keyword.fill("沙发灯");
  await countRows(3);
  const table = ledger().locator("tbody tr");
  await table.nth(1).locator(".ledger-position").click();
  const panel = ledger().getByRole("region", { name: "位置预览" });
  const map = panel.locator("svg.ledger-map");
  const view = () => map.evaluate((svg) => {
    const { x, y, width, height } = svg.viewBox.baseVal;
    return { cx: x + width / 2, cy: y + height / 2, width };
  });
  const checkSelection = async (item) => {
    assert((await panel.innerText()).includes(item.deviceId.slice(-6)));
    const { cx, cy } = await view();
    assert(Math.abs(item.x - cx) < .001 && Math.abs(item.y - cy) < .001);
  };
  await map.waitFor();
  await checkSelection(second);
  await map.getByRole("button", { name: new RegExp(first.deviceId.slice(-6)) }).click();
  await checkSelection(first);
  await button("下一件").click();
  await checkSelection(second);
  await button("改名与备注", panel).click();
  await dialog().getByLabel("物品名称").fill("沙发灯 · 阅读区");
  await dialog().getByLabel("备注（选填）").fill("沙发右侧，靠阳台");
  await button("保存名称和备注").click();
  await panel.getByText("沙发右侧，靠阳台", { exact: true }).waitFor();
  const result = (await api("GET", "furniture")).items;
  assert.deepEqual(result.find((item) => item.itemId === first.itemId), first);
  assert.deepEqual(result.find((item) => item.itemId === second.itemId), {
    ...second, name: "沙发灯 · 阅读区", note: "沙发右侧，靠阳台",
  });
  await checkSelection(second);
  await button("下一件").click();
  await panel.getByText(/这件物品尚未布放/).waitFor();
  await button("上一件").click();
  await button("表格").click();
  assert.equal(await keyword.inputValue(), "沙发灯");
  await table.nth(1).getByText("沙发右侧，靠阳台").waitFor();
  await page.screenshot({ path: path.join(out, "同名设备.png") });
  await keyword.fill("靠阳台");
  await countRows(1);
  await page.setViewportSize({ width: 390, height: 844 });
  await button("位置视图").click();
  await checkSelection(second);
  assert(await ledger().evaluate((el) => el.scrollWidth <= el.clientWidth));
  await closeLedger();
  await page.setViewportSize({ width: 1366, height: 768 });
  passed("同名设备的核对、改名、备注检索和手机位置视图", { matches: 3, changed: 1 });

  // Expand the room to 60 × 40 m and put two lamps at the same distant point.
  const corners = [[0, 0], [300, 0], [300, 200], [0, 200]];
  const walls = corners.map(([x1, y1], i) => {
    const [x2, y2] = corners[(i + 1) % corners.length];
    return { id: `side-${i}`, x1, y1, x2, y2 };
  });
  await api("PUT", "houses/home/layout", { walls, roomOutlines: [{ roomId, wallIds: walls.map((w) => w.id) }] });
  const far = await addLamp(290, 190);
  const sameSpot = await addLamp(290, 190);
  await goLedger();
  await keyword.fill("沙发灯");
  await countRows(5);
  await table.nth(3).locator(".ledger-position").click();
  await checkSelection(far);
  const local = await view();
  await button("全屋").click();
  assert((await view()).width >= 300);
  await button("设备附近").click();
  assert.deepEqual(await view(), local);
  await button("放大预览").click();
  assert((await view()).width < local.width);
  await ledger().locator(".ledger-picker button").filter({ hasText: sameSpot.deviceId.slice(-6) }).click();
  await checkSelection(sameSpot);
  passed("大房间局部居中、全屋缩放和重叠设备选择", { roomMetres: [60, 40], localWidth: local.width });
}

async function checkSharedRoom() {
  const route = "houses/home/layout";
  const initial = await api("GET", route);
  await api("PUT", route, { ...initial, walls: [], openings: [], roomOutlines: [], placements: [] });
  const lock = await api("POST", "furniture", { name: "共墙验收门锁", typeId: "smartLock", x: 0, y: 0 }, 201);
  await page.reload();
  await ensureEditing();
  const map = page.locator("svg.plan-map");
  await map.waitFor();
  async function click(x, y) {
    const point = await map.evaluate((el, [a, b]) => {
      const location = new DOMPoint(a, b).matrixTransform(el.getScreenCTM());
      return { x: location.x, y: location.y };
    }, [x, y]);
    await page.mouse.click(point.x, point.y);
  }
  const status = (name) => page.locator(".floor-foot").getByText(name, { exact: true }).waitFor();
  assert(initial.rooms.some((room) => room.name === "儿童房"));
  assert.equal(await button("补画已有房间").count(), 0);
  const warning = /已有同名房间.*编号不同.*不会继承原房间的设备和授权/;
  await button("编辑名称").click();
  await dialog().getByLabel("房间名称").fill(" 儿童房 ");
  await dialog().getByText(warning).waitFor();
  await button("保存名称", dialog()).click();
  await page.locator(".drawing-tools").getByText(warning).waitFor();
  await page.screenshot({ path: path.join(out, "A01-同名房间提示.png") });
  await button("正方形").click();
  await click(4, 4);
  await status("已绘制房间");
  const points = [[24, 4], [44, 4], [44, 14], [35, 14], [35, 24], [24, 24]];
  await button("墙体").click();
  for (let i = 0; i < points.length - 1; i++) {
    await click(...points[i]);
    const response = page.waitForResponse((result) => result.url().endsWith("/api/" + route)
      && result.request().method() === "PUT");
    await click(...points[i + 1]);
    assert.equal((await response).status(), 200);
    await status("已保存墙段");
    await button("墙体").waitFor();
  }
  await button("沿墙围房").click();
  for (const point of [[34, 4], [44, 9], [39, 14], [35, 19], [29, 24], [24, 14]]) await click(...point);
  await button("保存墙段轮廓").click();
  await status("已绘制房间");
  const drawn = await api("GET", route);
  const [square, corner] = drawn.roomOutlines;
  assert.equal(drawn.rooms.length, initial.rooms.length + 2);
  assert.equal(drawn.rooms.find((room) => room.roomId === square.roomId).name, "儿童房");
  assert.deepEqual(drawn.rooms.slice(0, initial.rooms.length), initial.rooms);
  assert(!initial.rooms.some((room) => room.roomId === square.roomId || room.roomId === corner.roomId));
  assert.deepEqual([square.wallIds.length, corner.wallIds.length], [4, 6]);
  const shared = square.wallIds.filter((id) => corner.wallIds.includes(id));
  assert.equal(shared.length, 1);

  const placed = await api("POST", "furniture", {
    typeId: "smartLock", name: "轮廓删除对照电器", x: 9, y: 9, roomId: square.roomId, placed: true,
  }, 201);
  await page.reload();
  await ensureEditing();
  await map.locator('[data-item="' + placed.itemId + '"]').waitFor();
  for (const [x, itemId] of [[12, lock.itemId], [34, placed.itemId]]) {
    await button("门").click();
    await click(x, 4);
    await status("已添加门");
    await page.getByLabel("绑定门锁").selectOption(itemId);
    await status("已保存门锁关联");
  }
  const before = await api("GET", route);
  assert.deepEqual(before.openings.map((entry) => entry.lockItemId), [lock.itemId, placed.itemId]);
  await page.screenshot({ path: path.join(out, "A01-共墙与两门两锁.png") });
  await click(15, 15);
  await page.getByText(/保留房间、已布放物品和授权/).waitFor();
  await page.screenshot({ path: path.join(out, "A01-移除轮廓前提示.png") });
  await button("移除绘制轮廓").click();
  await status("已移除图纸中的选中项");
  const removed = await api("GET", route);
  assert.deepEqual(removed.roomOutlines, [corner]);
  assert.deepEqual(removed.rooms, before.rooms);
  assert.deepEqual(removed.walls.find((wall) => wall.id === shared[0]), before.walls.find((wall) => wall.id === shared[0]));
  assert.deepEqual(removed.placements, before.placements);
  await button("撤销").click();
  await status("已撤销户型操作");
  assert.deepEqual(await api("GET", route), before);

  const values = { name: placed.name, roomId: placed.roomId, x: placed.x, y: placed.y,
    angle: placed.angle, placed: true };
  for (const enabled of [false, true]) {
    await api("PUT", "furniture/" + placed.itemId, { ...values, enabled });
    await page.reload();
    await button("我的家").click();
    await map.locator('[data-item="' + placed.itemId + '"]').waitFor();
    const record = (await exported()).items.find((entry) => entry.itemId === placed.itemId);
    assert.deepEqual([record.deviceId, record.enabled, record.placed], [placed.deviceId, enabled, true]);
    assert.deepEqual((await api("GET", route)).placements, before.placements);
  }
  passed("A01 新建房间、共墙删除与撤销、逐门配锁及停启布放", {
    roomId: square.roomId, sharedWall: shared[0], doors: before.openings.map((entry) => entry.id),
    itemId: placed.itemId, deviceId: placed.deviceId,
  });
  await button("设置中心").click();
  await page.getByLabel("房间编号").fill("another-kids");
  await page.getByLabel("房间名称", { exact: true }).fill("儿童房");
  await page.getByText(warning).waitFor();
  await button("添加房间").click();
  await page.getByText(warning).waitFor({ state: "detached" });
  const after = await api("GET", route);
  assert(after.rooms.some((room) => room.roomId === "another-kids" && room.name === "儿童房"));
  assert.deepEqual(after.placements, before.placements);
  await checkGrantHistory(square.roomId);
}

async function checkGrantHistory(roomId) {
  await button("成员与权限").click();
  const history = page.getByRole("list", { name: "授权变更记录" });
  await page.getByText("授权变更记录", { exact: true }).click();
  await page.getByText("暂无授权变更记录").waitFor();
  await page.getByLabel("授权成员").selectOption("member");
  await page.getByLabel("授权目标").selectOption(JSON.stringify(["room", roomId]));
  await button("添加授权").click();
  await history.getByText("添加授权 · 成功").waitFor();
  const first = history.getByRole("listitem").first();
  assert.match(await first.innerText(), /操作人 admin · 成员 member/);
  assert.match(await first.innerText(), /房间 儿童房/);
  assert((await first.innerText()).includes(roomId));
  await button("撤销授权").click();
  await first.getByText("撤销授权 · 成功").waitFor();
  assert.deepEqual(await api("GET", "house/grants"), []);
  await api("DELETE", "grants/not-found", undefined, 404);
  await button("刷新记录").click();
  await first.getByText("撤销授权 · 失败").waitFor();
  assert.equal(await history.getByRole("listitem").count(), 3);
  await history.scrollIntoViewIfNeeded();
  await page.screenshot({ path: path.join(out, "A04-授权变更记录.png") });
  await button("退出登录").click();
  await button("普通成员").click();
  await button("登录").click();
  await button("家庭管家").waitFor();
  assert.equal(await page.getByText("授权变更记录", { exact: true }).count(), 0);
  assert.equal(await page.getByText("撤销授权 · 成功").count(), 0);
  await api("GET", "house/grant-history", undefined, 403);
  passed("A04 授权与撤销记录、失败后刷新、切换普通成员不可见", { roomId, records: 3 });
}

async function compareWithDemo(sample, map) {
  const demo = await browser.newPage({ viewport: page.viewportSize() });
  try {
    await demo.goto(new URL("../演示demo/demo.html?sample", import.meta.url).href);
    const source = await demo.evaluate(() => familySample(
      HabitatFurnitureArt.catalog, () => [{ key: "sample" }], () => true, () => ({}),
    ));
    function segments(walls) {
      const result = new Set();
      for (const { x1, x2, y1, y2 } of walls) {
        if (x1 === x2) for (let y = Math.min(y1, y2); y < Math.max(y1, y2); y++) result.add(`V:${x1},${y}`);
        if (y1 === y2) for (let x = Math.min(x1, x2); x < Math.max(x1, x2); x++) result.add(`H:${x},${y1}`);
      }
      return result;
    }
    const shiftedWalls = source.walls.map(({ a, b }) => ({ x1: a.x + 32, y1: a.y + 27, x2: b.x + 32, y2: b.y + 27 }));
    assert.deepEqual(segments(sample.walls), segments(shiftedWalls));
    for (const opening of source.openings) {
      const wall = source.walls.find((row) => row.id === opening.wallId);
      const actual = sample.openings.find((row) => row.id === opening.id);
      const actualWall = sample.walls.find((row) => row.id === actual.wallId);
      assert.equal(actual.type, opening.type);
      assert.equal(actual.width, opening.width);
      const direction = Math.atan2(wall.b.y - wall.a.y, wall.b.x - wall.a.x) + (opening.side < 0 ? Math.PI : 0);
      const actualDirection = Math.atan2(actualWall.y2 - actualWall.y1, actualWall.x2 - actualWall.x1)
        + (actual.side < 0 ? Math.PI : 0);
      assert(Math.abs(Math.cos(actualDirection - direction) - 1) < 1e-6);
      assert(Math.abs(actualWall.x1 + (actualWall.x2 - actualWall.x1) * actual.offset - (wall.a.x + (wall.b.x - wall.a.x) * opening.t + 32)) < 1e-6);
      assert(Math.abs(actualWall.y1 + (actualWall.y2 - actualWall.y1) * actual.offset - (wall.a.y + (wall.b.y - wall.a.y) * opening.t + 27)) < 1e-6);
    }
    for (const furnishing of source.furniture) {
      const itemId = sample.referenceSlots[furnishing.id];
      const actual = sample.placements.find((row) => row.itemId === itemId);
      assert(actual, "参考物品已落库：" + furnishing.id);
      const x = furnishing.x + 32;
      const y = furnishing.y + 27;
      assert.equal(actual.x, Math.round(x));
      assert.equal(actual.y, Math.round(y));
      assert.equal(actual.angle, furnishing.angle * 180 / Math.PI);
      if (furnishing.openingId) {
        const opening = sample.openings.find((row) => row.id === furnishing.openingId);
        if (opening.type === "door") {
          assert.equal(opening.lockItemId, itemId);
        } else {
          assert.equal(actual.openingId, furnishing.openingId);
          const position = await map.locator('[data-item="' + itemId + '"]').getAttribute("transform");
          const [renderedX, renderedY] = position.match(/-?\d+(?:\.\d+)?/g).map(Number);
          assert(Math.abs(renderedX - x) < 1e-6);
          assert(Math.abs(renderedY - y) < 1e-6);
        }
      }
    }
    await demo.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await demo.locator("#plan").screenshot({ path: path.join(out, "Demo家庭示例.png") });
  } finally {
    await demo.close();
  }
}

async function test() {
  await start();
  const metadata = await fetch(base + "/openapi.json");
  assert.ok(metadata.ok, "读取正式应用版本");
  const { info } = await metadata.json();
  const pkg = JSON.parse(await fs.readFile(path.join(root, "frontend/package.json"), "utf8"));
  const lock = JSON.parse(await fs.readFile(path.join(root, "frontend/package-lock.json"), "utf8"));
  assert.equal(info.version, pkg.version);
  assert.equal(lock.version, pkg.version);
  assert.equal(lock.packages[""].version, pkg.version);
  report.version = info.version;
  await openBrowser("chrome", { width: 1366, height: 768 });
  if (process.argv.includes("--house-editor")) {
    await login("管理员");
    await checkDemoPath();
    await checkHouseEditor();
    await checkReferencePlan();
    await checkLedgerNames();
    await checkSharedRoom();
    assert.deepEqual(errors, []);
    await capture("验收数据.json", report);
    console.log("验收材料", out);
    return;
  }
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
  await closeLedger();
  await ensureEditing();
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
  assert.equal(await inspector().getByRole("switch").count(), 1);
  assert.deepEqual(await inspector().getByLabel("运行模式示例").locator("option").allTextContents(), [
    "标准",
    "节能",
  ]);
  assert.equal(await inspector().getByText("尚无回报", { exact: true }).count(), 1);
  await button("关闭模板预览").click();
  const registry = (await api("GET", "catalog")).capabilities;
  const builtins = (await api("GET", "furniture-types")).items.filter(
    (t) => !t.typeId.startsWith("t-") && t.kind === "device",
  );
  for (const spec of builtins) {
    await preview(spec.name);
    assert.equal(await inspector().locator(".cap").count(), spec.capabilities.length);
    for (const cap of spec.capabilities) {
      const entry = inspector()
        .locator(".cap")
        .filter({ has: page.getByText(registry[cap.key].label, { exact: true }) });
      const text = await entry.innerText();
      assert(text.includes(cap.access === "read" ? "只读" : "可读写"));
      if (cap.valueType === "number") assert(text.includes(cap.min + " – " + cap.max + " " + cap.unit));
      if (cap.valueType === "enum") assert(text.includes(cap.options.join(" / ")));
    }
    assert.equal(
      await inspector()
        .locator("img")
        .first()
        .evaluate((img) => img.complete && img.naturalWidth > 0),
      true,
    );
    await button("关闭模板预览").click();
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
  await goLedger({ editing: true });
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
  await goLedger({ editing: true });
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
      if (lastHouse!=="home") { await switchHouse("home"); await button("我的家").click(); }
      lastHouse="home";
      await fits();
      await checkPicker("当前房屋", "0.42s");
      await preview("智能冰箱");
      await inspector().getByText("冷藏实测温度", { exact: true }).waitFor();
      await button("关闭模板预览").click();
      await goLedger();
      await countRows(3);
      await fits();
      await detail("测试设备甲");
      await dialog().getByText(target.deviceId, { exact: true }).waitFor();
      await button("关闭", dialog()).click();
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
  await checkPicker("当前房屋", "0s");
  await ensureEditing();
  await button("家具库").click();
  await button("智能电器").click();
  assert.equal(await button("智能电器").getAttribute("aria-pressed"), "true");
  await preview("智能冰箱");
  await button("登记物品", inspector()).click();
  const sheet = await dialog().boundingBox();
  assert(sheet && sheet.x >= 0 && sheet.x + sheet.width <= 390 && sheet.y + sheet.height <= 845);
  assert.equal(
    await dialog()
      .locator(".dialog-head")
      .evaluate((el) => getComputedStyle(el).backdropFilter),
    "none",
  );
  assert.equal(await button("关闭", dialog()).evaluate((el) => getComputedStyle(el).transitionDuration), "0s");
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
  await openBrowser("chrome", { width: 1366, height: 768 });
  await login("管理员");
  await checkDemoPath();
  await checkHouseEditor();
  await checkCanvasItem();
  await checkReferencePlan();
  await checkLedgerNames();
  await checkSharedRoom();
  await browser.close();
  browser = null;
  assert.deepEqual(errors, []);
  await capture("验收数据.json", report);
  console.log("验收材料", out);
}
async function fits() {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (await ledger().isVisible()) {
    const box = await ledger().boundingBox();
    assert(box && box.x >= 0 && box.y >= 0);
    return;
  }
  await page.locator("svg.plan-map").waitFor();
  for (const label of ["房屋户型", "物品台账"]) {
    const box = await button(label).boundingBox();
    assert(box && box.y >= 0 && box.y + box.height <= (await page.evaluate(() => innerHeight)));
  }
}
function stripCategory(item) {
  const { category, connected, ...rest } = item;
  return rest;
}
try {
  await test();
} finally {
  if (browser) await browser.close();
  await stop();
}
