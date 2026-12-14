"""同屋离家确认、只读巡检和按原回执核实。"""

import json
import time

from backend.core.database import new_id
from backend.models import control_store as store
from backend.models.validation import boolean, check, fields, number
from backend.services import control, journal, priority
from backend.services.learning import LOCAL
from datetime import datetime

DEFAULTS = {"entryId": None, "devices": [], "freshnessSeconds": 300}
KINDS = ("unlocked", "running", "unknown", "command", "scene")
SNOOZE_SECONDS = 30


def configuration(db, house):
    row = db.execute("SELECT data FROM guard_config WHERE houseId=?", (house,)).fetchone()
    return json.loads(row["data"]) if row else DEFAULTS.copy()


def configure(db, house, user, payload):
    fields(payload, DEFAULTS, "guard")
    config = dict(DEFAULTS, **payload)
    check(1 <= number(config["freshnessSeconds"], "freshnessSeconds") <= 86400,
          "freshnessSeconds", "确认值有效期须为 1 至 86400 秒")
    devices = config["devices"]
    check(isinstance(devices, list) and len(devices) <= 100 and all(isinstance(d, str) for d in devices),
          "devices", "请选择本屋需关注的设备")
    config["devices"] = list(dict.fromkeys(devices))
    for device in config["devices"]:
        row = control.device_row(db, house, device)
        check(not row["removedAt"], "deviceId", "目标设备已移除")
    if config["entryId"]:
        row = control.device_row(db, house, config["entryId"])
        check(not row["removedAt"] and "locked" in control.allowed(db, row, user),
              "entryId", "请选择本屋的入户门锁")
    journal.record(db, house, user, 'guard', '更新巡检目标')
    db.execute("INSERT OR REPLACE INTO guard_config VALUES (?,?)", (house, json.dumps(config)))
    return config


def roster(db, house):
    result = db.execute(
        """SELECT m.username,COALESCE((
            SELECT MAX(a.seq) FROM access_changes a WHERE a.houseId=m.houseId
            AND a.kind='membership' AND a.target=m.username AND a.value='null'
        ),0) AS incarnation,p.status, p.incarnation AS observed
        FROM memberships m LEFT JOIN member_presence p USING(houseId,username)
        WHERE m.houseId=? ORDER BY m.username""", (house,),
    )
    return {row["username"]: [row["incarnation"], row["status"] if row["observed"] == row["incarnation"] else "unknown"]
            for row in result}


def roster_key(db, house, members):
    version = db.execute("SELECT MAX(seq) FROM access_changes WHERE houseId=? AND kind='membership'", (house,)).fetchone()[0]
    return json.dumps([version, members], sort_keys=True)


def confirmation(db, house, members):
    row = db.execute("SELECT * FROM departure_confirmations WHERE houseId=?", (house,)).fetchone()
    if row and row["roster"] == roster_key(db, house, members):
        return row
    return None


def mark(db, house, user, status):
    check(status in ("home", "away"), "status", "请选择在家或离家")
    trip = priority.active_trip(db, house)
    previous = roster(db, house)
    check(user in previous, "status", "只能标记本人", 403)
    db.execute("INSERT OR REPLACE INTO member_presence VALUES (?,?,?,?)", (house, user, previous[user][0], status))
    members = roster(db, house)
    gate = confirmation(db, house, previous)
    journal.record(db, house, user, 'guard', '标记在家' if status == 'home' else '标记离家')
    if status == "home":
        if trip:
            db.execute('UPDATE guard_trips SET ended=? WHERE id=?', (time.time(), trip['id']))
            journal.record(db, house, user, 'guard', '已归家，结束守护并恢复后续计划')
        db.execute("DELETE FROM departure_confirmations WHERE houseId=?", (house,))
    elif not trip and all(state == "away" for _, state in members.values()) and (
            not gate or gate["status"] == "cancelled" and gate["username"] == user):
        db.execute("INSERT OR REPLACE INTO departure_confirmations VALUES (?,?,?,?,'pending')",
                   (house, new_id("departure"), user, roster_key(db, house, members)))


