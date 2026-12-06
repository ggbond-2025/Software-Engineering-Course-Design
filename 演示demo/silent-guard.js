'use strict';

function createSilentGuard(app) {
  const {$,planKey,isAdmin,uid,roleOf,canEdit,canControl,canUseControls,itemEnabled,hasSceneGrant,
    propertyControl,deviceRoom,displayName,safe,roomTitle,actorName,timeLabel,valueSummary,sceneAppearance,
    resolvedEntries,withCurrentPlan,operateSimulator,dispatchDevice,save,renderRight,drawSoon,toast,selectItem} = app;

  // Demo parameters. A06 uses three distinct runs. Formal thresholds are still under review.
  const guardFreshFor = 5 * 60 * 1000;
  const guardHabitWindow = 2 * 60 * 1000;
  const guardSnoozeFor = 30 * 1000;
  const guardCategories = {away:'离家巡检',status:'设备状态异常',command:'执行异常',habit:'场景习惯建议'};
  const guardPresence = {home:'在家',away:'离家'};
  const guardSampleTargets = ['entry-lock','rice-cooker','living-ac'];
  let guardLastRender = '';

  function guardAvailable() {
    return !app.accountMode && app.model.level === 2;
  }

  function guardKey() {
    return planKey() + ':silent-guard:' + app.model.instance;
  }

  function guardRead() {
    const initial = {presence:{},confirmation:null,checks:[],faults:{},prefs:{},targets:guardSampleTargets, gateway:null};
    try {
      return JSON.parse(localStorage.getItem(guardKey())) || initial;
    } catch {
      return initial;
    }
  }

  function guardWrite(state) {
    try {
      localStorage.setItem(guardKey(),JSON.stringify(state));
    } catch {
      toast('无法保存静默守护记录。');
    }
  }

  function guardResidents() {
    // The family sample's “亲友” role is a visitor, covered by the final manual check.
    return Object.keys(app.people).filter(id => id !== 'relative');
  }

  function guardCheckRoster(state) {
    const residents = guardResidents();
    if (state.confirmation && (state.confirmation.roster !== residents.join(',') ||
        residents.some(id => state.presence[id] !== 'away'))) state.confirmation = null;
    for (const id of Object.keys(state.presence)) {
      if (!residents.includes(id)) delete state.presence[id];
    }
    return residents;
  }

  function guardUnknown(state, device, at) {
    const link = app.model.links[device.id];
    if (state.gateway) return '家庭网关离线，无法确认设备状态';
    if (!link?.online) return '设备离线，无法取得最新回报';
    if (link.awaitingSnapshot) return '本次连接尚未取得设备快照';
    if (!device.report) return '尚未收到设备回报';
    if (at - device.report.at >= guardFreshFor) return '最近确认值已过期';
    return '';
  }

  function guardTarget(device) {
    const state = device.state;
    if (Object.hasOwn(state,'locked')) {
      if (state.locked === false && !state.open) return {label:'需要处理',reason:'设备回报显示门锁未锁',values:{locked:true},action:'锁门'};
      if (state.open) return {label:'需要处理',reason:'设备回报显示门仍打开，请在现场关门'};
      return null;
    }
    if (state.riceMode === '煮饭' || state.riceMode === '保温') {
      return {label:'建议确认',reason:'电饭煲的最近确认状态为'+state.riceMode,values:{riceMode:'待机'},action:'停止设备'};
    }
    for (const key of ['power','cleaning','playing']) {
      if (state[key] === true && propertyControl(app.catalog[device.type],key).writable) {
        return {label:'建议确认',reason:'设备回报显示仍在运行',values:{[key]:false},action:'停止设备'};
      }
    }
    return null;
  }

  function guardPatrolItem(state, device, at) {
    const unknown = guardUnknown(state,device,at);
    if (unknown) return {label:'状态未知',reason:unknown};
    return guardTarget(device);
  }

  function guardTreatment(state, event, device, at) {
    const command = app.model.commands.find(row => row.id === event.request && row.deviceId === device.id);
    if (!command) return '尚未核实';
    if (command.status === 'pending') return '处理中';
    if (command.status === 'failed' || command.status === 'denied') return '处理未确认';
    if (command.status !== 'ok' || guardUnknown(state,device,at)) return '尚未核实';
    const link = app.model.links[device.id];
    const receipt = link.history.find(row => row.requestId === command.id && row.seq === command.seq) || command.receipt;
    if (receipt?.requestId !== command.id || receipt.seq !== command.seq || receipt.actor !== command.actor) return '尚未核实';
    const reached = Object.entries(command.values).every(([key,value]) => receipt?.values[key] === value && device.state[key] === value);
    return reached && (link.connection || 0) === (command.connection || 0) ? '已解决' : '尚未核实';
  }

  function guardSceneVersion(scene) {
    return JSON.stringify([scene.revision || '',scene.name,scene.enabled,scene.onlyVacant,scene.trigger,scene.condition,resolvedEntries(scene,app.model,app.rooms)]);
  }

  // Each manual change belongs to the nearest preceding run. Keep only the last
  // confirmed value for that run, member, device and capability.
  function guardHabitEvidence() {
    const groups = new Map();
    const latest = new Map();
    const scenes = new Map(app.model.scenes.map(scene => [scene.id,scene]));
    for (const command of app.model.commands) {
      if (command.status !== 'ok' || command.preference || command.source.startsWith('静默守护 · ') || !['web','assistant'].includes(command.origin)) continue;
      const device = HabitatDevices.find(app.model,command.deviceId);
      if (!roleOf(command.actor) || !canControl(device,command.actor) || !canControl(device)) continue;
      const history = app.model.links[device.id]?.history || [];
      const receipt = history.find(report => report.requestId === command.id && report.seq === command.seq && report.actor === command.actor);
      if (!receipt) continue;
      const run = app.model.runs.findLast(row => row.at <= command.at);
      if (!run?.sceneVersion || !['success','partial'].includes(run.status) ||
          command.at < run.finishedAt || receipt.at > run.finishedAt + guardHabitWindow) continue;
      const scene = scenes.get(run.sceneId);
      if (!scene || !scene.enabled || run.sceneVersion !== guardSceneVersion(scene)) continue;
      if (!isAdmin() && (!hasSceneGrant(run.sceneId,app.activeUser) || command.actor !== app.activeUser)) continue;
      const sceneRow = run.rows.find(row => row.id === device.id);
      if (sceneRow && sceneRow.status !== 'ok') continue;
      for (const key of Object.keys(command.values)) {
        // Demo suggests changes to lighting and curtains. Safety-related settings stay with the user.
        if (!['power','brightness','curtain','sheer'].includes(key)) continue;
        if (key === 'power' && !Object.hasOwn(device.state,'brightness')) continue;
        if (!canUseControls(device,[key],command.actor) || !canUseControls(device,[key])) continue;
        const value = receipt.values[key];
        if (value === undefined) continue;
        const base = [run.id,command.actor,device.id,key].join('/');
        const previous = latest.get(base);
        const before = history.find(row => row.seq === receipt.seq - 1)?.values[key];
        const initial = sceneRow?.values[key] ?? (previous ? previous.initial : before);
        const evidence = {run,scene,actor:command.actor,device,key,value,initial,at:receipt.at,seq:receipt.seq};
        if (!previous || receipt.seq > previous.seq) latest.set(base,evidence);
      }
    }
    for (const row of latest.values()) {
      if (row.initial === undefined || row.value === row.initial) continue;
      const key = JSON.stringify([row.scene.id,row.scene.revision || '',row.device.id,row.key,row.value]);
      if (!groups.has(key)) groups.set(key,[]);
      groups.get(key).push(row);
    }
    const habits = [];
    for (const evidence of groups.values()) {
      const rounds = new Set(evidence.map(row => row.run.id)).size;
      if (rounds < 3) continue;
      const row = evidence.at(-1);
      const token = [row.scene.id,row.scene.revision || 'initial',row.device.id,row.key,String(row.value)].join('/');
      habits.push({id:'habit/'+token,category:'habit',evidence,rounds,scene:row.scene,device:row.device,key:row.key,value:row.value});
    }
    return habits;
  }

  function guardPreferences(state) {
    return state.prefs[app.activeUser] || {muted:{},priority:{},decisions:{},proposals:{}};
  }

  function guardPriority(prefs, event) {
    return Object.hasOwn(prefs.priority,event.category) ? prefs.priority[event.category] : event.priority;
  }

  function guardHidden(prefs, event, at) {
    const decision = prefs.decisions[event.id];
    return Boolean(prefs.muted[event.category] || decision === 'ignore' || decision > at);
  }

  function guardObserve(rendering = true) {
    const at = HabitatDevices.now(app.model), state = guardRead();
    const previous = JSON.stringify(state);
    const residents = guardCheckRoster(state), prefs = guardPreferences(state);
    const events = [], activity = [];
    const checked = new Set();
    for (const event of state.checks) {
      const device = HabitatDevices.find(app.model,event.deviceId);
      if (!device) continue;
      if (event.request && event.result !== '已解决') event.result = guardTreatment(state,event,device,at);
      if (!canControl(device)) continue;
      const unknown = guardUnknown(state,device,at);
      const current = guardPatrolItem(state,device,at);
      if (event.result !== '已解决') checked.add(device.id);
      const checkedNow = !unknown && !current;
      events.push({...event,device,priority:event.result !== '已解决' && (!checkedNow || Boolean(event.request)),category:'away',
        label:unknown ? '状态未知' : current?.label || (event.label === '状态未知' ? '已核查现态' : event.label),
        current:unknown || (checkedNow && '当前确认状态符合巡检要求'),
        action:current?.action,values:current?.values});
    }
    for (const device of app.model.furniture) {
      if (!itemEnabled(device) || !app.model.links[device.id]) continue;
      const unknown = guardUnknown(state,device,at);
      const fault = state.faults[device.id];
      if (unknown && (fault?.reason !== unknown || fault.recovered)) {
        state.faults[device.id] = {id:'status/'+uid(),reason:unknown,at};
      } else if (!unknown && fault && !fault.recovered) {
        fault.recovered = true;
      }
      if (!canControl(device)) continue;
      const currentFault = state.faults[device.id];
      if (currentFault && !checked.has(device.id)) {
        events.push({...currentFault,device,category:'status',label:currentFault.recovered ? '状态已恢复' : '状态未知',
          priority:!currentFault.recovered && (Object.hasOwn(device.state,'locked') || state.targets.includes(device.id) && Boolean(guardTarget(device)))});
      }
      if (device.report && !unknown && app.model.links[device.id].history.some(row => row.patch && Object.keys(row.patch).length)) {
        activity.push(device);
      }
    }
    for (const id of Object.keys(state.faults)) {
      if (!HabitatDevices.find(app.model,id)) delete state.faults[id];
    }
    const failures = new Map(), lastConfirmed = new Map();
    function recordFailure(device, event) {
      const prior = failures.get(device.id);
      if (!prior || prior.at < event.at) failures.set(device.id,{...event,device,category:'command'});
    }
    for (const command of app.model.commands) {
      const device = HabitatDevices.find(app.model,command.deviceId);
      if (!canControl(device) || (!isAdmin() && command.actor !== app.activeUser)) continue;
      if (command.status === 'ok') lastConfirmed.set(device.id,Math.max(lastConfirmed.get(device.id) || 0,command.finishedAt));
      if (!['failed','timeout','denied'].includes(command.status) || command.source.startsWith('静默守护 · ')) continue;
      const run = app.model.runs.find(row => row.rows.some(item => item.commandId === command.id));
      recordFailure(device,{id:'command/'+command.id,at:command.finishedAt,
        label:command.status === 'timeout' ? '状态未知' : '执行失败',
        reason:(run ? run.name+' · ' : '')+command.reason});
    }
    for (const run of app.model.runs.slice().reverse()) {
      if (!isAdmin() && run.actor !== app.activeUser) continue;
      for (const row of run.rows) {
        const device = HabitatDevices.find(app.model,row.id);
        // Some scene failures happen before dispatch and therefore have no command.
        if (!['failed','timeout','denied'].includes(row.status) || row.commandId || !canControl(device)) continue;
        recordFailure(device,{id:'scene/'+run.id+'/'+row.id,at:run.finishedAt || run.at,
          label:row.status === 'timeout' ? '状态未知' : '执行失败',reason:run.name+' · '+row.reason});
      }
    }
    for (const event of failures.values()) {
      const device = event.device;
      const historical = lastConfirmed.get(device.id) > event.at;
      const priority = !historical && (Object.hasOwn(device.state,'locked') || state.targets.includes(device.id) && Boolean(guardTarget(device)));
      events.push({...event,label:historical ? '历史执行异常' : event.label,recovered:historical,priority});
    }
    if (previous !== JSON.stringify(state)) guardWrite(state);
    const habits = guardHabitEvidence();
    const visible = events.filter(event => !guardHidden(prefs,event,at));
    visible.sort((a,b) => Number(Boolean(guardPriority(prefs,b)))-Number(Boolean(guardPriority(prefs,a))) || b.at-a.at);
    const visibleHabits = habits.filter(event => !guardHidden(prefs,event,at));
    const priorityHabits = prefs.priority.habit === true;
    const priorityCount = visible.filter(event => !event.recovered && event.result !== '已解决' && guardPriority(prefs,event)).length+
      (priorityHabits ? visibleHabits.length : 0);
    const pending = state.confirmation?.phase === 'pending' && state.confirmation.actor === app.activeUser;
    const notice = pending ? '请确认家中是否无人' : priorityCount ? '有 '+priorityCount+' 项需要关注' : '';
    const view = {state,residents,prefs,events,visible,habits,visibleHabits,priorityHabits,notice,activity,at};
    view.signature = JSON.stringify([notice,visible.map(event => [event.id,event.label,event.result,event.current]),visibleHabits.map(event => event.id)]);
    if (rendering) guardLastRender = view.signature;
    return view;
  }

  function guardTick() {
    if (!guardAvailable() || document.hidden || canEdit() || app.show3d) return;
    if (guardObserve(false).signature !== guardLastRender) renderRight();
  }

  function guardButton(action, label, id = '', primary = false) {
    return '<button type="button" class="button'+(primary ? ' primary' : '')+'" data-action="guard-'+action+
      '" data-id="'+safe(id)+'">'+safe(label)+'</button>';
  }

  function guardReminderButtons(event) {
    return guardButton('ignore','忽略这次',event.id)+guardButton('later','稍后提醒',event.id);
  }

  function guardHabitChange(event) {
    const entries = structuredClone(resolvedEntries(event.scene,app.model,app.rooms));
    const existing = entries.find(entry => entry.id === event.device.id);
    const action = existing || {id:event.device.id,delay:0,values:{}};
    const reopened = event.key === 'power' && existing?.values.power === false && event.value === true;
    if (reopened) {
      delete action.values.power;
      if (!Object.keys(action.values).length && !action.climate) entries.splice(entries.indexOf(action),1);
      return {entries,description:'移除「'+displayName(event.device)+'」的关灯动作'+(entries.length ? '' : '，并暂停没有其他动作的场景')};
    }
    action.values[event.key] = event.value;
    if (!existing) entries.push(action);
    return {entries,description:(existing ? '将动作调整为 ' : '增加动作 ')+displayName(event.device)+' · '+valueSummary({[event.key]:event.value},app.catalog[event.device.type])};
  }

  function guardEventMarkup(event, prefs, archived = false) {
    const room = deviceRoom(event.device);
    const confirmed = event.device.report ? timeLabel(event.device.report.at).slice(0,8) : '尚无回报';
    const priority = !event.recovered && event.result !== '已解决' && guardPriority(prefs,event);
    const actionable = event.action && event.result !== '已解决' && event.result !== '处理中' && canUseControls(event.device,Object.keys(event.values));
    const controls = guardButton('device','查看设备',event.device.id)+
      (!archived && actionable ? guardButton('handle',event.action,event.id,true) : '')+
      (archived ? guardButton('show','恢复提醒',event.id) : guardReminderButtons(event));
    return '<article class="guard-event'+(priority ? ' guard-priority' : '')+'" data-guard-event="'+safe(event.id)+'">'+
      '<h4>'+safe(displayName(event.device))+' <span>'+safe(event.label)+'</span></h4>'+
      '<p>'+safe((room ? roomTitle(room) : '未分房')+' · 最近确认 '+confirmed)+'</p>'+
      '<p>'+safe(event.current || event.reason)+'</p>'+
      (event.result ? '<p class="guard-result">'+safe(event.result)+'</p>' : '')+
      '<div class="workflow-actions">'+controls+'</div></article>';
  }

  function guardHabitMarkup(event, prefs, archived = false) {
    const evidence = event.evidence.map(row => '<li>'+safe(timeLabel(row.at).slice(0,8)+' · '+row.run.name+' · '+actorName(row.actor)+' · '+
      valueSummary({[row.key]:row.value},app.catalog[row.device.type])+'（运行 '+row.run.id.slice(0,8)+'）')+'</li>').join('');
    const proposed = prefs.proposals[event.id] === guardSceneVersion(event.scene);
    const suggestion = '<p>'+safe(guardHabitChange(event).description)+'。场景下次运行时生效。</p>';
    const actions = archived ? guardButton('show','恢复提醒',event.id) : guardReminderButtons(event)+
      (!proposed ? guardButton('propose','生成调整建议',event.id) :
        isAdmin() ? guardButton('approve','确认保存场景新版',event.id,true) : '<p>请由本屋管理员查看并确认变更。</p>');
    return '<article class="guard-event" data-guard-event="'+safe(event.id)+'"><h4>'+safe(displayName(event.device))+'</h4><p>'+safe(
      '「'+event.scene.name+'」有 '+event.rounds+' 轮运行后出现相同的已确认调整。')+'</p>'+
      '<details id="'+safe('guard-evidence-'+event.id)+'"><summary>查看操作依据</summary><ul class="workflow-log">'+evidence+'</ul></details>'+
      (proposed ? suggestion : '')+'<div class="workflow-actions">'+actions+'</div></article>';
  }

  function guardMarkup(view) {
    const heading = '<div class="panel-heading"><h2>静默守护</h2></div>';
    if (!view) return heading+(app.model.level === 2 ? '<p>静默守护走查使用<a href="demo.html?sample">家庭示例</a>及其现场模拟器。</p>' : '<p>升级至 V2 后可使用静默守护。</p>');
    const {state,residents,prefs,events,visible,habits,visibleHabits,priorityHabits,activity,at} = view;
    const devices = app.model.furniture.filter(device => canControl(device) && !Object.hasOwn(device.state,'freezer'));
    const household = residents.map(id => '<li>'+safe(actorName(id))+(id === app.activeUser ? '（我）' : '')+'<strong>'+safe(guardPresence[state.presence[id]] || '未知')+'</strong></li>').join('');
    const presence = state.presence[app.activeUser];
    const toggle = residents.includes(app.activeUser) ? (presence !== 'home' ? guardButton('home','标记我在家') : '')+
      (presence !== 'away' ? guardButton('away','标记我已离家') : '') : '<p>访客由最后离家的住户现场确认。</p>';
    const confirmation = state.confirmation;
    let householdMessage = '等待所有住户标记离家。';
    if (confirmation?.phase === 'pending') householdMessage = confirmation.actor === app.activeUser ? '请确认家中无人，包含访客。确认后开始巡检。' : '等待最后离家的住户确认家中无人。';
    if (confirmation?.phase === 'cancelled') householdMessage = '本次确认已取消。切换在家状态后可重新标记离家。';
    if (confirmation?.phase === 'confirmed') householdMessage = state.checks.length ? '已完成本轮离家巡检。' : '已完成本轮离家巡检，所选设备暂无需处理。';
    const canConfirm = confirmation?.phase === 'pending' && confirmation.actor === app.activeUser;
    const confirmButtons = canConfirm ? guardButton('confirm','确认家中无人','',true)+guardButton('cancel','取消确认') : '';
    const priority = visible.filter(event => !event.recovered && event.result !== '已解决' && guardPriority(prefs,event));
    const normal = visible.filter(event => !priority.includes(event));
    const cards = list => list.map(event => guardEventMarkup(event,prefs)).join('');
    const archived = events.filter(event => guardHidden(prefs,event,at)).map(event => guardEventMarkup(event,prefs,true)).join('')+
      habits.filter(event => guardHidden(prefs,event,at)).map(event => guardHabitMarkup(event,prefs,true)).join('');
    const settings = Object.entries(guardCategories).map(([id,label]) => '<fieldset class="guard-preference"><legend>'+label+'</legend>'+
      '<label><input type="checkbox" data-guard-setting="mute" value="'+id+'"'+(prefs.muted[id] ? ' checked' : '')+'>关闭此类提醒</label>'+
      '<label>优先级 <select aria-label="'+label+'优先级" class="field-input" data-guard-setting="priority" data-category="'+id+'">'+
      [['default','按事件判断'],['high','优先显示'],['normal','普通']].map(([value,text]) => '<option value="'+value+'"'+
      ((prefs.priority[id] === true ? 'high' : prefs.priority[id] === false ? 'normal' : 'default') === value ? ' selected' : '')+'>'+text+'</option>').join('')+'</select></label></fieldset>').join('');
    const targets = isAdmin() ? '<details class="workflow-detail" id="guard-targets"><summary>巡检设备</summary><p>选择需要巡检的门锁和设备。</p>'+
      devices.filter(device => ['locked','power','cleaning','playing','riceMode'].some(key => Object.hasOwn(device.state,key))).map(device =>
        '<label class="guard-target"><input type="checkbox" data-guard-setting="target" value="'+safe(device.id)+'"'+
        (state.targets.includes(device.id) ? ' checked' : '')+'>'+safe(displayName(device))+'</label>').join('')+'</details>' : '';
    const simulator = isAdmin() && guardSampleTargets.every(id => HabitatDevices.find(app.model,id)) ?
      '<details class="workflow-detail" id="guard-simulator" data-simulation-tool><summary>演示模拟</summary><p>准备离家样本会复位三台示例设备。故障回报可在现场模拟器设置。</p><div class="workflow-actions">'+
      guardButton('sample','准备离家样本')+guardButton('gateway',state.gateway ? '模拟网关重连' : '模拟网关离线')+
      guardButton('stale','模拟客厅空调状态过期')+guardButton('habit-sample','添加离家照明演示场景')+'</div></details>' : '';
    const recent = activity.sort((a,b) => b.report.at-a.report.at).slice(0,8).map(device => '<li>'+safe(
      timeLabel(device.report.at).slice(0,8)+' · '+displayName(device)+' · '+device.report.source)+' '+guardButton('device','查看设备',device.id)+'</li>').join('');
    const habitSection = '<section aria-labelledby="guard-habits"><h3 id="guard-habits">场景习惯建议</h3>'+
      (visibleHabits.length ? visibleHabits.map(event => guardHabitMarkup(event,prefs)).join('') : '<p>有重复的已确认操作时，会在这里列出依据。</p>')+'</section>';
    return heading+'<div class="guard-panel"><section aria-labelledby="guard-family-title"><h3 id="guard-family-title">全家离家确认</h3><ul class="guard-family">'+household+
      '</ul><p role="status">'+householdMessage+'</p><div class="workflow-actions">'+toggle+confirmButtons+'</div></section>'+
      (priorityHabits ? habitSection : '')+
      (priority.length ? '<section aria-labelledby="guard-urgent"><h3 id="guard-urgent">需要关注 <span>'+priority.length+'</span></h3>'+cards(priority)+'</section>' : '')+
      '<section aria-labelledby="guard-events"><h3 id="guard-events">事件记录</h3>'+(normal.length ? cards(normal) : '<p>暂无普通事件。</p>')+
      (recent ? '<details class="workflow-detail" id="guard-activity"><summary>最近设备变化</summary><ul class="workflow-log">'+recent+'</ul></details>' : '')+'</section>'+
      (priorityHabits ? '' : habitSection)+
      '<details class="workflow-detail" id="guard-prefs"><summary>提醒设置</summary>'+settings+'</details>'+
      (archived ? '<details class="workflow-detail" id="guard-archived"><summary>已隐藏的提醒</summary>'+archived+'</details>' : '')+targets+simulator+'</div>';
  }

  function guardUpdate(change) {
    const actor = app.activeUser, instance = app.model.instance;
    withCurrentPlan(function () {
      if (!guardAvailable() || actor !== app.activeUser || instance !== app.model.instance) return;
      const view = guardObserve(false);
      change(view);
      guardWrite(view.state);
      renderRight();
      drawSoon();
    });
  }

  function guardSetting(input) {
    const kind = input.dataset.guardSetting, value = input.value, checked = input.checked, category = input.dataset.category;
    guardUpdate(function ({state,prefs}) {
      if (kind === 'target' && isAdmin() && canControl(HabitatDevices.find(app.model,value))) {
        state.targets = checked ? [...new Set([...state.targets,value])] : state.targets.filter(id => id !== value);
      } else if (kind === 'mute' && Object.hasOwn(guardCategories,value)) {
        prefs.muted[value] = checked;
      } else if (kind === 'priority' && Object.hasOwn(guardCategories,category)) {
        if (value === 'default') delete prefs.priority[category];
        else prefs.priority[category] = value === 'high';
      }
      state.prefs[app.activeUser] = prefs;
    });
  }

  function guardSimulation(action, state) {
    if (!isAdmin() || !guardSampleTargets.every(id => HabitatDevices.find(app.model,id))) return;
    if (action === 'guard-gateway') {
      if (state.gateway) {
        for (const id of state.gateway) if (HabitatDevices.find(app.model,id) && !app.model.links[id]?.online) operateSimulator(id,'online');
        state.gateway = null;
      } else {
        state.gateway = Object.keys(app.model.links).filter(id => app.model.links[id].online);
        for (const id of state.gateway) operateSimulator(id,'online');
      }
    } else if (action === 'guard-stale') {
      if (state.gateway) { toast('请先恢复网关连接。');return; }
      if (app.model.commands.some(row => row.status === 'pending') || app.model.runs.some(row => row.status === 'running')) {
        toast('请等当前设备操作和场景运行结束。');return;
      }
      if (app.model.clockOffset + guardFreshFor + 1000 > app.maxClockOffset) { toast('已达模拟时钟上限。');return; }
      const ac = app.model.links['living-ac'];
      if (!ac.online) operateSimulator('living-ac','online');
      operateSimulator('living-ac','sample');
      app.model.clockOffset += guardFreshFor + 1000;
      for (const [id,link] of Object.entries(app.model.links)) {
        if (id !== 'living-ac' && link.online && !link.awaitingSnapshot) operateSimulator(id,'sample');
      }
    } else if (action === 'guard-sample') {
      if (state.gateway) { toast('请先恢复网关连接。');return; }
      const fixtures = [['entry-lock',{locked:false}],['rice-cooker',{riceMode:'煮饭'}],['living-ac',{}]];
      for (const [id,values] of fixtures) {
        const device = HabitatDevices.find(app.model,id);
        const link = HabitatDevices.link(app.model,device);
        if (!link.online) operateSimulator(id,'online');
        if (link.awaitingSnapshot) operateSimulator(id,'sample');
        HabitatDevices.apply(app.model,device,values,'静默守护演示采样');
        if (id === 'living-ac') operateSimulator(id,'online');
      }
      state.targets = [...guardSampleTargets];
    } else if (action === 'guard-habit-sample') {
      if (!app.model.scenes.some(scene => scene.id === 'guard-away-demo')) {
        const entries = ['living-light','living-floor-lamp'].map(id => ({id,values:{power:false},delay:0}));
        if (!entries.every(entry => canUseControls(HabitatDevices.find(app.model,entry.id),['power']))) return;
        app.model.scenes.push({id:'guard-away-demo',name:'离家照明演示',entries,enabled:true,onlyVacant:false,
          revision:uid(),condition:null,trigger:null,...sceneAppearance('away')});
      }
      toast('可在「场景」运行离家照明演示，再手动打开客厅吸顶灯。');
    }
    save();
  }

  function guardAction(action, id) {
    if (action === 'guard-device') {
      if (canControl(HabitatDevices.find(app.model,id))) selectItem('furniture',id);
      return;
    }
    guardUpdate(function ({state,residents,prefs,events,habits,at}) {
      const pending = state.confirmation?.phase === 'pending' && state.confirmation.actor === app.activeUser;
      if (action === 'guard-home' || action === 'guard-away') {
        if (!residents.includes(app.activeUser)) return;
        const presence = action === 'guard-home' ? 'home' : 'away';
        if (state.presence[app.activeUser] === presence) return;
        state.presence[app.activeUser] = presence;
        guardCheckRoster(state);
        if (residents.every(member => state.presence[member] === 'away')) state.confirmation = {actor:app.activeUser,roster:residents.join(','),phase:'pending'};
      } else if (action === 'guard-confirm' && pending) {
        state.confirmation.phase = 'confirmed';
        state.checks = [];
        for (const id of state.targets) {
          const device = HabitatDevices.find(app.model,id);
          if (!itemEnabled(device)) continue;
          const issue = guardPatrolItem(state,device,at);
          if (issue) state.checks.push({id:'away/'+uid(),deviceId:id,at,label:issue.label,reason:issue.reason});
        }
      } else if (action === 'guard-cancel' && pending) {
        state.confirmation.phase = 'cancelled';
      } else if (['guard-sample','guard-gateway','guard-stale','guard-habit-sample'].includes(action)) {
        guardSimulation(action,state);
      } else {
        const event = [...events,...habits].find(row => row.id === id);
        if (!event) return;
        if (action === 'guard-handle' && event.category === 'away' && event.action && event.result !== '处理中' && event.result !== '已解决') {
          const command = dispatchDevice(event.device.id,event.values,app.activeUser,'assistant',{source:'静默守护 · '+actorName(app.activeUser)});
          if (command.status === 'denied') { toast(command.reason);return; }
          const record = state.checks.find(row => row.id === id);
          record.request = command.id;
          record.result = '处理中';
          save();
        } else if (action === 'guard-ignore') prefs.decisions[id] = 'ignore';
        else if (action === 'guard-later') prefs.decisions[id] = at + guardSnoozeFor;
        else if (action === 'guard-show') {
          delete prefs.decisions[id];
          if (prefs.muted[event.category]) toast('请在提醒设置中开启此类别。');
        } else if (action === 'guard-propose' && event.category === 'habit') {
          prefs.proposals[id] = guardSceneVersion(event.scene);
        } else if (action === 'guard-approve' && isAdmin() && event.category === 'habit' && prefs.proposals[id] === guardSceneVersion(event.scene)) {
          const change = guardHabitChange(event);
          event.scene.entries = change.entries;
          if (!change.entries.length) event.scene.enabled = false;
          event.scene.revision = uid();
          delete prefs.proposals[id];
          save();
          toast('已保存场景新版，下次运行生效。');
        }
        state.prefs[app.activeUser] = prefs;
      }
    });
  }

  return {guardAvailable,guardKey,guardSceneVersion,guardObserve,guardTick,guardMarkup,guardSetting,guardAction};
}
