"""家庭日程采用住宅本地时间（东八区）。original 标识原计划轮次，due 允许只改本次。"""

from datetime import datetime, timedelta
import json
import time

from backend.core.database import new_id
from backend.models import control_store as store
from backend.models.validation import check, number, string, Problem
from backend.services import control, journal, priority, strategy
from backend.services.learning import LOCAL

LABELS = {'scene': '场景计划', 'reserve': '设备预约', 'countdown': '关机倒计时'}


def timestamp(value):
    check(0 < number(value, 'time') < 4102444800, 'time', '日期应在 2100 年之前')
    return value


def next_slot(plan, after):
    days = json.loads(plan['weekdays'])
    if not days:
        return plan['start'] if plan['start'] > after else None
    first = datetime.fromtimestamp(plan['start'], LOCAL)
    day = datetime.fromtimestamp(max(plan['start'], after), LOCAL)
    candidate = datetime.combine(day.date(), first.timetz())
    for offset in range(8):
        slot = candidate + timedelta(days=offset)
        if slot.timestamp() > after + 0.000001 and slot.weekday() in days:
            if plan['end'] is None or slot.timestamp() <= plan['end']:
                return slot.timestamp()
            break
    return None


def restore_schedules(db, house, data):
    # 同屋快照只恢复场景计划。已处理的轮次、当前离家状态和设备预约不回滚。
    now = time.time()
    if 'plans' not in data:
        db.execute("""UPDATE household_plans SET due=NULL,revision=revision+1 WHERE houseId=? AND kind='scene'
            AND target IN (SELECT id FROM retired_scenes) AND due IS NOT NULL""", (house,))
        return
    db.execute("""UPDATE household_plans SET due=NULL,revision=revision+1 WHERE houseId=?
                  AND kind='scene' AND due IS NOT NULL""", (house,))
    versions = {s['id']: s['version'] for s in data['scenes']}
    for plan in data['plans']:
        scene = store.active_scene(db, house, plan['target'])
        if not scene or store.role(db, house, plan['username']) != 'admin':
            continue
        last = db.execute('SELECT MAX(scheduled) FROM plan_occurrences WHERE planId=?', (plan['id'],)).fetchone()[0]
        due, original, once = plan['due'], plan['original'], plan['onceActions']
        if due <= now or last is not None and original <= last:
            due = original = next_slot(plan, max(now, original, last or 0))
            once = None
        elif once:
            override = json.loads(once)
            if override['version'] == versions[plan['target']]:
                override['version'] = scene['version']
                once = json.dumps(override)
        # 计划取消后仍保留原记录，版本号始终向前推进。
        db.execute("""UPDATE household_plans SET due=?,original=?,pausedUntil=?,onceActions=?,revision=revision+1
                      WHERE houseId=? AND id=? AND kind='scene'""",
                   (due, original, plan['pausedUntil'], once, house, plan['id']))


def check_booking(db, house, target, start, end, key):
    conflict = db.execute("""SELECT 1 FROM household_plans WHERE houseId=? AND target=? AND kind='reserve'
        AND id<>? AND due IS NOT NULL AND start<? AND end>?""", (house, target, key, end, start)).fetchone()
    check(not conflict, 'time', '该设备在这个时段已有预约', 409)


def check_scene_slot(db, house, target, due, key):
    check(not store.scene_plan_at(db, house, target, due, key), 'time', '这个场景在该时刻已有计划', 409)
    timer = store.scene_timer(db, target)
    check(not timer or timer['scheduledAt'] != due, 'time', '该时刻已有场景单次定时', 409)


def request_params(kind, body):
    # 保留首次请求的时间参数，重试时不受延长、改期或周期轮转影响。
    if kind == 'countdown':
        seconds = number(body.get('seconds'), 'seconds')
        check(1 <= seconds <= 86400, 'seconds', '倒计时范围为 1 秒至 24 小时')
        return {'seconds': seconds}
    if kind == 'reserve':
        return {'start': timestamp(body['start']) if body.get('start') is not None else None,
                'end': timestamp(body.get('end'))}
    days = body.get('weekdays', [])
    check(isinstance(days, list) and all(type(d) is int and 0 <= d <= 6 for d in days), 'weekdays', '请选择星期')
    return {'start': timestamp(body.get('start')), 'weekdays': sorted(set(days)),
            'end': timestamp(body['end']) if days and body.get('end') is not None else None}