def visible_event(db, house, user, event):
    row = store.find_device(db, house, event["deviceId"])
    caps = control.allowed(db, row, user) if row else {}
    if not caps or row["removedAt"] or event["kind"] == "unlocked" and "locked" not in caps:
        return None
    if event["kind"] == "running" and not ("power" in caps or "riceMode" in caps):
        return None
    return row


def observe(db, house, device, kind, reason, now, at, inspection=None):
    pending = db.execute(
        """SELECT id FROM guard_events WHERE houseId=? AND deviceId=? AND kind=? AND solvedAt IS NULL
        AND (? IS NULL OR inspectionId IS NULL OR inspectionId=?)
        ORDER BY at DESC LIMIT 1""", (house, device, kind, inspection, inspection),
    ).fetchone()
    if pending:
        db.execute("""UPDATE guard_events SET reason=?,confirmedAt=?,inspectionId=COALESCE(?,inspectionId)
                   WHERE id=?""", (reason, at, inspection, pending["id"]))
        return
    db.execute(
        """INSERT INTO guard_events(id,houseId,deviceId,kind,reason,at,confirmedAt,inspectionId)
        VALUES (?,?,?,?,?,?,?,?)""", (new_id("event"), house, device, kind, reason, now, at, inspection),
    )


def confirmed_state(db, house, device, config, now):
    route = store.route(db, house, device)
    state = store.last_state(db, house, device)
    at = state['at'] if state else None
    if not control.listed(route):
        return {}, at, '设备离线'
    if not control.ready(route) or not state or state['mapping'] != route['id'] or state['connection'] != route['connection']:
        return {}, at, '等待本次快照'
    if not at or at < now - config['freshnessSeconds']:
        return {}, at, '最后确认值已过期'
    return json.loads(state['state']), at, None


def running_device(values):
    return values.get('riceMode') == '煮饭' or values.get('cookingStage') == '工作' or values.get('power') is True


def is_target(config, kind, device):
    if kind == 'running':
        return device in config['devices']
    if kind == 'unlocked':
        return device == config['entryId']
    if kind == 'unknown':
        return device == config['entryId'] or device in config['devices']
    return True  # 命令和场景失败提醒独立于巡检清单。


def scan(db, house, inspection, now):
    config = configuration(db, house)
    trip = priority.active_trip(db, house)
    devices = dict.fromkeys([config["entryId"], *config["devices"]])
    for device in devices:
        if not device:
            continue
        row = store.find_device(db, house, device)
        if not row or row["removedAt"] or not row["enabled"]:
            continue
        values, at, reason = confirmed_state(db, house, device, config, now)
        if reason:
            observe(db, house, device, "unknown", reason, now, at, inspection)
            continue
        # 关联处理请求的事件必须等待原回执。其他事件可由新快照解除。
        running = running_device(values)
        for kind, resolved in [('unknown', True), ('running', not running), ('unlocked', values.get('locked') is True)]:
            if resolved:
                db.execute("""UPDATE guard_events SET solvedAt=? WHERE houseId=? AND deviceId=? AND kind=?
                    AND commandId IS NULL AND solvedAt IS NULL""", (now, house, device, kind))
        if inspection and device == config["entryId"] and values.get("locked") is False:
            observe(db, house, device, "unlocked", "入户门未锁", now, at, inspection)
        if inspection and device in config['devices'] and running and not priority.retained(db, trip, 'device', device):
            observe(db, house, device, "running", "设备仍在运行", now, at, inspection)


