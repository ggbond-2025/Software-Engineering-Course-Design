// Run after building the formal frontend. Only a new temporary house database is used.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as wait } from "node:timers/promises";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(new URL("../frontend/package.json", import.meta.url))("playwright-core");
const root = fileURLToPath(new URL("../", import.meta.url));
const folder = await mkdtemp(path.join(tmpdir(), "home-climate-"));
const env = { ...process.env, SMART_HOME_DB: path.join(folder, "test.sqlite3"), SMART_HOME_GATEWAY_CONFIG: folder };
const processes = [];
const evidence = process.env.SMART_HOME_TEST_EVIDENCE;
function launch(args) {
  const child = spawn(path.join(root, ".venv/Scripts/python.exe"), args, {
    cwd: root, env, windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
  });
  processes.push(child);
  return child;
}

async function waitFor(read) {
  for (let attempt = 0; attempt < 100; attempt++) {
    const value = await read();
    if (value) return value;
    await wait(120);
  }
  throw Error("等待正式页面或网关状态超时");
}

let browser;
try {
  const server = launch(["-m", "tests.live_server", "0"]);
  const base = "http://127.0.0.1:" + String((await once(server.stdout, "data"))[0]).trim();
  const socket = net.createServer();
  socket.listen(0, "127.0.0.1");
  await once(socket, "listening");
  const port = socket.address().port;
  await new Promise((done) => socket.close(done));
  const site = "http://127.0.0.1:" + port;
  launch(["-m", "gateway.simulator", "--port", String(port), "--backend", base, "--station", "climate-test"]);
  await waitFor(async () => {
    try {
      return (await (await fetch(site + "/status")).json()).connected;
    } catch {
      return false;
    }
  });
  browser = await chromium.launch({ channel: "chrome" });
  const context = await browser.newContext();
  const web = await context.newPage(), panel = await context.newPage();
  const member = await browser.newPage();
  const errors = [];
  for (const p of [web, panel, member]) {
    p.setDefaultTimeout(12000);
    p.on("pageerror", (error) => errors.push(error.message));
  }
  await panel.goto(site);
  assert.equal(await panel.getByText("显示测试工具", { exact: true }).count(), 0);
  await web.goto(base);
  await web.getByLabel("账号", { exact: true }).fill("admin");
  await web.getByLabel("密码", { exact: true }).fill("HomeAdmin123");
  await web.getByRole("button", { name: "登录", exact: true }).click();
  await web.getByRole("button", { name: "设置中心", exact: true }).click();
  await web.getByRole("button", { name: "网关管理", exact: true }).click();
  await member.goto(base);
  await member.getByRole("button", { name: "普通成员", exact: true }).click();
  await member.getByRole("button", { name: "登录", exact: true }).click();
  await member.getByRole("button", { name: "智能生活", exact: true }).click();
  await panel.getByRole("button", { name: "生成现场配对码" }).click();
  const code = await waitFor(() => panel.locator("code").textContent());
  await web.getByLabel("新网关现场码").fill(code);
  await web.getByRole("button", { name: "绑定替换网关" }).click();
  await web.getByText(/^0 台电器 · 网关尾号 /).waitFor();
  const ledger = await context.newPage();
  await ledger.goto(base);
  await ledger.getByRole("button", { name: "我的家", exact: true }).click();
  await ledger.getByRole("button", { name: "物品台账", exact: true }).click();
  const ledgerCount = ledger.locator(".section-label").filter({ hasText: "物品清单" });
  await waitFor(async () => (await ledgerCount.innerText()).trim().endsWith("0"));

  for (const type of ["lamp", "airConditioner", "smartLock", "riceCooker"]) {
    await panel.getByLabel("电器类型").selectOption(type);
    await panel.getByRole("button", { name: "添置电器" }).click();
  }
  const devices = await waitFor(async () => {
    const response = await web.request.get(base + "/api/devices");
    const rows = await response.json();
    return rows.length === 4 && rows;
  });
  await web.getByText(/^4 台电器 · 网关尾号 /).waitFor();
  await web.getByRole("button", { name: "接入设备", exact: true }).click();
  await waitFor(async () => (await ledgerCount.innerText()).trim().endsWith("4"));
  const deviceList = web.getByRole("group", { name: "选择设备" });
  const listRow = (device) => deviceList.getByRole("button").filter({
    has: web.getByText(device.name, { exact: true }),
  });
  assert.equal(await deviceList.getByRole("button").count(), 4);
  const walls = [
    { id: "kids-top", x1: 0, y1: 0, x2: 25, y2: 0 },
    { id: "kids-right", x1: 25, y1: 0, x2: 25, y2: 20 },
    { id: "kids-bottom", x1: 25, y1: 20, x2: 0, y2: 20 },
    { id: "kids-left", x1: 0, y1: 20, x2: 0, y2: 0 },
  ];
  const floor = await web.request.put(base + "/api/houses/home/layout", { data: {
    walls, roomOutlines: [{ roomId: "kids", wallIds: walls.map((wall) => wall.id) }],
  }});
  assert.ok(floor.ok(), await floor.text());
  // Place the registered devices before using them for scenes and environment rules.
  for (const device of devices) {
    await listRow(device).getByText("待核实 · 尚无回报", { exact: true }).waitFor();
    const response = await web.request.put(base + "/api/furniture/" + device.itemId, { data: {
      name: device.name, roomId: "kids", x: 4, y: 4, angle: 0, placed: true, enabled: true,
    }});
    assert.ok(response.ok(), await response.text());
    await panel.locator("#devices .device-row").filter({ hasText: device.childId })
      .getByRole("button", { name: "发送本次快照" }).click();
  }
  const lamp = devices.find((d) => d.capabilities.brightness);
  const ac = devices.find((d) => d.capabilities.acMode);
  const lock = devices.find((d) => d.capabilities.locked);
  const cooker = devices.find((d) => d.capabilities.riceMode);
  const sensor = panel.locator("#devices .device-row").filter({ hasText: lamp.childId });
  const aircon = panel.locator("#devices .device-row").filter({ hasText: ac.childId });
  await ledger.getByLabel("筛选房间").selectOption("kids");
  await waitFor(async () => (await ledgerCount.innerText()).trim().endsWith("4"));
  let requestsDuringReports = 0;
  ledger.on("request", (request) => {
    if (request.url().startsWith(base + "/api/furniture?")) requestsDuringReports++;
  });
  async function gatewayState() {
    return await (await panel.request.get(site + "/status")).json();
  }
  async function simulate(action, childId, values) {
    const response = await panel.request.post(site + "/action", { data: { action, childId, values } });
    assert.ok(response.ok(), await response.text());
  }
  function deviceField(card, label, value) {
    return card.locator("dl > div")
      .filter({ has: panel.getByText(label, { exact: true }) })
      .getByText(value, { exact: true });
  }
  for (let index = 0; index < 7; index++) await simulate("snapshot", lamp.childId);
  await wait(2100);
  assert.ok(requestsDuringReports <= 3, "高频回报期间的台账请求：" + requestsDuringReports);
  assert.equal(await ledger.getByLabel("筛选房间").inputValue(), "kids");
  assert.ok((await ledgerCount.innerText()).trim().endsWith("4"));
  await ledger.close();
  const logicalOnly = await web.request.post(base + "/api/furniture", { data: {
    name: "未接入验收灯", typeId: "lamp", roomId: "kids", x: 8, y: 8, placed: true,
  }});
  assert.ok(logicalOnly.ok(), await logicalOnly.text());
  assert.equal(await sensor.getByRole("button", { name: "现场温度采样" }).count(), 0);
  await sensor.getByRole("button", { name: "房间环境采样", exact: true }).click();
  const readRoom = panel.getByRole("dialog", { name: "房间环境采样" });
  await readRoom.getByLabel("室温（℃）").fill("32");
  await readRoom.getByLabel("室外温度（℃）").fill("35");
  await readRoom.getByLabel("相对湿度（%）").fill("75");
  await readRoom.getByRole("button", { name: "上报", exact: true }).click();
  await readRoom.waitFor({ state: "hidden" });
  assert.equal(await web.getByRole("button", { name: "新建场景", exact: true }).count(), 0);
  await web.getByRole("button", { name: "智能生活", exact: true }).click();
  await web.getByRole("button", { name: "新建场景", exact: true }).click();
  await web.getByLabel("场景名称").fill("灯光与夏季温控");
  assert.equal(await web.getByLabel("目标设备").locator("option").filter({ hasText: "未接入验收灯" }).count(), 0);
  await web.getByRole("group", { name: "动作 1" }).getByLabel("目标设备").selectOption(lamp.deviceId);
  await web.getByRole("button", { name: "添加动作" }).click();
  await web.getByRole("group", { name: "动作 2" }).getByLabel("目标设备").selectOption(ac.deviceId);
  await web.getByLabel("按房间温湿度调温").check();
  await web.getByLabel("季节").selectOption("summer");
  await web.getByText(/室外温度取自运行时的现场采样/).waitFor();
  assert.equal(await web.getByLabel("室外温度（℃）").count(), 0);
  const fixedTarget = web.getByLabel(/固定目标/);
  assert.equal(await fixedTarget.inputValue(), "");
  await fixedTarget.fill("27");
  const created = web.waitForResponse((response) => response.url() === base + "/api/scenes"
    && response.request().method() === "POST");
  await web.getByRole("button", { name: "保存场景" }).click();
  const definitionUrl = base + "/api/scenes/" + (await (await created).json()).id;
  const definition = await (await web.request.get(definitionUrl)).json();
  assert.deepEqual(definition.actions[1].climate, { season: "summer", fixedTarget: 27 });
  // 旧版本曾将室外温度写在动作内。重新编辑时应保留固定目标、提示并移除旧字段。
  definition.actions[1].climate.outdoor = 12;
  const legacy = await web.request.put(definitionUrl, { data: { name: definition.name, actions: definition.actions } });
  assert.ok(legacy.ok(), await legacy.text());
  await web.getByRole("button", { name: "编辑场景 灯光与夏季温控", exact: true }).click();
  await web.getByText(/旧场景中填写的室外温度已停用/).waitFor();
  assert.equal(await fixedTarget.inputValue(), "27");
  await fixedTarget.fill("");
  if (evidence) {
    await mkdir(evidence, { recursive: true });
    await web.getByText(/旧场景中填写的室外温度已停用/).scrollIntoViewIfNeeded();
    await web.screenshot({ path: path.join(evidence, "scene-outdoor-legacy.png"), animations: "disabled" });
  }
  await web.getByRole("button", { name: "保存场景" }).click();
  await web.getByRole("dialog", { name: "编辑场景" }).waitFor({ state: "hidden" });
  assert.deepEqual((await (await web.request.get(definitionUrl)).json()).actions[1].climate, { season: "summer" });
  assert.equal(await member.getByRole("button", { name: "编辑场景 灯光与夏季温控", exact: true }).count(), 0);
  await web.getByRole("button", { name: "灯光与夏季温控", exact: true }).click();
  await web.locator('.scene-card .spatial-dot').nth(1).waitFor();
  assert.deepEqual((await gatewayState()).children.map(d=>d.executions), [0,0,0,0]);
  assert.equal(await web.locator('.scene-card .spatial-list button').count(), 2);
  const run = web.getByRole("button", { name: "运行灯光与夏季温控" });
  await run.click();
  const decision = web.getByText(/已确认.*室内 32 ℃、室外 35 ℃、湿度 75%，制冷目标 26 ℃/);
  await decision.waitFor();
  if (evidence) await decision.locator("..").screenshot({ path: path.join(evidence, "scene-outdoor-actual.png") });
  await deviceField(aircon, "设定温度", "26 ℃").waitFor();
  const monitor = await context.newPage();
  await monitor.goto(base);
  await monitor.getByRole("button", { name: "我的家", exact: true }).click();
  await monitor.getByRole("button", { name: "设备接入", exact: true }).click();
  await monitor.getByRole("group", { name: "选择设备" }).getByRole("button")
    .filter({ has: monitor.getByText(ac.name, { exact: true }) }).getByText(/设定温度 26°C/).waitFor();
  await monitor.close();
  assert.deepEqual((await gatewayState()).children.map((d) => d.executions), [1, 1, 0, 0]);
  console.log("正式页面温控通过：现场 32 ℃ / 75%，室外 35 ℃，运行后灯与空调各执行一次，空调确认制冷 26 ℃。");

  await simulate("reject-next", ac.childId);
  await run.click();
  await web.locator('.spatial-detail').filter({hasText:/设备已收到命令并拒绝执行/}).waitFor();
  const rejected = (await gatewayState()).children.find((d) => d.childId === ac.childId);
  assert.equal(rejected.deliveries, 2);
  assert.equal(rejected.executions, 1);
  await simulate("silent-next", ac.childId);
  await run.click();
  await web.locator('.spatial-detail').filter({hasText:/超时未确认/}).waitFor();
  assert.equal((await gatewayState()).children.find((d) => d.childId === ac.childId).executions, 1);
  await web.getByRole("button", { name: "环境策略", exact: true }).click();
  await web.getByLabel("房间", { exact: true }).selectOption("kids");
  await web.getByText("75 %", { exact: true }).waitFor();
  assert.equal(await web.getByLabel("读数来源").locator("option").filter({ hasText: "未接入验收灯" }).count(), 0);
  await web.getByLabel("策略名称").fill("湿度触发关灯");
  await web.getByLabel("读数来源").selectOption(lamp.deviceId);
  await web.getByLabel("触发条件").selectOption("humidity");
  await web.getByLabel("触发阈值").fill("70");
  await web.getByLabel("执行动作").selectOption("off");
  await web.getByLabel("目标设备").selectOption(lamp.deviceId);
  await web.getByRole("button", { name: "保存环境策略" }).click();
  await web.getByText("已保存环境策略", { exact: true }).waitFor();
  await simulate("sample", lamp.childId, { temperature: 32, humidity: 75 });
  await deviceField(sensor, "电源", "关闭").waitFor();
  await web.getByRole("button", { name: "停止自动触发" }).click();
  await web.getByText("已停止自动触发", { exact: true }).waitFor();
  const policies = await (await web.request.get(base + "/api/house/rooms/kids/environment")).json();
  assert.deepEqual(policies.policies, []);

  const threshold = "高于 28℃ 才开灯";
  const actions = [{ deviceId: lamp.deviceId, values: { power: true } }];
  const trigger = { deviceId: lamp.deviceId, metric: "temperature", above: 28 };
  const reply = await web.request.post(base + "/api/scenes", { data: { name: threshold, actions, trigger } });
  assert.ok(reply.ok());
  const sceneId = (await reply.json()).id;
  const childState = async () => (await gatewayState()).children.find((d) => d.childId === lamp.childId);
  const before = await childState();
  const findThreshold = () => web.locator("article.scene-card").filter({ has: web.getByRole("button", { name: "运行" + threshold }) });
  await web.getByRole("button", { name: "我的场景", exact: true }).click();
  const resultsByTemperature = [];
  for (const value of [22, 28, 29]) {
    if (value === 29) await web.request.delete(base + "/api/scenes/" + sceneId + "/trigger");
    await simulate("sample", lamp.childId, { temperature: value });
    if (value === 29) {
      const edit = await web.request.put(base + "/api/scenes/" + sceneId, { data: { name: threshold, actions, trigger } });
      assert.ok(edit.ok());
    }
    await findThreshold().getByRole("button", { name: "运行" + threshold }).click();
    const expected = value > 28 ? "全部成功" : "预检拒绝";
    await findThreshold().getByText(expected, { exact: true }).waitFor();
    const current = await childState();
    const deliveries = current.deliveries - before.deliveries;
    const executions = current.executions - before.executions;
    assert.equal(deliveries, value > 28 ? 1 : 0);
    assert.equal(executions, deliveries);
    resultsByTemperature.push({ value, expected, deliveries, executions });
    if (evidence) {
      await mkdir(evidence, { recursive: true });
      await web.screenshot({ path: path.join(evidence, "scene-" + value + ".png") });
    }
  }
  async function grant(kind, target) {
    const response = await web.request.post(base + "/api/grants", { data: { username: "member", kind, target } });
    assert.ok(response.ok(), await response.text());
    return (await response.json()).id;
  }
  const memberRun = member.getByRole("button", { name: "运行" + threshold, exact: true });
  assert.equal(await memberRun.count(), 0);
  const deviceRight = await grant("device", lamp.deviceId);

  await web.getByRole("button", { name: "成员授权", exact: true }).click();
  await web.getByLabel("授权成员").selectOption("member");
  await web.getByLabel("授权目标").selectOption(JSON.stringify(["scene", sceneId]));
  const [grantResponse] = await Promise.all([
    web.waitForResponse((response) => response.url() === base + "/api/grants" && response.request().method() === "POST"),
    web.getByRole("button", { name: "添加授权", exact: true }).click(),
  ]);
  assert.ok(grantResponse.ok(), await grantResponse.text());
  const sceneRight = (await grantResponse.json()).id;
  const grantNotice = web.getByRole("status").filter({ hasText: "已将场景「" + threshold + "」分配给 member，授权已生效。" });
  await grantNotice.waitFor();
  if (evidence) await web.screenshot({ path: path.join(evidence, "scene-assignment-confirmed.png") });
  await memberRun.waitFor();
  assert.equal((await web.request.delete(base + "/api/grants/" + deviceRight)).status(), 204);
  const oldPageCount = (await childState()).deliveries;
  await memberRun.click();
  await member.getByText("预检拒绝", { exact: true }).waitFor();
  assert.equal((await childState()).deliveries, oldPageCount);
  assert.equal((await web.request.delete(base + "/api/grants/" + sceneRight)).status(), 204);
  await memberRun.waitFor({ state: "detached" });
  assert.equal((await member.request.post(base + "/api/scenes/" + sceneId + "/runs", { data: {} })).status(), 403);
  assert.equal((await childState()).deliveries, oldPageCount);
  await web.reload();
  await web.getByRole("button", { name: "智能生活", exact: true }).click();
  await findThreshold().getByRole("button", { name: "运行历史 " + threshold }).click();
  await findThreshold().getByRole("button", { name: /全部成功/ }).click();
  await findThreshold().getByText(/首次结果：全部成功/).waitFor();
  // 模拟器正常执行时总是达到目标。仅这两项界面断言用模拟回执，不计入网关实测。
  const mismatch = {
    id: "mismatch-action", status: "mismatch", name: lamp.name, confirmedAt: Date.now() / 1000,
    values: { brightness: 90 }, confirmedValues: { brightness: 80 }, reason: "设备回报与请求值不一致",
  };
  await web.route(base + "/api/scenes/" + sceneId + "/runs", (route) => {
    if (route.request().method() !== "POST") return route.continue();
    return route.fulfill({ json: { id: "mismatch-view" } });
  });
  await web.route(base + "/api/scene-runs/mismatch-view", (route) => route.fulfill({ json: {
    status: "incomplete", username: "admin", source: "manual", created: mismatch.confirmedAt, actions: [mismatch],
  } }));
  await findThreshold().getByRole("button", { name: "运行" + threshold }).click();
  await findThreshold().getByText(/未达到目标.*目标 亮度 90%.*实际.*亮度 80%/).waitFor();
  await findThreshold().getByText("全部未完成", { exact: true }).waitFor();
  if (evidence) await findThreshold().screenshot({ path: path.join(evidence, "scene-mismatch-mock.png") });
  await web.unroute(base + "/api/scenes/" + sceneId + "/runs");
  await web.unroute(base + "/api/scene-runs/mismatch-view");
  await web.getByRole("button", { name: "环境策略", exact: true }).click();
  await web.getByLabel("房间", { exact: true }).selectOption("kids");
  const teamRule = web.getByRole("group", { name: "低光补光" });
  await teamRule.getByRole("checkbox", { name: lamp.name, exact: true }).check();
  await web.getByLabel("手动接管（秒）").fill("0");
  await web.getByRole("button", { name: "保存房间规则" }).click();
  await web.getByText("已保存房间规则", { exact: true }).waitFor();
  await sensor.getByRole("button", { name: "房间环境采样", exact: true }).click();
  await readRoom.getByLabel("照度（lx）").fill("25");
  await readRoom.getByLabel("房间占用").selectOption("present");
  await readRoom.getByRole("button", { name: "上报", exact: true }).click();
  await readRoom.waitFor({ state: "hidden" });
  await waitFor(async () => (await childState()).values.brightness === 80);
  await web.getByText("25 lx", { exact: true }).waitFor();
  if (evidence) await web.screenshot({ path: path.join(evidence, "a05-room-browser.png"), fullPage: true });
  await teamRule.getByRole("checkbox", { name: lamp.name, exact: true }).uncheck();
  await web.getByRole("button", { name: "保存房间规则" }).click();
  await web.getByText("已保存房间规则", { exact: true }).waitFor();
  await web.getByRole("button", { name: "我的家", exact: true }).click();
  await web.getByRole("button", { name: "设备接入", exact: true }).click();
  const device = web.getByRole("group", { name: "选择设备" }).getByRole("button", { name: new RegExp(lamp.name) });
  await device.click();
  const panelControl = web.locator(".control");
  for (const brightness of [30, 60, 80]) {
    await panelControl.getByRole("spinbutton", { name: "亮度", exact: true }).fill(String(brightness));
    await panelControl.getByRole("button", { name: "设置亮度", exact: true }).click();
    await waitFor(async () => (await childState()).values.brightness === brightness);
    await listRow(lamp).getByText(new RegExp("亮度 " + brightness + "%")).waitFor();
  }
  await panelControl.getByRole("button", { name: "查看状态历史" }).click();
  const chart = panelControl.getByRole("img", { name: "亮度历史曲线" });
  await chart.waitFor();
  assert.deepEqual((await chart.locator("circle title").allTextContents()).slice(-3).map((label) => label.split(" · ")[1]), ["30%", "60%", "80%"]);
  const logs = panelControl.getByRole("list", { name: "状态回报记录" }).getByRole("listitem");
  const latest = logs.first();
  await latest.filter({ hasText: /命令回报.*亮度 80%.*版本 \d+.*发起账号 admin.*手动控制/ }).waitFor();
  assert((await latest.innerText()).includes("版本 " + (await childState()).seq));
  await logs.filter({ hasText: /命令回报.*发起账号 admin.*手动场景/ }).first().waitFor();
  await logs.filter({ hasText: /命令回报.*发起账号 admin.*环境策略/ }).first().waitFor();
  if (evidence) {
    await writeFile(path.join(evidence, "scene-threshold.json"), JSON.stringify(resultsByTemperature, null, 2) + "\n");
    await web.screenshot({ path: path.join(evidence, "device-brightness-history.png"), fullPage: true });
  }
  console.log("正式双页四台清单同步、成员场景授权同步、22/28/29 ℃ 对应 0/0/1 条下发、刷新回查与 30/60/80% 亮度历史通过。");

  const commandsUrl = base + "/api/devices/" + lamp.deviceId + "/commands";
  await web.route(commandsUrl, (route) => route.fulfill({ json: mismatch }), { times: 1 });
  await panelControl.getByRole("spinbutton", { name: "亮度", exact: true }).fill("90");
  await panelControl.getByRole("button", { name: "设置亮度", exact: true }).click();
  const feedback = panelControl.getByRole("status").filter({ hasText: /未达到目标.*亮度目标 90%，实际 80%/ });
  await feedback.waitFor();
  if (evidence) await feedback.screenshot({ path: path.join(evidence, "control-mismatch-mock.png") });
  console.log("模拟回执界面通过，场景与直控均显示未达目标的请求值和实际值。");

  await web.getByRole("button", { name: "问管家", exact: true }).click();
  await web.getByLabel("管家目标").selectOption(lamp.deviceId);
  await web.getByLabel("管家指令").fill("查询亮度");
  await web.getByRole("button", { name: "执行指令" }).click();
  await web.getByText(/亮度 80%.*最后确认/).waitFor();
  await web.getByLabel("管家指令").fill("再暗一点");
  await web.getByRole("button", { name: "执行指令" }).click();
  await waitFor(async () => (await childState()).values.brightness === 70);
  await web.getByRole("button", { name: "开始新对话" }).click();
  await web.getByRole("button", { name: "执行指令" }).click();
  await web.getByText("请先选择要查询或调节的设备。").waitFor();

  await web.getByRole('dialog').getByRole('button',{name:'关闭',exact:true}).click();
  await web.getByRole("button", { name: "家庭守护", exact: true }).click();
  await web.getByRole("button", { name: "守护规则", exact: true }).click();
  await web.getByText("巡检目标", { exact: true }).click();
  await web.getByLabel("入户门锁").selectOption(lock.deviceId);
  await web.getByRole("group", { name: "关注的设备" }).getByRole("checkbox", { name: cooker.name }).check();
  const guardSaved = web.waitForResponse((response) => response.url().endsWith("/api/guard/config")
    && response.request().method() === "PUT");
  await web.getByRole("button", { name: "保存巡检目标" }).click();
  const guardSetup = await guardSaved;
  assert.ok(guardSetup.ok(), await guardSetup.text());
  const guardLock = web.getByLabel("入户门锁");
  for (const placed of [false, true]) {
    const moved = await web.request.put(base + "/api/furniture/" + lock.itemId, { data: {
      name: lock.name, roomId: "kids", x: 4, y: 4, angle: 0, placed, enabled: true,
    }});
    assert.ok(moved.ok(), await moved.text());
    const unavailable = web.getByRole("button", { name: "移除门锁", exact: true });
    await unavailable.waitFor({ state: placed ? "hidden" : "visible" });
    assert.equal(await guardLock.inputValue(), placed ? lock.deviceId : "");
  }
  if (evidence) await web.screenshot({ path: path.join(evidence, "guardian-settings.png") });

  await web.getByRole("button", { name: "当前守护", exact: true }).click();
  const cookerCard = panel.locator(".device-row").filter({ hasText: cooker.childId });
  await cookerCard.getByRole("button", { name: "现场操作", exact: true }).click();
  const physical = panel.getByRole("dialog", { name: "现场操作" });
  await physical.getByLabel("电饭煲状态").selectOption("煮饭");
  await physical.getByRole("button", { name: "上报", exact: true }).click();
  await physical.waitFor({ state: "hidden" });
  for (const page of [web, member]) {
    await page.getByRole("button", { name: "家庭守护", exact: true }).click();
    await page.getByRole("button", { name: "标记我离家" }).click();
  }
  await member.getByRole("button", { name: "确认家中无人", exact: true }).click();
  await member.getByRole("button", { name: "确认并巡检", exact: true }).click();
  await web.getByRole("button", { name: "巡检与提醒", exact: true }).click();
  await web.getByRole("heading", { name: new RegExp("需要处理.*" + lock.name) }).waitFor();
  await web.getByRole("heading", { name: new RegExp("建议确认.*" + cooker.name) }).waitFor();
  await web.getByRole("button", { name: "锁门", exact: true }).click();
  await web.getByText(/已解决 ·/).waitFor();
  if (evidence) await web.screenshot({ path: path.join(evidence, "a06-guard-browser.png"), fullPage: true });
  console.log("正式 A06 浏览器通过：查询、追问、重开对话，现场煮饭、最后一位成员确认、入户锁回执核实。");
  await web.getByRole("button", { name: "我的家", exact: true }).click();
  await web.getByRole("button", { name: "设备接入", exact: true }).click();
  await panel.getByLabel("电器类型").selectOption("fridge");
  await panel.getByRole("button", { name: "添置电器", exact: true }).click();
  const fridge = await waitFor(async () => {
    const rows = await (await web.request.get(base + "/api/devices")).json();
    return rows.find((row) => row.icon === "fridge");
  });
  const fridgeCard = panel.locator(".device-row").filter({ hasText: fridge.childId });
  await fridgeCard.getByRole("button", { name: "发送本次快照", exact: true }).click();
  for (const [fridgeReading, freezerReading] of [[3, -17], [5, -21]]) {
    await simulate("physical", fridge.childId, { fridgeReading, freezerReading });
  }
  await web.getByRole("group", { name: "选择设备" }).getByRole("button", { name: new RegExp(fridge.name) }).click();
  await panelControl.getByRole("button", { name: "查看状态历史" }).click();
  for (const [label, values] of [["冷藏实测温度", ["3°C", "5°C"]], ["冷冻实测温度", ["-17°C", "-21°C"]]]) {
    const curve = panelControl.getByRole("img", { name: label + "历史曲线" });
    await curve.waitFor();
    assert.deepEqual((await curve.locator("circle title").allTextContents()).slice(-2).map((point) => point.split(" · ")[1]), values);
    await panelControl.getByText("查看" + label + "曲线数据").focus();
    await web.keyboard.press("Enter");
    await panelControl.locator("figure details[open] li").getByText(new RegExp("· " + values[1] + "$")).first().waitFor();
  }
  if (evidence) await web.screenshot({ path: path.join(evidence, "fridge-two-history-channels.png"), fullPage: true });

  const remove = sensor.getByRole("button", { name: "删除设备" });
  const confirmation = panel.getByRole("dialog", { name: "删除现场设备" });
  await remove.click();
  await confirmation.getByRole("button", { name: "取消", exact: true }).click();
  await confirmation.waitFor({ state: "hidden" });
  assert.equal((await gatewayState()).children.length, 5);
  await remove.click();
  await confirmation.getByRole("button", { name: "确认删除", exact: true }).click();
  await sensor.waitFor({ state: "detached" });
  await aircon.waitFor({ state: "visible" });
  await panel.reload();
  await aircon.waitFor({ state: "visible" });
  assert.equal(await sensor.count(), 0);
  const remaining = await waitFor(async () => {
    const rows = await (await web.request.get(base + "/api/devices")).json();
    return rows.some((d) => d.deviceId === lamp.deviceId && !d.online && !d.ready) && rows;
  });
  assert.equal(remaining.find((d) => d.deviceId === ac.deviceId).ready, true);
  assert.equal(remaining.find((d) => d.deviceId === lamp.deviceId).roomId, "kids");
  await device.getByText(/离线.*最后确认开/).waitFor();
  const command = await web.request.post(base + "/api/devices/" + lamp.deviceId + "/commands", {
    data: { requestId: "removed-light", values: { power: true } },
  });
  assert.equal(command.status(), 409);
  const history = await (await web.request.get(base + "/api/devices/" + lamp.deviceId + "/state-logs")).json();
  assert.ok(history.some((row) => row.values.power === false));
  assert.deepEqual(errors, []);
  console.log("正式场景和现场页通过：设备明确拒绝、超时未确认分别显示，未增加空调实际执行次数。");
  console.log("房间环境策略通过：显示最新湿度，保存触发条件，现场采样执行关灯，并停止自动触发。");
  console.log("网关现场面板通过：移除测试入口，取消删除保留设备，确认后只移除选中灯，应用保留台账和历史并拒绝控制该灯。");
} finally {
  if (browser) await browser.close();
  for (const child of processes.reverse()) {
    if (child.exitCode === null && child.signalCode === null) {
      const closed = once(child, "exit");
      child.kill();
      await closed;
    }
  }
  await rm(folder, { recursive: true, force: true });
}
