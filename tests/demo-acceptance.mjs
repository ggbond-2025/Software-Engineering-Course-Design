import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(new URL("../frontend/package.json", import.meta.url))("playwright-core");
const browser = await chromium.launch({
  channel: "chrome",
  args: ["--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"],
});

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 960 } });
  const errors = [];
  context.on("page", page => page.on("pageerror", error => errors.push(error.message)));
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  await page.goto(new URL("../演示demo/demo.html?sample", import.meta.url).href);
  assert.equal(await page.locator("#activeUser").inputValue(), "father");
  await page.locator("#memberDeviceList").getByRole("button", { name: /厨房电饭煲/ }).click();
  const details = page.locator("#rightContent");
  await details.getByLabel("电饭煲状态").selectOption("保温");
  await details.locator("#deviceReport").getByText(/设备已确认/).waitFor();
  await details.getByText(/最近操作/).click();
  const operation = details.locator("#commandHistory li");
  assert.match(await operation.innerText(), /电饭煲状态 保温/);
  assert.doesNotMatch(await operation.innerText(), /请求 |riceMode|rice-cooker/);
  const houseMenu = page.locator("#houseMenu");
  await page.getByRole("button", { name: "选择房屋" }).focus();
  await page.keyboard.press("ArrowDown");
  assert.equal(await houseMenu.evaluate((el) => getComputedStyle(el).animationDuration), "0.42s");
  await page.keyboard.press("Escape");
  assert.equal(await houseMenu.isVisible(), false);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.keyboard.press("ArrowDown");
  assert.equal(await houseMenu.evaluate((el) => getComputedStyle(el).animationName), "none");
  await page.keyboard.press("Escape");
  await page.emulateMedia({ reducedMotion: null });
  await page.locator("#viewMode").click();
  await page.locator('[data-step="environment"]').click();
  await page.locator('[data-action="upgrade-v2"]').click();
  await page.locator("#environmentRoom").selectOption({ label: "主卧" });
  await page.locator("#rule-ac summary").click();
  await page.locator('[data-rule="ac"][value="master-ac"]').check();
  await page.locator("#roomLimits summary").click();
  await page.locator("#ruleHumidity").fill("75");
  assert.equal(await page.locator("#fixedTarget").inputValue(), "");
  await page.locator("#environmentForm button[type=submit]").click();

  const [site] = await Promise.all([context.waitForEvent("page"), page.locator("#simulateRoom").click()]);
  await site.locator("#physicalPresence").selectOption("occupied");
  assert.equal(await site.locator("#physicalRoom option:checked").innerText(), "主卧");
  await site.locator("#roomWeather summary").click();
  await site.locator("#simSeason").selectOption("summer");
  await site.locator("#simOutdoor").fill("30");
  await site.locator("#simLux").fill("150");
  for (const [temperature, humidity, mode, power, newCommand] of [
    [27.1, 70, "制冷", true, true],
    [26.5, 70, "制冷", true, false],
    [25.9, 70, "制冷", false, true],
    [28, 80, "除湿", true, true],
    [28, 70, "制冷", true, true],
  ]) {
    await site.locator("#simIndoor").fill(String(temperature));
    await site.locator("#simHumidity").fill(String(humidity));
    await site.getByRole("button", { name: "应用环境变化" }).click();
    const log = site.locator("#physicalEffect li").filter({ hasText: "主卧空调" });
    await log.filter({ hasText: "室温 " + temperature + " ℃" })
      .filter({ hasText: "湿度 " + humidity + "%" })
      .filter({ hasText: newCommand ? "设备回报 设备已确认" : "未下发自动命令" }).waitFor();
    const evidence = await log.innerText();
    assert.match(evidence, /占用 有人/);
    if (mode === "制冷") assert.match(evidence, /目标 26 ℃/);
    if (mode === "除湿") assert.match(evidence, /优先除湿/);
    // 只读核对确认记录。测试输入全部来自现场模拟窗口。
    const state = await site.evaluate(() => {
      const plan = JSON.parse(localStorage.getItem(DemoRun.key("habitat-demo-261124-v1"))).plan;
      return plan.furniture.find(item => item.id === "master-ac").state;
    });
    assert.equal(state.power, power);
    assert.equal(state.acMode, mode);
    if (mode === "制冷") assert.equal(state.roomTemperature, 26);
    console.log("A05", temperature + "℃", humidity + "%", mode, power ? "开" : "关", newCommand ? "设备已确认" : "保持");
  }
  await site.close();
  await page.bringToFront();
  await page.locator("#viewMode").click();

  async function switchMember(actor) {
    await page.locator("#activeUser").selectOption(actor);
    await page.locator("#assistantTab").click();
  }
  async function say(message) {
    await page.locator("#assistantInput").fill(message);
    await page.locator("#assistantForm button[type=submit]").click();
  }
  async function confirmSuggestion(actor, level) {
    for (let count = 1; count <= 3; count++) {
      await say("把儿童房阅读灯调到" + level + "%");
      await page.waitForFunction(({ actor, level, count }) => {
        const plan = JSON.parse(localStorage.getItem(DemoRun.key("habitat-demo-261124-v1"))).plan;
        const history = plan.links["child-light"].history;
        const received = plan.commands.filter(command =>
          command.actor === actor && command.deviceId === "child-light" &&
          command.origin === "assistant" && !command.preference && command.status === "ok" &&
          history.some(row => row.requestId === command.id && row.seq === command.seq && row.patch.brightness === level));
        return new Set(received.map(command => command.id)).size === count;
      }, { actor, level, count });
      await page.locator("#assistantReceipt").filter({ hasText: "设备已确认" }).waitFor();
    }
    const suggestion = page.locator("section.workflow-detail").filter({ has: page.locator('[data-action="assistant-accept"]') });
    const text = await suggestion.innerText();
    assert.ok(text.includes("儿童房阅读灯调至 " + level + "%"));
    assert.ok(text.includes((actor === "child" ? "孩子" : "父亲") + "最近三次主动设置均已获设备确认"));
    await page.getByRole("button", { name: "接受建议" }).click();
    await openPreferences();
    await page.locator("#assistantPreferences li").filter({ hasText: "儿童房阅读灯 · " + level + "%" }).waitFor();
    console.log("A06", actor, level + "%", "3 个独立请求逐次确认，已接受并保存");
  }
  async function openPreferences() {
    const details = page.locator("#assistantPreferences");
    if (!await details.evaluate(element => element.open)) await details.locator("summary").click();
  }
  await switchMember("child");
  await confirmSuggestion("child", 60);
  await page.locator('#assistantPreference [name="device"]').selectOption("child-light");
  await page.locator('#assistantPreference [name="brightness"]').fill("50");
  await page.getByRole("button", { name: "保存个人偏好" }).click();
  await page.locator("#assistantPreferences li").filter({ hasText: "儿童房阅读灯 · 50%" }).waitFor();
  await switchMember("father");
  await say("再暗一点");
  await page.locator("#assistantMessages").filter({ hasText: "请说出房间和设备名称" }).waitFor();
  await openPreferences();
  await page.locator("#assistantPreferences li").filter({ hasText: "还没有保存的偏好" }).waitFor();
  await confirmSuggestion("father", 40);
  for (const [actor, level] of [["child", 50], ["father", 40]]) {
    await switchMember(actor);
    await openPreferences();
    const rows = page.locator("#assistantPreferences li");
    assert.equal(await rows.count(), 1);
    assert.ok((await rows.innerText()).includes("儿童房阅读灯 · " + level + "%"));
    const previous = await page.evaluate(() => JSON.parse(localStorage.getItem(DemoRun.key("habitat-demo-261124-v1"))).plan.commands.at(-1).id);
    await rows.getByRole("button", { name: "沿用偏好" }).click();
    await page.waitForFunction(({ actor, level, previous }) => {
      const plan = JSON.parse(localStorage.getItem(DemoRun.key("habitat-demo-261124-v1"))).plan;
      const command = plan.commands.at(-1);
      const receipt = plan.links["child-light"].history.at(-1);
      return command.id !== previous && command.actor === actor && command.deviceId === "child-light" &&
        command.status === "ok" && receipt.requestId === command.id && receipt.patch.brightness === level;
    }, { actor, level, previous });
  }
  async function openLedger(target) {
    await target.locator('[data-step="furniture"]').click();
    await target.locator("#ledgerButton").click();
  }
  async function registerItem(target, name) {
    await openLedger(target);
    await target.locator("#newLedgerItem").click();
    await target.getByLabel("物品名称").fill(name);
    await target.locator("#ledgerForm").getByRole("button", { name: "保存" }).click();
    await target.getByRole("row").filter({ hasText: name }).waitFor();
    await target.locator("#closeLedger").click();
  }
  await page.locator("#activeUser").selectOption("father");
  await page.locator("#viewMode").click();
  await registerItem(page, "刷新前登记的物品");
  await page.locator("#activeUser").selectOption("child");
  await page.reload();
  assert.equal(await page.locator("#activeUser").inputValue(), "father", "刷新后应恢复默认身份");
  await page.locator("#viewMode").click();
  await page.locator('[data-step="environment"]').click();
  await page.locator('[data-action="upgrade-v2"]').waitFor();
  await openLedger(page);
  assert.equal(await page.getByRole("row").filter({ hasText: "刷新前登记的物品" }).count(), 0);
  await page.locator("#closeLedger").click();
  await registerItem(page, "关闭前登记的物品");
  await page.close();
  const reopened = await context.newPage();
  await reopened.goto(new URL("../演示demo/demo.html?sample", import.meta.url).href);
  assert.equal(await reopened.locator("#activeUser").inputValue(), "father");
  await reopened.locator("#viewMode").click();
  await openLedger(reopened);
  assert.equal(await reopened.getByRole("row").filter({ hasText: "关闭前登记的物品" }).count(), 0);
  assert.deepEqual(errors, []);
  console.log("A06 同一轮内同灯分别沿用孩子 50%、父亲 40% 并收到对应回执。Chrome " + browser.version());
  console.log("Demo 刷新及关闭重开后恢复示例台账，刷新后恢复默认身份与 V1。");
} finally {
  await browser.close();
}