def confirm(db, house, user, token, approved, expected=None, scenes=None):
    boolean(approved, "approved")
    gate = confirmation(db, house, roster(db, house))
    check(gate and gate["username"] == user and gate["id"] == token,
          "confirmation", "离家确认已失效或须由最后一位标记者办理", 409)
    if gate["status"] == "confirmed" and approved:
        return {"inspectionId": gate["id"]}
    check(gate["status"] == "pending", "confirmation", "此轮确认已结束", 409)
    db.execute("UPDATE departure_confirmations SET status=? WHERE houseId=?",
               ("confirmed" if approved else "cancelled", house))
    if not approved:
        journal.record(db, house, user, 'guard', '取消本轮离家确认')
        return {"cancelled": True}
    now = time.time()
    db.execute("INSERT INTO guard_inspections VALUES (?,?,?,?)", (gate["id"], house, user, now))
    if expected is not None:
        check(now < number(expected, 'expected') < 4102444800, 'expected', '请选择将来的预计归家时间')
    check(not priority.active_trip(db, house), 'confirmation', '本屋已有离家守护', 409)
    db.execute('INSERT INTO guard_trips VALUES (?,?,NULL)', (token, expected))
    journal.record(db, house, user, 'guard', '确认全家离开，开始持续巡检')
    if scenes:
        check(isinstance(scenes, list), 'scenes', '请选择场景')
        for scene in scenes:
            choose(db, house, user, token, 'scene', scene, True)
    scan(db, house, gate["id"], now)
    return {"inspectionId": gate["id"]}


def remediation(kind, caps):
    if kind == "unlocked" and "locked" in caps:
        return {"locked": True}
    if kind == "running":
        if "riceMode" in caps:
            return {"riceMode": "待机"}
        if "power" in caps:
            return {"power": False}
    return None


def handle(db, house, user, key):
    event = db.execute("SELECT * FROM guard_events WHERE id=? AND houseId=?", (key, house)).fetchone()
    row = visible_event(db, house, user, event) if event else None
    check(row, "event", "当前账号无权处理此事件", 403)
    values = remediation(event["kind"], control.allowed(db, row, user))
    check(values and not event["solvedAt"], "event", "此事件没有待执行的处理动作", 409)
    config = configuration(db, house)
    check(is_target(config, event['kind'], event['deviceId']),
          'device', '巡检目标已修改', 409)
    if event['kind'] in ('running', 'unlocked'):
        trip = priority.active_trip(db, house)
        check(trip and event['inspectionId'] == trip['id'] and not priority.retained(db, trip, 'device', event['deviceId']),
              'event', '本轮离家已结束或已保留该设备', 409)
    state, _, reason = confirmed_state(db, house, event['deviceId'], config, time.time())
    check(not reason and (running_device(state) if event['kind'] == 'running' else state.get('locked') is False),
          'device', reason or '设备状态已变化，请刷新', 409)
    prior = store.command_receipt(db, event["commandId"])
    check(not prior or prior["status"] not in ("pending", "sent"), "event", "正在等待原请求回报", 409)
    command = control.dispatch(db, house, user, event["deviceId"], new_id("guard"), values, source="guard")
    db.execute("UPDATE guard_events SET commandId=? WHERE id=?", (command["id"], key))
    return command


def settle(db, house, now):
    for event in db.execute("""SELECT * FROM guard_events WHERE houseId=? AND solvedAt IS NULL
                            AND commandId IS NOT NULL""", (house,)).fetchall():
        command = store.command_receipt(db, event["commandId"])
        desired = json.loads(command["data"])
        if not store.receipt_matches(command, desired):
            continue
        route = store.route(db, house, event["deviceId"])
        if not control.ready(route) or route["id"] != command["mapping"] or route["connection"] != command["connection"]:
            continue
        state = store.last_state(db, house, event["deviceId"])
        if state and state["mapping"] == route["id"] and state["connection"] == route["connection"]:
            values = json.loads(state["state"])
            if all(values.get(key) == value for key, value in desired.items()):
                db.execute("UPDATE guard_events SET solvedAt=? WHERE id=?", (now, event["id"]))


def remind(db, house, user, payload):
    now = time.time()
    if "category" in payload:
        category = payload["category"]
        setting = payload.get("mode")
        check(category in KINDS and setting in ("normal", "off", "priority"), "category", "无效提醒设置")
        modes = settings(db, house, user)
        modes[category] = setting
        db.execute("INSERT OR REPLACE INTO guard_reminder_settings VALUES (?,?,?)", (house, user, json.dumps(modes)))
        return
    key, action = payload.get("eventId"), payload.get("action")
    event = db.execute("SELECT * FROM guard_events WHERE id=? AND houseId=?", (key, house)).fetchone()
    check(event and visible_event(db, house, user, event), "event", "无权查看此事件", 403)
    check(action in ("ignore", "snooze", "show"), "action", "无效提醒操作")
    db.execute("INSERT OR REPLACE INTO guard_reminders VALUES (?,?,?,?,?)",
               (house, user, key, now + SNOOZE_SECONDS if action == "snooze" else None, action == "ignore"))


