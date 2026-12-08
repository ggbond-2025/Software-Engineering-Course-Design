"""在一个事务中核验、调度和记录单设备、场景及采样触发的操作。"""

import hashlib
import json
import time

from backend.models import control_store as store
from backend.models.validation import Problem, check, fields, number
from backend.services.policy import threshold_matches

SAMPLE_METRICS = {
    "temperature": ("温度", "℃", -60, 80),
    "outdoor": ("室外温度", "℃", -80, 70),
    "humidity": ("相对湿度", "%", 0, 100),
    "lux": ("照度", "lx", 0, 200000),
}


def listed(route):
    if not route or route["seen"] <= time.time() - store.GATEWAY_LEASE:
        return False
    return any(
        c["childId"] == route["childId"] for c in json.loads(route["inventory"] or "[]")
    )


def ready(route):
    return listed(route) and route["verified"] == route["connection"]


def device_row(db, house, device):
    row = store.find_device(db, house, device)
    check(row, "deviceId", "本屋找不到设备", 404)
    return row


def allowed(db, row, user):
    house = row["houseId"]
    role = store.role(db, house, user)
    if not role:
        return {}
    caps = store.capabilities(db, row)
    if role == "admin" or store.has_device_grant(db, row, user):
        return caps
    if (
        row["icon"] == "lamp"
        and row["roomId"]
        and row["roomId"] == store.living_room(db, house)
    ):
        return {k: v for k, v in caps.items() if k in ("power", "brightness")}
    return {}


def can_run(db, house, user, scene):
    role = store.role(db, house, user)
    return role == "admin" or bool(
        role and store.has_scene_grant(db, house, user, scene)
    )


def values_ok(caps, values, writable):
    check(isinstance(values, dict) and values, "values", "设备参数不能为空")
    for key, value in values.items():
        cap = caps.get(key)
        check(
            cap and (not writable or cap["access"] == "readWrite"),
            key,
            "无此能力权限",
            403,
        )
        kind = cap["valueType"]
        valid = (
            kind == "boolean"
            and type(value) is bool
            or kind == "number"
            and type(value) in (int, float)
            and cap["min"] <= value <= cap["max"]
            or kind == "enum"
            and value in cap["options"]
        )
        check(valid, key, "设备参数超出范围")


def check_settings(caps, settings):
    if "climate" in settings:
        for key in ("power", "acMode", "roomTemperature"):
            check(
                key in caps and caps[key]["access"] == "readWrite",
                key,
                "无此能力权限",
                403,
            )
    else:
        values_ok(caps, settings, True)


def dispatch(db, house, user, device, rid, values, retry=False, source="manual"):
    row = device_row(db, house, device)
    values_ok(allowed(db, row, user), values, True)
    check(not row["removedAt"] and row["enabled"], "deviceId", "设备已移除或停用", 409)
    prior = store.request_command(db, house, user, rid)
    if prior:
        check(
            prior["deviceId"] == device and json.loads(prior["data"]) == values,
            "requestId",
            "请求内容冲突",
            409,
        )
        if retry and prior["status"] == "failed":
            route = store.route(db, house, device)
            check(
                ready(route)
                and route["id"] == prior["mapping"]
                and route["connection"] == prior["connection"],
                "mapping",
                "原目标或连接已变更",
                409,
            )
            store.retry_command(db, prior["id"], time.time())
            return {"id": prior["id"], "status": "pending"}
        return {"id": prior["id"], "status": prior["status"]}
    route = store.route(db, house, device)
    check(ready(route), "connection", "等待本次连接的设备快照，零下发", 409)
    key = store.save_command(db, house, user, device, rid, route, values, time.time(), source)
    return {"id": key, "status": "pending"}


def check_scene_targets(db, house, user, plan):
    for action in plan:
        row = device_row(db, house, action["deviceId"])
        check(not row["removedAt"], "deviceId", "目标已移除")
        caps = allowed(db, row, user)
        check_settings(caps, action["settings"])
        check(not action["onlyIfVacant"] or row["icon"] in ("lamp", "readingLamp", "floorLamp", "night"),
              "onlyIfVacant", "该动作仅适用于照明设备")


