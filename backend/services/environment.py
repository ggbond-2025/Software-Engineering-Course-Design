"""按有效房间读数与设备回报执行独立的房间策略。"""

import json

from backend.core.database import new_id
from backend.models import control_store as store
from backend.models.validation import Problem, check, fields, number
from backend.services import control, policy, priority

DEFAULTS = {
    "lights": [], "climate": [], "fans": [], "luxBelow": 100,
    "brightness": 80, "humidityAbove": 75, "vacantSeconds": 60,
    "takeoverSeconds": 30, "sampleSeconds": 300, "season": "summer", "fixedTarget": None,
}


def configuration(db, house, room):
    row = db.execute("SELECT data FROM room_rules WHERE houseId=? AND roomId=?", (house, room)).fetchone()
    return dict(DEFAULTS, **json.loads(row["data"])) if row else DEFAULTS.copy()


def set_configuration(db, house, room, user, payload):
    fields(payload, DEFAULTS, "rule")
    config = dict(DEFAULTS, **payload)
    for key, low, high in (
        ("luxBelow", 0, 200000), ("brightness", 1, 100), ("humidityAbove", 0, 100),
        ("vacantSeconds", 1, 86400), ("takeoverSeconds", 0, 86400), ("sampleSeconds", 1, 86400),
    ):
        check(low <= number(config[key], key) <= high, key, "数值超出范围")
    check(config["season"] in ("spring", "summer", "autumn", "winter"), "season", "请选择季节")
    if config["fixedTarget"] is not None:
        low, high = (18, 22) if config["season"] == "winter" else (24, 28)
        check(low <= number(config["fixedTarget"], "fixedTarget") <= high,
              "fixedTarget", "固定目标超出本季范围")
    previous = configuration(db, house, room)
    seen = set()
    for group, keys in (("lights", ("power", "brightness")), ("climate", ("power", "acMode", "roomTemperature")),
                        ("fans", ("power",))):
        ids = config[group]
        check(isinstance(ids, list) and len(ids) <= 100, group, "请在本房间选择目标设备")
        for device in ids:
            check(isinstance(device, str) and device not in seen, group, "目标无效或重复")
            seen.add(device)
            if device in previous[group]:
                continue
            control.check_configuration_device(db, house, device, group, room)
            row = control.device_row(db, house, device)
            caps = control.allowed(db, row, user)
            check(all(key in caps and caps[key]["access"] == "readWrite" for key in keys) and
                  (group != "fans" or row["icon"] == "exhaustFan"), group, "请选择本房间内支持该策略的设备")
    if not seen:
        db.execute("DELETE FROM room_rules WHERE houseId=? AND roomId=?", (house, room))
    else:
        db.execute("INSERT OR REPLACE INTO room_rules VALUES (?,?,?,?)", (house, room, user, json.dumps(config)))
    return config


def room_conditions(db, house, room, now, max_age, vacant_seconds=60):
    readings, timestamps = {}, {}
    first_vacant = None
    consecutive = True
    for sample in control.valid_room_samples(db, house, room):
        at = sample["at"]
        if at is None or at < now - max_age - vacant_seconds:
            break
        values = json.loads(sample["data"])
        if at >= now - max_age:
            for key, value in values.items():
                if key not in readings:
                    readings[key], timestamps[key] = value, at
        if consecutive and "occupancy" in values:
            if values["occupancy"] == "vacant" and (first_vacant or now) - at <= max_age:
                first_vacant = at
            else:
                consecutive = False
        if not consecutive and len(readings) == len(control.SAMPLE_METRICS) + 1:
            break
    return readings, timestamps, first_vacant


def decide(group, rule, values, readings, vacant_long_enough):
    humidity = readings.get("humidity")
    humid = humidity is not None and humidity > rule["humidityAbove"]
    if group == "climate" and humid and rule["season"] in ("summer", "winter"):
        return {"power": True, "acMode": "除湿"}, f"湿度 {humidity:g}%，优先除湿"
    if group == "fans" and humid:
        return {"power": True}, f"湿度 {humidity:g}%，优先排风"
    if vacant_long_enough:
        return {"power": False}, "持续确认无人，关闭设备"
    if readings.get("occupancy") != "present":
        return {}, "房间占用未知或尚未达到无人时长"
    if group == "lights" and readings.get("lux", float("inf")) < rule["luxBelow"]:
        desired = {"power": True}
        if values.get("brightness") is None or values["brightness"] < rule["brightness"]:
            desired["brightness"] = rule["brightness"]
        return desired, f"照度 {readings['lux']:g} lx，补光下限 {rule['brightness']:g}%"
    if group == "climate":
        if values.get("acMode") == "除湿" and humidity is None:
            return {}, "缺少新湿度读数，保持除湿状态"
        config = dict(rule, outdoor=readings.get("outdoor"))
        desired, reason = policy.climate_decision(config, readings, values.get("power", False) and values.get("acMode") != "除湿")
        return desired or {}, reason
    return {}, "当前条件维持设备状态"


def evaluate(db, rule_row, now):
    house, room, user = rule_row["houseId"], rule_row["roomId"], rule_row["username"]
    if store.role(db, house, user) != "admin":
        return
    rule = dict(DEFAULTS, **json.loads(rule_row["data"]))
    readings, timestamps, first_vacant = room_conditions(db, house, room, now, rule["sampleSeconds"], rule["vacantSeconds"])
    vacant_long_enough = first_vacant is not None and now - first_vacant >= rule["vacantSeconds"]
    for group in ("lights", "climate", "fans"):
        for target in rule[group]:
            route = store.route(db, house, target)
            if (not control.ready(route) or not route["placed"] or not route["enabled"] or route["removedAt"] or
                    route["roomId"] != room or store.pending_command(db, house, target)):
                continue
            state = store.last_state(db, house, target)
            if not state:
                continue
            confirmed = json.loads(state["state"])
            manual_at = store.last_manual_control(db, route, now - rule["takeoverSeconds"])
            conflict = priority.conflict(db, house, target, 'environment', now=now)
            if conflict:
                desired, reason = {}, conflict
            elif manual_at is not None:
                desired, reason = {}, "设备处于手动接管期"
            else:
                desired, reason = decide(group, rule, confirmed, readings, vacant_long_enough)
            changes = {key: value for key, value in desired.items() if confirmed.get(key) != value}
            context = json.dumps({"readings": readings, "sampleTimes": timestamps,
                                  "changes": changes, "confirmedAt": state["at"],
                                  "mapping": route["id"], "connection": route["connection"]}, sort_keys=True)
            prior = db.execute(
                """SELECT context,reason FROM environment_decisions WHERE houseId=? AND roomId=? AND deviceId=?
                ORDER BY id DESC LIMIT 1""", (house, room, target),
            ).fetchone()
            if prior and prior["context"] == context and prior["reason"] == reason:
                continue
            command = None
            if changes:
                try:
                    command = control.dispatch(db, house, user, target, new_id("auto"), changes, source="environment")["id"]
                except Problem as error:
                    reason = str(error)
            db.execute(
                """INSERT INTO environment_decisions(houseId,roomId,deviceId,at,context,reason,commandId)
                VALUES (?,?,?,?,?,?,?)""", (house, room, target, now, context, reason, command),
            )


def advance(db, now):
    for row in db.execute("SELECT * FROM room_rules").fetchall():
        evaluate(db, row, now)
