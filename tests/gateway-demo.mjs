import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
const { chromium } = createRequire(
  new URL("../frontend/package.json", import.meta.url),
)("playwright-core");
const directory = new URL("../演示demo/", import.meta.url);
const server = createServer(async (req, res) => {
  try {
    const name = decodeURIComponent(
      new URL(req.url, "http://localhost").pathname.slice(1),
    );
    if (!/^[\w.-]+$/.test(name)) throw Error();
    res.setHeader(
      "Content-Type",
      name.endsWith(".js")
        ? "application/javascript"
        : name.endsWith(".css") ? "text/css; charset=utf-8" : "text/html; charset=utf-8",
    );
    res.end(await readFile(new URL(name, directory)));
  } catch {
    res.writeHead(404);
    res.end();
  }
});
await new Promise((done) => server.listen(0, "127.0.0.1", done));
const url = "http://127.0.0.1:" + server.address().port + "/gateway.html";
const browser = await chromium.launch({
  channel: "chrome",
  args: [
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
  ],
});
try {
  const ctx = await browser.newContext(),
    errors = [];
  async function page(suffix = "") {
    const p = await ctx.newPage();
    p.setDefaultTimeout(15000);
    p.on("pageerror", (e) => errors.push(e.message));
    await p.goto(url + suffix);
    return p;
  }
  async function openAccount(from) {
    const [popup] = await Promise.all([
      from.waitForEvent("popup"),
      from.getByRole("link", { name: "另开账号 ↗" }).click(),
    ]);
    popup.setDefaultTimeout(15000);
    popup.on("pageerror", (e) => errors.push(e.message));
    return popup;
  }
  const site = await page("?site");
  await site.getByText("启动空网关").click();
  const a = await openAccount(site),
    b = await openAccount(site),
    c = await openAccount(site);
  for (const [p, n] of [
    [a, "甲"],
    [b, "乙"],
    [c, "丙"],
  ]) {
    await p.getByLabel("账号", { exact: true }).fill(n);
    await p.getByLabel("密码", { exact: true }).fill("验收口令");
    await p.getByText("注册", { exact: true }).click();
    await p.getByText("尚未加入房屋").waitFor();
  }
  async function claim(p, name, code) {
    await p.getByLabel("房屋名称").fill(name);
    await p.getByLabel("现场配对码").fill(code);
    await p.getByText("首绑并建屋").click();
    await p.getByRole("heading", { name, exact: true }).waitFor();
  }
  await claim(a, "甲屋", await site.locator("code").first().innerText());
  await a.getByText("管理员 · 0 台电器", { exact: true }).waitFor();
  async function invite(p, name) {
    await a.getByLabel("受邀账号").fill(name);
    await a.getByText("发送邀请").click();
    await p.getByText("接受邀请").click();
    await p.getByText("普通成员 · 0 台电器", { exact: true }).waitFor();
  }
  await invite(b, "乙");
  await invite(c, "丙");
  await site.getByText("启动空网关").click();
  await claim(c, "丙屋", await site.locator("code").nth(1).innerText());
  await c
    .locator("section")
    .filter({ has: c.getByRole("heading", { name: "甲屋" }) })
    .getByText("普通成员 · 0 台电器", { exact: true })
    .waitFor();
  await a
    .locator(".member")
    .filter({ hasText: "乙" })
    .getByText("升为管理员")
    .click();
  await b
    .locator(".member")
    .filter({ hasText: "丙" })
    .getByText("升为管理员")
    .click();
  await c
    .locator("section")
    .filter({ has: c.getByRole("heading", { name: "甲屋" }) })
    .getByText("管理员 · 0 台电器", { exact: true })
    .waitFor();
  const old = await openAccount(a);
  await old.getByLabel("账号", { exact: true }).fill("丙");
  await old.getByLabel("密码", { exact: true }).fill("验收口令");
  await old.getByText("登录", { exact: true }).click();
  await old.locator("#activeUser:disabled").waitFor();
  await old.locator("#houseSelect .choice-trigger").click();
  await old
    .locator("#houseSelect .choice-option")
    .filter({ hasText: "甲屋" })
    .click();
  await old.locator("#activeUser:disabled").waitFor();
  await a
    .locator(".member")
    .filter({ hasText: "丙" })
    .getByText("移除成员")
    .click();
  await old.waitForURL(url);
  assert.equal(await old.getByRole("heading", { name: "甲屋" }).count(), 0);
  await c
    .locator(".member")
    .filter({ hasText: "丙" })
    .getByText("降为成员")
    .click();
  await c.getByText("至少保留一名管理员").waitFor();
  const site1 = site.locator("section").first();
  await a.locator("section[data-house]").first().getByRole("link", { name: "设备与网关" }).click();
  await a.getByRole("heading", { name: "设备与网关", exact: true }).waitFor();
  const home = a.locator("[data-equipment]");
  await site1.getByText("添置吸顶灯").click();
  await site1.getByText(/吸顶灯 1 · 关/).waitFor();
  await site1.getByText("添置吸顶灯").click();
  await site1.getByText(/吸顶灯 2 · 关/).waitFor();
  await home.getByText("同步清单").click();
  await home.locator(".logical").nth(1).waitFor().catch(async (failure) => {
    throw new Error(failure.message + "\n" + await a.locator("main").innerText());
  });
  await home.getByText("同步清单").click();
  assert.equal(await home.locator(".logical").count(), 2);
  const one = home.locator(".logical").first(),
    two = home.locator(".logical").nth(1);
  await one.getByText("切换开关").click();
  await a.getByText("待核实，未向设备下发").waitFor();
  await site1.getByText("发送本次快照").nth(0).click();
  await site1.getByText("发送本次快照").nth(1).click();
  await one.getByText("切换开关").click();
  await site1.getByText(/吸顶灯 1 · 开 · 下发 1 次/).waitFor();
  assert.match(await two.innerText(), /已核实 · 关/);
  await site1.getByText("现场开关").nth(1).click();
  await two.filter({ hasText: "已核实 · 开" }).waitFor();
  const plan = await openAccount(a);
  plan.setDefaultTimeout(10000);
  await plan.getByLabel("账号", { exact: true }).fill("甲");
  await plan.getByLabel("密码", { exact: true }).fill("验收口令");
  await plan.getByText("登录", { exact: true }).click();
  await plan.locator("#activeUser:disabled").waitFor();
  await plan
    .locator("#memberDeviceList")
    .getByText(/已开启/)
    .first()
    .waitFor();
  await site1.getByText("断开网关").click();
  await site1.getByText("重新连接").click();
  await one.getByText("切换开关").click();
  await a.getByText("待核实，未向设备下发").waitFor();
  await site1.getByText(/吸顶灯 1 · 开 · 下发 1 次/).waitFor();
  await site1.getByText("发送本次快照").first().click();
  await one.filter({ hasText: "已核实" }).waitFor();
  await site.getByText("启动空网关").click();
  const replacement = site.locator("section").last();
  await site1.getByText("发送本次快照").nth(1).click();
  await site1.getByText("发送温度采样").nth(1).click();
  await plan.bringToFront();
  await plan.locator("#viewMode").click();
  await plan.locator('[data-step="scenes"]').click();
  await plan.locator('[data-action="new-scene"]').click();
  await plan.locator("#sceneName").fill("换机前的两项");
  for (let n = 0; n < 2; n++) {
    await plan.locator("#sceneDevice").selectOption({ index: 1 });
    await plan.locator('[data-param="power"]').nth(n).check();
  }
  await plan.locator("[data-delay]").nth(1).fill("18");
  await plan.locator("[data-delay]").nth(1).press("Tab");
  await plan.locator('[data-action="save-scene"]').click();
  await plan.locator('[data-step="environment"]').click();
  await plan.locator('[data-action="upgrade-v2"]').click();
  await plan.locator("#viewMode").click();
  await plan.locator("#sceneTab").click();
  await plan.getByRole("button", { name: "运行换机前的两项" }).click();
  await site1.getByText(/吸顶灯 1 · 开 · 下发 2 次/).waitFor();
  await replacement.getByText("添置吸顶灯").click();
  await home
    .getByLabel("新网关现场码")
    .fill(await replacement.locator("code").innerText());
  await home.getByText("绑定替换网关").click();
  await home
    .getByLabel("指认台账")
    .waitFor()
    .catch(async (e) => {
      throw Error(e.message + " " + (await a.locator("main").innerText()));
    });
  assert.equal(await home.getByLabel("指认台账").inputValue(), "");
  await home.getByLabel("指认台账").selectOption({ index: 2 });
  await home.getByText("确认指认").click();
  await home.locator(".logical").filter({ hasText: "待核实" }).waitFor();
  await replacement.getByText("发送本次快照").click();
  await home.locator(".logical").filter({ hasText: "已核实 · 关" }).waitFor();
  await site1.getByText("现场开关").first().click();
  assert.match(await home.locator(".logical").innerText(), /已核实 · 关/);
  await site1.getByText("补送旧采样").nth(1).click();
  await site.getByText("旧连接采样已忽略").waitFor();
  await plan.bringToFront();
  const readRun = () => {
    const h = new URL(location.href).searchParams.get("house");
    return JSON.parse(
      localStorage.getItem(DemoRun.key("habitat-demo-261124-v1-" + h)),
    ).plan.runs.at(-1);
  };
  await plan.waitForFunction(
    () => {
      const h = new URL(location.href).searchParams.get("house");
      return (
        JSON.parse(
          localStorage.getItem(DemoRun.key("habitat-demo-261124-v1-" + h)),
        ).plan.runs.at(-1)?.status === "partial"
      );
    },
    {},
    { timeout: 32000 },
  );
  assert.deepEqual(
    (await plan.evaluate(readRun)).rows.map((r) => r.status),
    ["ok", "denied"],
  );
  assert.match(await replacement.innerText(), /下发 0 次/);
  await a.getByRole("link", { name: "家庭账户", exact: true }).click();
  await a
    .locator(".member")
    .filter({ hasText: "乙" })
    .getByText("降为成员")
    .click();
  await a.locator(".member").filter({ hasText: "乙 · 普通成员" }).waitFor();
  await a.locator("section[data-house]").first().getByRole("link", { name: "设备与网关" }).click();
  await home.getByText("解绑网关", { exact: true }).click();
  await plan.locator("#viewMode").click();
  await plan.locator('[data-step="environment"]').click();
  await plan.locator("#versionOptions summary").click();
  await plan.locator('[data-action="restore-v1"]').click();
  await plan.getByRole("button", { name: "恢复备份", exact: true }).click();
  await home.getByText("已解绑", { exact: true }).waitFor();
  await a.getByRole("link", { name: "家庭账户", exact: true }).click();
  assert.equal(await a.locator(".member").count(), 2);
  assert.match(
    await a.locator(".member").filter({ hasText: "乙" }).innerText(),
    /普通成员/,
  );
  console.log(
    "F5/E1/E4 Demo 通过：首项成功，延时项拒绝，新灯零下发，旧读数忽略，旧备份保留降级及解绑。",
  );
  console.log(
    "F4 Demo 通过：两灯独立、重复同步、现场回报、重连零下发、换机指认原台账及旧现场隔离。",
  );
  const previousCount = await site.locator("section").count();
  await site.getByText("启动空网关").click();
  await site.waitForFunction(
    (count) => document.querySelectorAll("section").length === count + 1,
    previousCount,
  );
  const fresh = site.locator("section").last();
  const code = await fresh.locator("code").innerText();
  for (const p of [a, b]) {
    await p.getByLabel("房屋名称").fill("并发首绑演示");
    await p.getByLabel("现场配对码").fill(code);
  }
  await Promise.all(
    [a, b].map((p) => p.getByText("首绑并建屋").click({ force: true })),
  );
  await a
    .waitForFunction(
      () => GatewayAccess.read().houses.some((h) => h.name === "并发首绑演示"),
      null,
      { timeout: 6000 },
    )
    .catch(async (e) => {
      throw Error(
        e.message +
          " " +
          (await a.locator("#msg").innerText()) +
          " / " +
          (await b.locator("#msg").innerText()),
      );
    });
  const won = await a.evaluate(() =>
    GatewayAccess.read().houses.filter((h) => h.name === "并发首绑演示"),
  );
  assert.equal(won.length, 1);
  assert.equal(Object.keys(won[0].members).length, 1);
  const winner =
    (await a.evaluate(() => GatewayAccess.user())) === won[0].creator ? a : b;
  const repeated = await winner.evaluate(
    async (info) =>
      GatewayAccess.edit(
        (d) => claim(d, "consumed", info.name, info.requestId).id,
      ),
    won[0],
  );
  assert.equal(repeated, won[0].id);
  const other = await page("?site");
  assert.equal(await other.locator(".service-card").count(), 0);
  await other.getByText("启动空网关").click();
  await other.locator(".service-card").waitFor();
  assert.equal(await site.locator(".service-card").count(), previousCount + 1);
  await other.reload();
  assert.equal(await other.locator(".service-card").count(), 0);
  await site.reload();
  assert.equal(await site.locator(".service-card").count(), 0);
  await a.getByRole("heading", { name: "登录或注册" }).waitFor();
  assert.equal(await a.evaluate(() => GatewayAccess.read().accounts.length), 0);
  assert.deepEqual(errors, []);
  console.log(
    "F3 Demo 通过：甲首绑零设备，乙丙普通成员，丙跨屋独立，乙升任丙，旧户型退出，保留最后管理员。",
  );
  console.log("独立打开和刷新现场页均从空网关起步，刷新入口会清除其演示账号。");
} finally {
  await browser.close();
  server.close();
}