def settings(db, house, user):
    row = db.execute("SELECT data FROM guard_reminder_settings WHERE houseId=? AND username=?", (house, user)).fetchone()
    return json.loads(row["data"]) if row else {}


def departure_hint(db, house, user, now):
    # 只提示本人，历史依据为本人主动标记离家的时间。一天最多计一个样本。
    today = datetime.fromtimestamp(now, LOCAL)
    recent = db.execute("""SELECT at FROM household_events WHERE houseId=? AND username=? AND category='guard'
                          AND detail='标记离家' AND at>=? ORDER BY at DESC LIMIT 100""", (house, user, now - 60 * 86400))
    matches = set()
    for row in recent:
        at = datetime.fromtimestamp(row['at'], LOCAL)
        if at.date() == today.date():
            return None
        if (at.weekday() < 5) == (today.weekday() < 5) and abs((at.hour-today.hour)*60 + at.minute-today.minute) <= 20:
            matches.add(at.date())
    if len(matches) < 3:
        return None
    count = 0
    for key in configuration(db, house)['devices']:
        device = visible_event(db, house, user, {'deviceId': key, 'kind': 'running'})
        state = store.last_state(db, house, key)
        if device and state and json.loads(state['state']).get('power') is True:
            count += 1
    return {'days': len(matches), 'running': count}


def dashboard(db, house, user, admin):
    now = time.time()
    members = roster(db, house)
    gate = confirmation(db, house, members)
    modes = settings(db, house, user)
    trip = priority.active_trip(db, house)
    config = configuration(db, house)
    events = []
    for event in db.execute(
        """SELECT e.*,c.status AS commandStatus,p.ignored,p.snoozedUntil,r.name AS room
        FROM guard_events e LEFT JOIN commands c ON c.id=e.commandId
        LEFT JOIN guard_reminders p ON p.houseId=e.houseId AND p.eventId=e.id AND p.username=?
        LEFT JOIN devices d ON d.houseId=e.houseId AND d.deviceId=e.deviceId
        LEFT JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
        LEFT JOIN rooms r ON r.houseId=f.houseId AND r.roomId=f.roomId
        WHERE e.houseId=? ORDER BY e.at DESC LIMIT 100""", (user, house),
    ):
        device = visible_event(db, house, user, event)
        if not device:
            continue
        mode = modes.get(event["kind"], "normal")
        reminded = not event["ignored"] and (event["snoozedUntil"] or 0) <= now and mode != "off"
        device_caps = control.allowed(db, device, user)
        entry = {key: event[key] for key in ("id", "deviceId", "kind", "reason", "room", "at", "confirmedAt",
                                             "inspectionId", "commandStatus", "solvedAt")}
        tracked = is_target(config, event['kind'], event['deviceId'])
        current = bool(tracked and trip and event['inspectionId'] == trip['id'])
        archived = not tracked or (event['kind'] in ('running', 'unlocked') and not current)
        if archived:
            reminded = False
        actionable = current and not event['solvedAt'] and event['kind'] in ('running', 'unlocked')
        if actionable:
            state, _, reason = confirmed_state(db, house, event['deviceId'], config, now)
            actionable = not reason and (running_device(state) if event['kind'] == 'running' else state.get('locked') is False)
            if not actionable and not event['commandId']:
                current = reminded = False
        kept = current and event['kind'] == 'running' and priority.retained(db, trip, 'device', event['deviceId'])
        events.append(dict(entry, name=device['name'], reminded=reminded and not kept, priority=mode == 'priority',
                           current=current, archived=archived, kept=kept, canHandle=actionable and not kept and remediation(event['kind'], device_caps) is not None))
    scenes = [dict(row, kept=priority.retained(db, trip, 'scene', row['id']))
              for row in store.house_scenes(db, house)] if admin else []
    kept = [row['target'] for row in db.execute("SELECT target FROM guard_choices WHERE inspectionId=? AND kind='device'",
            (trip['id'],)) if visible_event(db, house, user, {'deviceId': row['target'], 'kind': 'running'})] if trip else []
    hint = departure_hint(db, house, user, now) if not trip and members[user][1] != 'away' else None
    return {'hint': hint, 'trip': dict(trip) if trip else None, 'scenes': scenes, 'kept': kept, 'presence': {name: value[1] for name, value in members.items()},
            "confirmation": gate["id"] if gate and gate["username"] == user and gate["status"] == "pending" else None,
            "departureStatus": gate["status"] if gate else "waiting",
            "inspection": dict(row) if (row := db.execute(
                "SELECT id,at,username FROM guard_inspections WHERE houseId=? ORDER BY at DESC LIMIT 1", (house,),
            ).fetchone()) else None,
            "config": config if admin else None,
            "settings": modes, "events": sorted(events, key=lambda item: not item["priority"])}


