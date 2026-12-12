"""同屋离家确认、只读巡检和按原回执核实。"""

import json
import time

from backend.core.database import new_id
from backend.models import control_store as store
from backend.models import guardian_store
from backend.models.validation import boolean, check, fields, number
from backend.services import control

DEFAULTS = {"entryId": None, "devices": [], "freshnessSeconds": 300}
KINDS = ("unlocked", "running", "unknown", "command", "scene")
SNOOZE_SECONDS = 30


def configuration(db, house):
    row = guardian_store.configuration(db, house)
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
    guardian_store.save_configuration(db, house, json.dumps(config))
    return config


def roster(db, house):
    result = guardian_store.members(db, house)
    return {row["username"]: [row["incarnation"], row["status"] if row["observed"] == row["incarnation"] else "unknown"]
            for row in result}


def roster_key(db, house, members):
    version = guardian_store.membership_version(db, house)[0]
    return json.dumps([version, members], sort_keys=True)


def confirmation(db, house, members):
    row = guardian_store.confirmation(db, house)
    if row and row["roster"] == roster_key(db, house, members):
        return row
    return None


def mark(db, house, user, status):
    check(status in ("home", "away"), "status", "请选择在家或离家")
    previous = roster(db, house)
    check(user in previous, "status", "只能标记本人", 403)
    guardian_store.save_presence(db, house, user, previous[user][0], status)
    members = roster(db, house)
    gate = confirmation(db, house, previous)
    if status == "home":
        guardian_store.clear_confirmation(db, house)
    elif all(state == "away" for _, state in members.values()) and (
            not gate or gate["status"] == "cancelled" and gate["username"] == user):
        guardian_store.start_confirmation(db, house, new_id("departure"), user, roster_key(db, house, members))


def visible_event(db, house, user, event):
    row = store.find_device(db, house, event["deviceId"])
    caps = control.allowed(db, row, user) if row else {}
    if not caps or event["kind"] == "unlocked" and "locked" not in caps:
        return None
    if event["kind"] == "running" and not ("power" in caps or "riceMode" in caps):
        return None
    return row


def observe(db, house, device, kind, reason, now, at, inspection=None):
    pending = guardian_store.pending_event(db, house, device, kind)
    if pending:
        guardian_store.update_event(db, reason, at, inspection, pending["id"])
        return
    guardian_store.create_event(db, new_id("event"), house, device, kind, reason, now, at, inspection)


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
    guardian_store.update_confirmation(db, "confirmed" if approved else "cancelled", house)
    if not approved:
        return {"cancelled": True}
    now = time.time()
    guardian_store.inspect(db, gate["id"], house, user, now)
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
    event = guardian_store.event(db, key, house)
    row = visible_event(db, house, user, event) if event else None
    check(row, "event", "当前账号无权处理此事件", 403)
    values = remediation(event["kind"], control.allowed(db, row, user))
    check(values and not event["solvedAt"], "event", "此事件没有待执行的处理动作", 409)
    prior = store.command_receipt(db, event["commandId"])
    check(not prior or prior["status"] not in ("pending", "sent"), "event", "正在等待原请求回报", 409)
    command = control.dispatch(db, house, user, event["deviceId"], new_id("guard"), values, source="guard")
    guardian_store.link_command(db, command["id"], key)
    return command


def settle(db, house, now):
    for event in guardian_store.unresolved(db, house):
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
                guardian_store.solve(db, now, event["id"])


def remind(db, house, user, payload):
    now = time.time()
    if "category" in payload:
        category = payload["category"]
        setting = payload.get("mode")
        check(category in KINDS and setting in ("normal", "off", "priority"), "category", "无效提醒设置")
        modes = settings(db, house, user)
        modes[category] = setting
        guardian_store.save_settings(db, house, user, json.dumps(modes))
        return
    key, action = payload.get("eventId"), payload.get("action")
    event = guardian_store.event(db, key, house)
    check(event and visible_event(db, house, user, event), "event", "无权查看此事件", 403)
    check(action in ("ignore", "snooze", "show"), "action", "无效提醒操作")
    guardian_store.save_reminder(db, house, user, key, now + SNOOZE_SECONDS if action == "snooze" else None, action == "ignore")


def settings(db, house, user):
    row = guardian_store.settings(db, house, user)
    return json.loads(row["data"]) if row else {}


def dashboard(db, house, user, admin):
    now = time.time()
    members = roster(db, house)
    gate = confirmation(db, house, members)
    modes = settings(db, house, user)
    events = []
    for event in guardian_store.events(db, user, house):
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
            "inspection": dict(row) if (row := guardian_store.last_inspection(db, house)) else None,
            "config": configuration(db, house) if admin else None,
            "settings": modes, "events": sorted(events, key=lambda item: not item["priority"])}


def advance(db, now):
    for row in guardian_store.configured_houses(db):
        house = row["houseId"]
        scan(db, house, None, now)
        settle(db, house, now)
    faults = guardian_store.recent_faults(db, now - 600, now)
    for fault in faults:
        added = guardian_store.observe(db, fault["id"], fault["status"])
        if added.rowcount:
            state = store.last_state(db, fault["houseId"], fault["deviceId"])
            basis = "设备命令" if fault["kind"] == "command" else "场景动作"
            outcome = {"mismatch": "未达到目标", "failed": "执行失败", "denied": "已拦截", "timeout": "超时未确认"}[fault["status"]]
            observe(db, fault["houseId"], fault["deviceId"], fault["kind"], basis + outcome,
                    now, state["at"] if state else None)