def create(db, info, body):
    house, user = info['houseId'], info['username']
    now = time.time()
    kind, target = string(body.get('kind'), 'kind'), string(body.get('target'), 'target')
    check(kind in LABELS, 'kind', '未知计划类型')
    key = string(body.get('requestId'), 'requestId') if body.get('requestId') else new_id('plan')
    check(key.isascii() and key.replace('-', '').isalnum() and len(key) <= 100, 'requestId', '计划编号无效')
    params = request_params(kind, body)
    prior = db.execute('SELECT * FROM household_plans WHERE id=?', (key,)).fetchone()
    if prior:
        check((prior['houseId'], prior['username'], prior['kind'], prior['target']) == (house, user, kind, target),
              'requestId', '该请求编号已使用', 409)
        check(prior['requestParams'] and json.loads(prior['requestParams']) == params,
              'requestId', '该请求已处理，请刷新并核对原计划后再修改', 409)
        return {'id': key}
    days, end, mapping = params.get('weekdays', []), params.get('end'), None
    if kind == 'scene':
        check(info['role'] == 'admin', 'role', '需要管理员权限', 403)
        scene = store.active_scene(db, house, target)
        check(scene, 'target', '场景不存在', 404)
        name = scene['name']
        start = params['start']
        due = next_slot(dict(start=start, end=end, weekdays=json.dumps(days)), now)
        check(due, 'time', '设置范围内没有未来的执行时间')
        check_scene_slot(db, house, target, due, key)
    else:
        row = control.device_row(db, house, target)
        caps = control.allowed(db, row, user)
        check(caps, 'target', '没有设备权限', 403)
        control.check_configuration_device(db, house, target)
        mapping = store.route(db, house, target)['id']
        name = row['name']
        if kind == 'reserve':
            start = max(now, params['start'] or now)
            due = end
            check(end > start, 'end', '结束时间须晚于开始时间')
            check_booking(db, house, target, start, end, key)
        else:
            control.values_ok(caps, {'power': False}, True)
            start = now
            due = now + params['seconds']
            check(not db.execute("""SELECT 1 FROM household_plans WHERE houseId=? AND target=?
                AND kind='countdown' AND due IS NOT NULL""", (house, target)).fetchone(), 'target', '该设备已有倒计时', 409)
    db.execute('''INSERT INTO household_plans(id,houseId,username,kind,target,start,end,weekdays,due,original,mapping,requestParams)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''', (key, house, user, kind, target, start, end, json.dumps(days), due, due, mapping, json.dumps(params)))
    journal.record(db, house, user, 'plan', '创建' + LABELS[kind] + ' · ' + name, device=target if mapping else None)
    return {'id': key}


def run(db, plan, now, skipped=None):
    house, user, target, kind = (plan[k] for k in ('houseId', 'username', 'target', 'kind'))
    link = None
    device = None if kind == 'scene' else target
    scene = store.active_scene(db, house, target) if not device else None
    title = LABELS[kind] + (' · ' + scene['name'] if scene else '')
    status, detail = 'skipped', skipped
    if not skipped:
        try:
            if kind == 'scene':
                check(scene and store.role(db, house, user) == 'admin', 'role', '场景或设置者资格已失效', 403)
                if store.claim_timer(db, {'sceneId': target, 'scheduledAt': plan['due']}):
                    once = json.loads(plan['onceActions']) if plan['onceActions'] else None
                    if once:
                        check(once['version'] == scene['version'], 'scene', '场景版本变化，本次临时动作失效', 409)
                    result = strategy.run_scene(db, house, user, target, 'schedule', once['actions'] if once else None)
                    if isinstance(result, Problem):
                        raise result
                    link = result['id']
                    status, detail = 'submitted', '已提交，结果见场景记录'
                else:
                    detail = '该时刻已运行'
            elif kind == 'countdown':
                route = store.route(db, house, target)
                check(route and route['id'] == plan['mapping'], 'mapping', '设备关联已变化', 409)
                detail = priority.conflict(db, house, target, 'countdown')
                if not detail:
                    command = control.dispatch(db, house, user, target, new_id('countdown'), {'power': False}, source='countdown')
                    status, detail, link = 'submitted', '已提交关机', command['id']
            else:
                status, detail = 'ok', '预约结束'
        except Problem as problem:
            status, detail = 'denied', str(problem)
    db.execute('INSERT INTO plan_occurrences VALUES (?,?,?,?,?,?)',
               (plan['id'], plan['original'], now, status, detail, link))
    journal.record(db, house, user, 'plan', title + ' · ' + detail, status, device, link)
    following = next_slot(plan, max(now, plan['original'])) if kind == 'scene' else None
    db.execute('''UPDATE household_plans SET due=?,original=?,revision=revision+1,onceActions=NULL WHERE id=?''',
               (following, following, plan['id']))


def advance(db, after, now):
    for plan in db.execute('SELECT * FROM household_plans WHERE due<=? ORDER BY due,id', (now,)).fetchall():
        skip = None
        if plan['due'] <= after:
            skip = '服务停机期间错过，已跳过'
        elif plan['pausedUntil'] and plan['due'] < plan['pausedUntil']:
            skip = '计划暂停中'
        run(db, plan, now, skip)