def advance(db, now):
    for row in db.execute("SELECT houseId FROM guard_config").fetchall():
        house = row["houseId"]
        trip = priority.active_trip(db, house)
        scan(db, house, trip['id'] if trip else None, now)
        settle(db, house, now)
    faults = db.execute(
        """SELECT id,houseId,deviceId,status,'command' AS kind FROM commands
        WHERE created>? AND status IN ('failed','timeout')
        UNION ALL
        SELECT a.id,r.houseId,a.deviceId,a.status,'scene' AS kind FROM scene_actions a JOIN scene_runs r ON r.id=a.runId
        WHERE a.due<=? AND a.due>? AND a.status IN ('failed','denied','timeout')""",
        (now - 600, now, now - 600),
    ).fetchall()
    for fault in faults:
        added = db.execute("INSERT OR IGNORE INTO guard_observed VALUES (?,?)", (fault["id"], fault["status"]))
        if added.rowcount:
            state = store.last_state(db, fault["houseId"], fault["deviceId"])
            basis = "设备命令" if fault["kind"] == "command" else "场景动作"
            outcome = {"failed": "执行失败", "denied": "已拦截", "timeout": "超时未确认"}[fault["status"]]
            observe(db, fault["houseId"], fault["deviceId"], fault["kind"], basis + outcome,
                    now, state["at"] if state else None)


def choose(db, house, user, token, kind, target, keep):
    trip = priority.active_trip(db, house)
    check(trip and trip['id'] == token, 'trip', '本轮守护已结束', 409)
    boolean(keep, 'keep')
    check(isinstance(target, str) and kind in ('device', 'scene'), 'target', '请选择本轮目标')
    if kind == 'scene':
        check(store.role(db, house, user) == 'admin', 'role', '仅限管理员调整场景', 403)
        row = store.active_scene(db, house, target)
        check(row, 'scene', '场景不存在', 404)
    else:
        row = visible_event(db, house, user, {'deviceId': target, 'kind': 'running'})
        check(row, 'device', '无设备权限', 403)
        if keep:
            check(is_target(configuration(db, house), 'running', target), 'device', '巡检目标已修改', 409)
            event = db.execute("""SELECT * FROM guard_events WHERE inspectionId=? AND deviceId=? AND kind='running'
                                  AND solvedAt IS NULL""", (token, target)).fetchone()
            check(event and not store.pending_command(db, house, target), 'device', '请先核对当前设备状态', 409)
    if keep:
        db.execute('INSERT OR IGNORE INTO guard_choices VALUES (?,?,?,?)', (token, kind, target, user))
    else:
        db.execute('DELETE FROM guard_choices WHERE inspectionId=? AND kind=? AND target=?', (token, kind, target))
    journal.record(db, house, user, 'guard', ('本次保留 · ' if keep else '取消保留 · ') + row['name'],
                   device=target if kind == 'device' else None)
    return {'updated': True}
