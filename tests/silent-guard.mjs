import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const { chromium } = createRequire(new URL('../frontend/package.json', import.meta.url))('playwright-core');
const browser = await chromium.launch({channel:'chrome',args:['--disable-background-timer-throttling']});
try {
  const context = await browser.newContext({viewport:{width:1280,height:920}});
  const errors = [];
  context.on('page', page => page.on('pageerror', error => {
    errors.push(error.message);
    console.error(error.stack);
  }));
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  await page.goto(new URL('../演示demo/demo.html?sample',import.meta.url).href);
  const button = (name, scope = page) => scope.getByRole('button',{name,exact:true});
  const findEvent = name => page.locator('[data-guard-event]').filter({has:page.getByRole('heading',{name})}).filter({visible:true});
  const plan = () => page.evaluate(() => JSON.parse(localStorage.getItem(DemoRun.key('habitat-demo-261124-v1'))).plan);
  await page.locator('#viewMode').click();
  await page.locator('[data-step="environment"]').click();
  await page.locator('[data-action="upgrade-v2"]').click();
  const [site] = await Promise.all([context.waitForEvent('page'),page.locator('#simulateRoom').click()]);
  site.setDefaultTimeout(8000);
  await page.bringToFront();
  await page.locator('#viewMode').click();
  await button('静默守护').click();
  await page.locator('#guard-simulator summary').click();
  await button('准备离家样本').click();

  async function as(actor) {
    await page.locator('#activeUser').selectOption(actor);
    await button('静默守护').click();
  }

  async function mark(buttonName, actorName, status) {
    await button(buttonName).click();
    await page.locator('.guard-family li').filter({hasText:actorName}).getByText(status,{exact:true}).waitFor();
  }

  const commandCount = (await plan()).commands.length;
  await site.locator('#physicalPresence').selectOption('empty');
  await site.getByRole('button',{name:'应用环境变化'}).click();
  assert.equal(await button('确认家中无人').count(),0);
  await page.bringToFront();
  await mark('标记我已离家','父亲','离家');
  await as('child');
  await mark('标记我在家','孩子','在家');
  await as('mother');
  await mark('标记我已离家','母亲','离家');
  assert.equal(await button('确认家中无人').count(),0);
  await as('child');
  await mark('标记我已离家','孩子','离家');
  await button('确认家中无人').waitFor();
  await as('father');
  await mark('标记我在家','父亲','在家');
  await as('child');
  assert.equal(await button('确认家中无人').count(),0);
  await as('father');
  await button('标记我已离家').click();
  await button('取消确认').click();
  await page.getByText('本次确认已取消。切换在家状态后可重新标记离家。').waitFor();
  await button('标记我在家').click();
  await button('标记我已离家').click();
  await button('确认家中无人').click();
  const lock = findEvent(/入户门锁/), rice = findEvent(/厨房电饭煲/), ac = findEvent(/客厅空调/);
  await lock.getByText('需要处理',{exact:true}).waitFor();
  await rice.getByText('建议确认',{exact:true}).waitFor();
  await ac.getByText('状态未知',{exact:true}).waitFor();
  assert.match(await ac.innerText(),/最近确认.*\n.*设备离线/s);
  assert.equal((await plan()).commands.length,commandCount);
  await as('child');
  assert.equal(await button('锁门').count(),0);
  assert.equal(await findEvent(/入户门锁/).count(),0);
  await as('father');
  console.log('PASS 离家确认、取消、返回失效、巡检三分类、零下发和成员权限');

  await button('忽略这次',rice).click();
  await page.locator('#guard-archived summary').click();
  await button('恢复提醒',rice).click();
  await button('稍后提醒',rice).click();
  if (await page.locator('#guard-archived').getAttribute('open') === null) await page.locator('#guard-archived summary').click();
  await button('恢复提醒',rice).click();
  await page.locator('#guard-prefs summary').click();
  const awayPrefs = page.getByRole('group',{name:'离家巡检'});
  await awayPrefs.getByLabel('关闭此类提醒').check();
  await lock.waitFor({state:'hidden'});
  await awayPrefs.getByLabel('关闭此类提醒').uncheck();
  await page.getByLabel('离家巡检优先级').selectOption('normal');
  await page.locator('[aria-labelledby="guard-events"]').getByRole('heading',{name:/入户门锁/}).waitFor();
  await page.getByLabel('离家巡检优先级').selectOption('default');
  console.log('PASS 忽略、稍后、关闭类别及优先级设置');

  // Tests mutate equipment using the actual simulator UI and read plan/receipt records as evidence.
  async function simulatorDevice(id, room) {
    await site.bringToFront();
    await button('按设备开关',site).click();
    const card = site.locator('#switch-'+id);
    if (room) await site.locator('#physicalRoom').selectOption({label:room});
    if (!await card.count()) {
      for (const value of await site.locator('#physicalRoom option').evaluateAll(options => options.map(option => option.value))) {
        await site.locator('#physicalRoom').selectOption(value);
        if (await card.count()) break;
      }
    }
    if (await card.getAttribute('open') === null) await card.locator('summary').first().click();
    const fault = site.locator('#fault-'+id);
    if (await fault.getAttribute('open') === null) await fault.locator('summary').click();
    return card;
  }
  const lockSite = await simulatorDevice('entry-lock','客厅');
  await lockSite.getByLabel('下次命令').selectOption('reject');
  await page.bringToFront();
  await button('锁门',lock).click();
  await lock.getByText('处理未确认',{exact:true}).waitFor();
  const cooker = await simulatorDevice('rice-cooker','厨房');
  await cooker.getByLabel('下次命令').selectOption('delayed');
  await page.bringToFront();
  await button('停止设备',rice).click();
  await rice.getByText('处理中',{exact:true}).waitFor();
  await rice.getByText('尚未核实',{exact:true}).waitFor();
  await site.bringToFront();
  await button('再次上报现态',cooker).click();
  await page.bringToFront();
  await rice.getByText('尚未核实',{exact:true}).waitFor();
  assert.equal((await plan()).furniture.find(row => row.id === 'rice-cooker').state.riceMode,'待机');
  await site.bringToFront();
  await cooker.getByRole('button',{name:/送达原回执/}).click();
  await page.bringToFront();
  await rice.getByText('已解决',{exact:true}).waitFor();
  await button('锁门',lock).click();
  await lock.getByText('已解决',{exact:true}).waitFor();
  console.log('PASS 处理中、模拟拒绝、超时、单独快照、原回执及已解决');

  await page.locator('#guard-simulator summary').click();
  await button('模拟客厅空调状态过期').click();
  await ac.getByText('最近确认值已过期',{exact:true}).waitFor();
  await button('模拟网关离线').click();
  await ac.getByText('家庭网关离线，无法确认设备状态',{exact:true}).waitFor();
  await button('模拟网关重连').click();
  await ac.getByText('本次连接尚未取得设备快照',{exact:true}).waitFor();
  const lightSite = await simulatorDevice('living-light','客厅');
  await button('发送本次快照',lightSite).click();
  const floorSite = await simulatorDevice('living-floor-lamp','客厅');
  await button('发送本次快照',floorSite).click();
  await page.bringToFront();
  await button('添加离家照明演示场景').click();
  async function runScene(count) {
    await button('场景').click();
    await page.locator('[data-action="run-scene"][data-id="guard-away-demo"]').click();
    await page.waitForFunction(expected => {
      const state = JSON.parse(localStorage.getItem(DemoRun.key('habitat-demo-261124-v1'))).plan;
      const runs = state.runs.filter(row => row.sceneId === 'guard-away-demo');
      return runs.length === expected && runs.at(-1).status !== 'running';
    },count);
  }
  const habit = page.locator('[aria-labelledby="guard-habits"]');
  await site.bringToFront();
  await floorSite.getByLabel('下次命令').selectOption('reject');
  await page.bringToFront();
  await runScene(1);
  await button('静默守护').click();
  await findEvent(/客厅落地灯/).getByText(/离家照明演示 ·.*拒绝/).waitFor();
  console.log('PASS 状态过期、网关离线、重连等待快照和场景单项失败');

  for (let round=1; round<=3; round++) {
    if (round>1) await runScene(round);
    if (round===2) await as('mother');
    if (round===3) await as('father');
    await page.locator('[data-pick="living-light"]').click();
    const power = page.locator('#rightContent [data-control="power"]');
    await power.check();
    await page.locator('#deviceReport').getByText(/已开启/).waitFor();
    if (round===1) {
      await power.uncheck();
      await page.locator('#deviceReport').getByText(/已关闭/).waitFor();
      await power.check();
      await page.locator('#deviceReport').getByText(/已开启/).waitFor();
    }
    await button('静默守护').click();
    if (round < 3) assert.equal(await habit.getByText(/相同的已确认调整/).count(),0);
  }
  await habit.getByText(/3 轮运行后出现相同的已确认调整/).waitFor();
  await habit.getByText('查看操作依据',{exact:true}).click();
  assert.equal(await habit.locator('li').count(),3);
  const evidence = await habit.locator('li').allTextContents();
  assert.equal(evidence.filter(row => row.includes('父亲')).length,2);
  assert.equal(evidence.filter(row => row.includes('母亲')).length,1);
  assert.ok(evidence.every(row => row.includes('离家照明演示')));
  await button('生成调整建议',habit).click();
  const original = (await plan()).scenes.find(row => row.id === 'guard-away-demo');
  assert.equal(original.entries.find(row => row.id === 'living-light').values.power,false);
  const beforeApproval = (await plan()).commands.length;
  await button('确认保存场景新版',habit).click();
  await habit.getByText(/有重复的已确认操作时/).waitFor();
  const updated = (await plan()).scenes.find(row => row.id === 'guard-away-demo');
  assert.notEqual(updated.revision,original.revision);
  assert.equal((await plan()).commands.length,beforeApproval);
  await runScene(4);
  assert.equal((await plan()).runs.at(-1).rows.some(row => row.id === 'living-light'),false);
  console.log('PASS 三轮场景证据、建议预览、管理员审批和下一轮采用新版');

  await site.bringToFront();
  await button('断开连接',floorSite).click();
  await page.bringToFront();
  const beforeOfflineRun = (await plan()).commands.length;
  await runScene(5);
  assert.equal((await plan()).commands.length,beforeOfflineRun);
  await button('静默守护').click();
  await findEvent(/客厅落地灯/).getByText(/离家照明演示 ·.*零下发/).waitFor();
  assert.deepEqual(errors,[]);
  console.log('PASS 设备曾成功执行，之后离线的场景失败仍进入事件记录');
} finally {
  await browser.close();
}