def check_scene_condition(db, house, trigger):
    route = store.route(db, house, trigger["deviceId"])
    if not ready(route) or not route["roomId"] or not route["enabled"] or route["removedAt"]:
        problem = Problem("trigger", "条件来源已失效，需核对房间、连接及本次快照", 409)
        problem.detail["code"] = "sensor_unavailable"
        raise problem
    value = store.sensor_reading(db, route, trigger["metric"])
    if value is None:
        problem = Problem("trigger", "条件设备缺少本次连接的有效读数", 409)
        problem.detail["code"] = "sensor_reading_missing"
        raise problem
    direction = "below" if "below" in trigger else "above"
    threshold = trigger[direction]
    if not threshold_matches(value, direction, threshold):
        metric, unit, _, _ = SAMPLE_METRICS[trigger["metric"]]
        comparator = "低于" if direction == "below" else "高于"
        message = f"条件未满足：{metric} {value:g} {unit}，须{comparator} {threshold:g} {unit}"
        problem = Problem("trigger", message, 409)
        problem.detail["code"] = "condition_not_met"
        raise problem


def submit_scene_actions(db, house, plan, run):
    for action in plan:
        store.schedule_action(
            db, run, action, store.route(db, house, action["deviceId"])
        )
    advance(db)
    return {"id": run}


def valid_room_samples(db, house, room):
    for sample in store.room_samples(
        db, house, room, time.time() - store.GATEWAY_LEASE
    ):
        children = json.loads(sample["inventory"] or "[]")
        if not any(c["childId"] == sample["childId"] for c in children):
            continue
        yield sample


def room_readings(db, house, room):
    readings = {}
    for sample in valid_room_samples(db, house, room):
        for key, value in json.loads(sample["data"]).items():
            if key not in readings:
                readings[key] = value
        if len(readings) == len(SAMPLE_METRICS) + 1:
            break
    return readings


def execute_due(db, action):
    house, user, device = action["houseId"], action["username"], action["deviceId"]
    check(can_run(db, house, user, action["sceneId"]), "role", "场景权限已撤回", 403)
    row = device_row(db, house, device)
    check(not row["removedAt"], "deviceId", "设备已移除", 409)
    settings = json.loads(action["data"])
    check_settings(allowed(db, row, user), settings)
    if not row["enabled"]:
        store.action_status(db, action["id"], "skipped", reason="设备已停用")
        return
    route = store.route(db, house, device)
    check(
        ready(route)
        and route["binding"] == action["binding"]
        and route["id"] == action["mapping"],
        "mapping",
        "绑定、设备映射或快照已失效",
        409,
    )
    if action["onlyIfVacant"]:
        occupation = room_readings(db, house, row["roomId"]).get("occupancy")
        if occupation != "vacant":
            reason = "房间有人" if occupation == "present" else "房间占用未知"
            store.action_status(db, action["id"], "skipped", reason=reason)
            return
    reason = action["reason"]
    if "climate" in settings:
        settings = settings["values"]
        if settings is None:
            store.action_status(db, action["id"], "skipped", reason=reason)
            return
    command = dispatch(db, house, user, device, action["id"], settings,
                       source="scene-" + (action["runSource"] or "legacy"))
    store.action_status(db, action["id"], command["status"], command["id"], reason)


def advance(db):
    now = time.time()
    store.expire_commands(db, now)
    for action in store.due_actions(db, now):
        try:
            execute_due(db, action)
        except Problem as error:
            store.action_status(db, action["id"], "denied", reason=str(error))
    store.refresh_actions(db, now)


def deliver(db, gid, epoch):
    now = time.time()
    store.expire_commands(db, now)
    result = []
    for cmd in store.outgoing_commands(db, gid):
        house, user, device = cmd["houseId"], cmd["username"], cmd["deviceId"]
        route = store.route(db, house, device)
        values = json.loads(cmd["data"])
        row = device_row(db, house, device)
        try:
            if cmd["sceneId"]:
                check(
                    can_run(db, house, user, cmd["sceneId"]),
                    "role",
                    "场景权限已撤回",
                    403,
                )
            check(
                ready(route)
                and route["id"] == cmd["mapping"]
                and epoch == cmd["connection"]
                and row["enabled"]
                and not row["removedAt"],
                "mapping",
                "当前目标无效",
                409,
            )
            values_ok(allowed(db, row, user), values, True)
        except Problem as error:
            # 已送达的命令继续等待回执或超时。禁止重发不会抹去首次下发。
            if cmd["status"] == "pending":
                store.command_status(db, cmd["id"], "denied")
                store.command_failure(db, cmd["id"], str(error))
            continue
        store.command_status(db, cmd["id"], "sent")
        result.append(
            dict(
                id=cmd["id"],
                mapping=route["id"],
                binding=route["binding"],
                childId=route["childId"],
                connection=epoch,
                values=values,
            )
        )
    store.refresh_actions(db, now)
    return result