def change(db, info, key, body):
    house, user = info['houseId'], info['username']
    plan = db.execute('SELECT * FROM household_plans WHERE houseId=? AND id=?', (house, key)).fetchone()
    check(plan and plan['due'] and plan['revision'] == body.get('revision'), 'plan', '计划已更新，请刷新后重试', 409)
    check(info['role'] == 'admin' or plan['username'] == user and plan['kind'] != 'scene', 'role', '没有管理权限', 403)
    action = body.get('action')
    now = time.time()
    due, end, pause, once = (plan[k] for k in ('due', 'end', 'pausedUntil', 'onceActions'))
    check(due > now, 'plan', '该时刻已过，请刷新后重试', 409)
    if action == 'cancel':
        due = None
        message = '取消'
    elif plan['kind'] == 'scene':
        if action in ('skip', 'early'):
            if action == 'early':
                check(not pause or pause <= now, 'plan', '请先恢复已暂停的计划', 409)
            run(db, plan, now, '仅跳过本次' if action == 'skip' else None)
            return {'updated': True}
        if action == 'pause':
            pause = timestamp(body.get('until'))
            check(pause > now, 'until', '请选择将来的恢复时间')
            message = '暂停'
        elif action == 'resume':
            pause, message = None, '恢复'
        elif action == 'adjust':
            due = timestamp(body.get('due'))
            following = next_slot(plan, plan['original'])
            check(due > now and (following is None or due < following) and (end is None or due <= end),
                  'due', '请在下一轮之前选择有效的将来时刻')
            check_scene_slot(db, house, plan['target'], due, key)
            scene = store.active_scene(db, house, plan['target'])
            check(scene and scene['version'] == body.get('version'), 'scene', '场景已修改，请刷新', 409)
            actions = json.loads(scene['actions'])
            selected = body.get('selected')
            check(isinstance(selected, list) and selected and all(type(i) is int and 0 <= i < len(actions) for i in selected),
                  'selected', '本次至少保留一个动作')
            filtered = [a for i, a in enumerate(actions) if i in selected]
            once = json.dumps({'version': scene['version'], 'actions': filtered}) if filtered != actions else None
            message = '调整下一轮'
        else:
            check(False, 'action', '未知计划操作')
    else:
        check(action == 'extend', 'action', '未知设备计划操作')
        seconds = number(body.get('seconds'), 'seconds')
        check(0 < seconds <= 86400, 'seconds', '延长时间应在一天以内')
        due += seconds
        if plan['kind'] == 'reserve':
            end = due
            check_booking(db, house, plan['target'], plan['start'], end, key)
        message = '延长'
    db.execute('''UPDATE household_plans SET due=?,end=?,pausedUntil=?,onceActions=?,revision=revision+1 WHERE id=?''',
               (due, end, pause, once, key))
    journal.record(db, house, user, 'plan', message + LABELS[plan['kind']], device=plan['target'] if plan['mapping'] else None)
    return {'updated': True}


def agenda(db, info):
    house, user = info['houseId'], info['username']
    admin = info['role'] == 'admin'
    now = time.time()
    items = []
    for row in db.execute('SELECT * FROM household_plans WHERE houseId=? AND due IS NOT NULL ORDER BY due', (house,)):
        plan = dict(row)
        plan.pop('requestParams')
        target = plan['target']
        plan['weekdays'] = json.loads(row['weekdays'])
        plan['editable'] = admin or user == plan['username'] and plan['kind'] != 'scene'
        if plan['kind'] == 'scene':
            scene = store.active_scene(db, house, target)
            if not scene or not control.can_run(db, house, user, target):
                continue
            plan['name'] = scene['name']
            if admin:
                plan['actions'] = json.loads(scene['actions'])
                plan['version'] = scene['version']
                plan['selection'] = json.loads(plan['onceActions'])['actions'] if plan['onceActions'] else plan['actions']
                plan['conflicts'] = sorted({reason for a in plan['selection'] if (reason := priority.conflict(
                    db, house, a['deviceId'], 'scene-schedule', target, plan['due'] + a.get('delay', 0)))})
        else:
            device = store.find_device(db, house, target)
            if not device or not control.allowed(db, device, user):
                continue
            plan['name'] = device['name']
            if plan['kind'] == 'countdown':
                reason = priority.conflict(db, house, target, 'countdown', now=plan['due'])
                plan['conflicts'] = [reason] if reason else []
        plan.pop('onceActions')
        plan.pop('mapping')
        items.append(plan)
    for timer in store.due_timers(db, now, 4102444800):
        target = timer['sceneId']
        if timer['houseId'] == house and control.can_run(db, house, user, target):
            scene = store.active_scene(db, house, target)
            items.append(dict(id=target, target=target, name=scene['name'], kind='legacy', weekdays=[],
                              due=timer['scheduledAt'], username=timer['username']))
    return {'items': sorted(items, key=lambda p: p['start'] if p['kind'] == 'reserve' else p['due']),
            'away': bool(priority.active_trip(db, house))}
