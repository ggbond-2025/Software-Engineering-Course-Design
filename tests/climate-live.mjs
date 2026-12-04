// Run after building the formal frontend. Only a new temporary house database is used.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtemp, rm } from "node:fs/promises";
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
  const errors = [];
  for (const p of [web, panel]) {
    p.setDefaultTimeout(12000);
    p.on("pageerror", (error) => errors.push(error.message));
  }
  await panel.goto(site);
  await web.goto(base);
  await web.getByLabel("账号", { exact: true }).fill("admin");
  await web.getByLabel("密码", { exact: true }).fill("HomeAdmin123");
  await web.getByRole("button", { name: "登录", exact: true }).click();
  await web.getByRole("button", { name: "设备与网关", exact: true }).click();
  await panel.getByRole("button", { name: "生成现场配对码" }).click();
  const code = await waitFor(() => panel.locator("code").textContent());
  await web.getByLabel("新网关现场码").fill(code);
  await web.getByRole("button", { name: "绑定替换网关" }).click();
  await web.getByText("0 台电器", { exact: true }).waitFor();

  for (const type of ["lamp", "airConditioner"]) {
    await panel.getByLabel("电器类型").selectOption(type);
    await panel.getByRole("button", { name: "添置电器" }).click();
  }
  const devices = await waitFor(async () => {
    const response = await web.request.get(base + "/api/devices");
    const rows = await response.json();
    return rows.length === 2 && rows;
  });
  // Both registered devices belong to the same room before taking an environmental sample.
  for (const device of devices) {
    const response = await web.request.put(base + "/api/furniture/" + device.itemId, { data: {
      name: device.name, roomId: "kids", x: 0, y: 0, angle: 0, placed: false, enabled: true,
    }});
    assert.ok(response.ok(), await response.text());
    await panel.locator("section").filter({ hasText: device.childId })
      .getByRole("button", { name: "发送本次快照" }).click();
  }
  const lamp = devices.find((d) => d.capabilities.brightness);
  const ac = devices.find((d) => d.capabilities.acMode);
  const sensor = panel.locator("section").filter({ hasText: lamp.childId });
  const aircon = panel.locator("section").filter({ hasText: ac.childId });
  await panel.getByLabel("室温（℃）").fill("32");
  await panel.getByLabel("相对湿度（%）").fill("75");
  await sensor.getByRole("button", { name: "现场温度采样" }).click();
  await web.getByLabel("场景名称").fill("灯光与夏季温控");
  await web.getByLabel("首项设备").selectOption(lamp.deviceId);
  await web.getByLabel("附加温控设备").selectOption(ac.deviceId);
  await web.getByLabel("季节").selectOption("summer");
  await web.getByLabel("室外温度（℃）").fill("35");
  await web.getByRole("button", { name: "保存场景" }).click();
  const run = web.getByRole("button", { name: "运行灯光与夏季温控" });
  await run.click();
  const decision = web.getByText(/已确认.*室内 32 ℃、室外 35 ℃、湿度 75%，制冷目标 26 ℃/);
  await decision.waitFor();
  await aircon.getByText(/"roomTemperature":26/).waitFor();
  await aircon.getByText(/实际执行 1 次/).waitFor();
  await sensor.getByText(/实际执行 1 次/).waitFor();
  console.log("正式页面温控通过：现场 32 ℃ / 75%，室外 35 ℃，运行后灯与空调各执行一次，空调确认制冷 26 ℃。");

  await aircon.getByRole("button", {name: "拒绝下一条命令"}).click();
  await run.click();
  await web.getByText(/设备已收到命令并拒绝执行/).waitFor();
  await aircon.getByText(/收到下发 2 次 · 实际执行 1 次/).waitFor();
  await aircon.getByRole("button", {name: "下一条无应答"}).click();
  await run.click();
  await web.getByText(/超时未确认/).waitFor();
  await aircon.getByText(/实际执行 1 次/).waitFor();
  assert.deepEqual(errors, []);
  console.log("正式场景和现场页通过：设备明确拒绝、超时未确认分别显示，未增加空调实际执行次数。");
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