def accept_report(db, gid, payload):
    route = store.child_route(db, gid, payload.get("childId"))
    check(
        listed(route)
        and route["id"] == payload.get("mapping")
        and route["binding"] == payload.get("binding"),
        "mapping",
        "绑定、子设备或映射已失效",
        409,
    )
    source = payload.get("source")
    now = time.time()
    if source in ("reject", "receipt"):
        store.expire_commands(db, now)
        store.refresh_actions(db, now)
    if source == "reject":
        check(ready(route), "connection", "等待本次连接的快照", 409)
        check(
            store.receive_command(db, route, payload.get("commandId"), "failed"),
            "commandId",
            "原命令已经失效",
            409,
        )
        store.command_failure(db, payload.get("commandId"), "设备拒绝命令")
        store.refresh_actions(db, now)
        return {"accepted": True}
    check(source in ("snapshot", "physical", "receipt"), "source", "未知回报来源")
    check(source == "snapshot" or ready(route), "connection", "等待本次连接的快照", 409)
    seq = payload.get("seq")
    check(type(seq) is int and 0 <= seq <= 9223372036854775807, "seq", "版本无效")
    caps = store.capabilities(db, device_row(db, route["houseId"], route["deviceId"]))
    values = payload.get("values")
    check(isinstance(values, dict), "values", "状态对象无效")
    filtered = {key: value for key, value in values.items() if key in caps}
    check(set(filtered) == set(caps), "values", "快照缺少设备能力")
    values_ok(caps, filtered, False)
    if source == "receipt":
        check(
            store.receive_command(db, route, payload.get("commandId"), "ok", now, filtered),
            "commandId",
            "回执没有匹配原请求",
            409,
        )
    if route["verified"] != route["connection"] or seq > route["lastSeq"]:
        state_source = "physical_snapshot" if source == "snapshot" and payload.get("physicalSinceSnapshot") is True else source
        store.save_state(db, route, seq, now, state_source, filtered,
                         payload.get("commandId") if source == "receipt" else None)
    if source == "receipt":
        store.refresh_actions(db, now)
    return {"accepted": True}


def sample_token(route):
    # 现场只需原样送回票据。改指、换连接或调房间都会令暂存的旧读数失效。
    context = json.dumps(
        [route["id"], route["connection"], route["snapshotSeq"], route["roomId"], route["roomRevision"]]
    )
    return hashlib.sha256(context.encode()).hexdigest()


def accept_sample(db, gid, payload):
    fields(payload, ("connection", "childId", "sampleToken", "seq", "values"), "sample")
    route = store.child_route(db, gid, payload.get("childId"))
    check(
        ready(route)
        and route["enabled"]
        and not route["removedAt"]
        and route["roomId"] is not None
        and sample_token(route) == payload.get("sampleToken"),
        "sampleToken",
        "采样来源、映射、房间或连接快照已失效",
        409,
    )
    readings = payload.get("values")
    fields(readings, (*SAMPLE_METRICS, "occupancy"), "values")
    check(readings, "values", "采样不能为空")
    for key, value in readings.items():
        if key == "occupancy":
            check(value in ("present", "vacant", "unknown"), key, "请选择有人、无人或未知")
        else:
            _, _, minimum, maximum = SAMPLE_METRICS[key]
            check(minimum <= number(value, key) <= maximum, key, "环境读数超出范围")
    seq = payload.get("seq")
    check(type(seq) is int and 0 <= seq <= 9223372036854775807, "seq", "采样版本无效")
    previous = store.last_sample_seq(db, route)
    if seq <= route["lastSeq"] or previous is not None and seq <= previous:
        return None
    store.save_sample(db, route, seq, readings, time.time())
    return route
