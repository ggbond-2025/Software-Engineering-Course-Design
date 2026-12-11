"""同屋离家确认、只读巡检和按原回执核实。"""

import json
import time

from backend.core.database import new_id
from backend.models import control_store as store
from backend.models.validation import boolean, check, fields, number
from backend.services import control

DEFAULTS = {"entryId": None, "devices": [], "freshnessSeconds": 300}
KINDS = ("unlocked", "running", "unknown", "command", "scene")
SNOOZE_SECONDS = 30


def configuration(db, house):
    row = db.execute("SELECT data FROM guard_config WHERE houseId=?", (house,)).fetchone()
    return json.loads(row["data"]) if row else DEFAULTS.copy()


def configure(db, house, user, payload):
    fields(payload, DEFAULTS, "guard")
    saved = configuration(db, house)
    config = dict(DEFAULTS, **payload)
    check(1 <= number(config["freshnessSeconds"], "freshnessSeconds") <= 86400,
          "freshnessSeconds", "确认值有效期须为 1 至 86400 秒")
    devices = config["devices"]
    check(isinstance(devices, list) and len(devices) <= 100 and all(isinstance(d, str) for d in devices),
          "devices", "请选择本屋需关注的设备")
    config["devices"] = list(dict.fromkeys(devices))
    for device in config["devices"]:
        if device not in saved["devices"]:
            control.check_configuration_device(db, house, device, require_enabled=False)
    entry = config["entryId"]
    check(entry is None or isinstance(entry, str), "entryId", "请选择本屋的入户门锁")
    if entry and entry != saved["entryId"]:
        control.check_configuration_device(db, house, entry, "entryId", require_enabled=False)
        row = control.device_row(db, house, entry)
        check("locked" in control.allowed(db, row, user), "entryId", "请选择本屋的入户门锁")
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
    previous = roster(db, house)
    check(user in previous, "status", "只能标记本人", 403)
    db.execute("INSERT OR REPLACE INTO member_presence VALUES (?,?,?,?)", (house, user, previous[user][0], status))
    members = roster(db, house)
    gate = confirmation(db, house, previous)
    if status == "home":
        db.execute("DELETE FROM departure_confirmations WHERE houseId=?", (house,))
    elif all(state == "away" for _, state in members.values()) and (
            not gate or gate["status"] == "cancelled" and gate["username"] == user):
        db.execute("INSERT OR REPLACE INTO departure_confirmations VALUES (?,?,?,?,'pending')",
                   (house, new_id("departure"), user, roster_key(db, house, members)))


def visible_event(db, house, user, event):
    row = store.find_device(db, house, event["deviceId"])
    caps = control.allowed(db, row, user) if row else {}
    if not caps or event["kind"] == "unlocked" and "locked" not in caps:
        return None
    if event["kind"] == "running" and not ("power" in caps or "riceMode" in caps):
        return None
    return row


def observe(db, house, device, kind, reason, now, at, inspection=None):
    pending = db.execute(
        """SELECT id FROM guard_events WHERE houseId=? AND deviceId=? AND kind=? AND solvedAt IS NULL
        ORDER BY at DESC LIMIT 1""", (house, device, kind),
    ).fetchone()
    if pending:
        db.execute("""UPDATE guard_events SET reason=?,confirmedAt=?,inspectionId=COALESCE(?,inspectionId)
                   WHERE id=?""", (reason, at, inspection, pending["id"]))
        return
    db.execute(
        """INSERT INTO guard_events(id,houseId,deviceId,kind,reason,at,confirmedAt,inspectionId)
        VALUES (?,?,?,?,?,?,?,?)""", (new_id("event"), house, device, kind, reason, now, at, inspection),
    )


def scan(db, house, inspection, now):
    config = configuration(db, house)
    devices = dict.fromkeys([config["entryId"], *config["devices"]])
    for device in devices:
        if not device:
            continue
        row = store.find_device(db, house, device)
        if not row or row["removedAt"] or not row["enabled"]:
            continue
        route = store.route(db, house, device)
        state = store.last_state(db, house, device)
        at = state["at"] if state else None
        if not control.ready(route) or not at or at < now - config["freshnessSeconds"]:
            reason = "设备离线" if not control.listed(route) else "等待本次快照" if not control.ready(route) else "最后确认值已过期"
            observe(db, house, device, "unknown", reason, now, at, inspection)
            continue
        values = json.loads(state["state"])
        if inspection and device == config["entryId"] and values.get("locked") is False:
            observe(db, house, device, "unlocked", "入户门未锁", now, at, inspection)
        if inspection and device in config["devices"] and (values.get("riceMode") == "煮饭" or
                values.get("cookingStage") == "工作" or values.get("power") is True):
            observe(db, house, device, "running", "设备仍在运行", now, at, inspection)


def confirm(db, house, user, token, approved):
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
        return {"cancelled": True}
    now = time.time()
    db.execute("INSERT INTO guard_inspections VALUES (?,?,?,?)", (gate["id"], house, user, now))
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


def dashboard(db, house, user, admin):
    now = time.time()
    members = roster(db, house)
    gate = confirmation(db, house, members)
    modes = settings(db, house, user)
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
        events.append(dict(entry, name=device["name"], reminded=reminded, priority=mode == "priority",
                           canHandle=remediation(event["kind"], device_caps) is not None))
    return {"presence": {name: value[1] for name, value in members.items()},
            "confirmation": gate["id"] if gate and gate["username"] == user and gate["status"] == "pending" else None,
            "departureStatus": gate["status"] if gate else "waiting",
            "inspection": dict(row) if (row := db.execute(
                "SELECT id,at,username FROM guard_inspections WHERE houseId=? ORDER BY at DESC LIMIT 1", (house,),
            ).fetchone()) else None,
            "config": configuration(db, house) if admin else None,
            "settings": modes, "events": sorted(events, key=lambda item: not item["priority"])}


def advance(db, now):
    for row in db.execute("SELECT houseId FROM guard_config").fetchall():
        house = row["houseId"]
        scan(db, house, None, now)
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
