"""场景配置、房间策略和运行记录的查询与可见范围。"""

import json
import time

from backend.models import access_store, environment_store
from backend.models import control_store as store
from backend.models.ledger_store import rooms_by_id
from backend.models.validation import Problem, check
from backend.services import environment as room_rules
from backend.services import policy
from backend.services.control import (
    DEVICE_REJECTION_REASON,
    MISMATCH_REASON,
    allowed,
    can_run,
    check_settings,
    configuration_issue,
)


def scene_definition(db, house, scene_id):
    scene = store.active_scene(db, house, scene_id)
    check(scene, "scene", "找不到场景", 404)
    definition = {
        "id": scene["id"],
        "name": scene["name"],
        "actions": json.loads(scene["actions"]),
        "trigger": store.scene_trigger(db, scene_id),
    }
    timer = store.scene_timer(db, scene_id)
    if timer:
        definition["scheduledAt"] = timer["scheduledAt"]
    return definition


def check_room(db, house, room):
    check(access_store.room_name(db, house, room), "roomId", "当前房屋没有此房间", 404)


def environment(db, house, room):
    check_room(db, house, room)
    triggers = environment_store.room_triggers(db, house, room)
    rules = room_rules.configuration(db, house, room)
    readings, sample_times, vacant_since = room_rules.room_conditions(
        db, house, room, time.time(), rules["sampleSeconds"], rules["vacantSeconds"],
    )
    decisions = environment_store.room_decisions(db, house, room)
    policies = []
    for trigger in triggers:
        entry = dict(trigger)
        actions = json.loads(entry.pop("actions"))
        source_issue = configuration_issue(db, house, entry["deviceId"], entry["roomId"])
        if source_issue:
            entry["issue"] = "读数来源：" + source_issue
        else:
            for action in actions:
                target_issue = configuration_issue(db, house, action["deviceId"], entry["roomId"])
                if target_issue:
                    entry["issue"] = "执行目标：" + target_issue
                    break
        policies.append(entry)
    return {"readings": readings, "sampleTimes": sample_times, "vacantSince": vacant_since,
            "rules": rules, "decisions": [
                dict(row, context=json.loads(row["context"]),
                     confirmedValues=json.loads(row["confirmedValues"]) if row["confirmedValues"] else None)
                for row in decisions
            ],
            "policies": policies}


def save_environment(db, info, room, payload):
    house = info["houseId"]
    check_room(db, house, room)
    return room_rules.set_configuration(db, house, room, info["username"], payload)


def stop_trigger(db, house, scene_id):
    deleted = environment_store.delete_trigger(db, house, scene_id)
    check(deleted == 1, "scene", "未找到本屋的自动触发策略", 404)


def scenes(db, info):
    house = info["houseId"]
    return [
        dict(id=r["id"], name=r["name"])
        for r in store.house_scenes(db, house)
        if can_run(db, house, info["username"], r["id"])
    ]


def result(db, info, run_id):
    row = store.find_run(db, info["houseId"], run_id)
    check(
        row
        and (
            info["role"] == "admin"
            or row["username"] == info["username"]
            and can_run(db, info["houseId"], info["username"], row["sceneId"])
        ),
        "run",
        "无权查看场景结果",
        403,
    )
    return run_result(db, info, row)


def history(db, info, scene_id):
    house = info["houseId"]
    check(store.active_scene(db, house, scene_id) and can_run(db, house, info["username"], scene_id),
          "scene", "无权查看场景历史", 403)
    user = None if info["role"] == "admin" else info["username"]
    return [run_result(db, info, row) for row in store.scene_history(db, house, scene_id, user)]


def run_result(db, info, row):
    definition = json.loads(row["definition"]) if row["definition"] else None
    names = definition["deviceNames"] if definition else {}
    rejection = json.loads(row["rejection"]) if row["rejection"] else None
    admin = info["role"] == "admin"
    restricted = False
    actions = []
    for action in store.run_actions(db, row["id"]):
        device = store.find_device(db, info["houseId"], action["deviceId"])
        settings = json.loads(action["data"])
        if not target_visible(db, info, device, settings):
            restricted = True
            continue
        status = action["status"]
        default_reason = {
            "failed": DEVICE_REJECTION_REASON,
            "mismatch": MISMATCH_REASON,
            "denied": "未下发或当前权限已失效",
            "timeout": "已下发，未在时限内收到回执",
        }.get(status)
        entry = {key: action[key] for key in ("id", "deviceId", "status", "timeoutAt", "commandId")
                 if action[key] is not None}
        entry["name"] = names.get(action["deviceId"], device["name"] if device else action["deviceId"])
        entry["values"] = settings.get("values") if "climate" in settings else settings
        if action["confirmedAt"] is not None and action["confirmedValues"]:
            confirmed = json.loads(action["confirmedValues"])
            entry["confirmedAt"] = action["confirmedAt"]
            entry["confirmedValues"] = {key: confirmed[key] for key in (entry["values"] or {}) if key in confirmed}
        # 延时复核可能在创建命令前拦截动作，具体原因保存在动作本身。
        if status == "denied" and action["commandId"] is None:
            default_reason = action["reason"] or default_reason
        reason = action["failure"] or default_reason or action["reason"]
        # 旧的温控结果只记录了目标和计算依据，按该次动作的季节补全显示。
        if status == "ok" and "climate" in settings and reason and "～" not in reason:
            reason += "，" + policy.climate_range_text(settings["climate"]["season"])
        if reason:
            entry["reason"] = reason
        if status == "waiting":
            entry["due"] = action["due"]
        actions.append(entry)
    if definition and not admin:
        permitted = [
            action for action in definition["actions"]
            if target_visible(db, info, store.find_device(db, info["houseId"], action["deviceId"]),
                              action["values"] if "values" in action else {"climate": action.get("climate")})
        ]
        restricted |= len(permitted) != len(definition["actions"])
        permitted_ids = {action["deviceId"] for action in permitted}
        definition = dict(definition, actions=permitted,
                          deviceNames={key: name for key, name in names.items() if key in permitted_ids})
        if definition["trigger"]:
            source = store.find_device(db, info["houseId"], definition["trigger"].get("deviceId"))
            if not source or not allowed(db, source, info["username"]):
                definition["trigger"] = None
                if rejection and rejection["field"] == "trigger":
                    rejection = {"field": "trigger", "code": rejection["code"], "message": "场景条件未通过"}
    if rejection:
        status = "rejected"
    elif restricted:
        status = "restricted"
    elif any(action["status"] in ("waiting", "pending", "sent") for action in actions):
        status = "running"
    else:
        confirmed = sum(action["status"] == "ok" for action in actions)
        if not confirmed:
            status = "incomplete"
        elif confirmed == len(actions):
            status = "success"
        else:
            status = "partial"
    return {
        "id": row["id"], "sceneId": row["sceneId"], "username": row["username"],
        "created": row["created"], "source": row["source"], "definition": definition,
        "status": status, "rejection": rejection,
        "firstStatus": None if restricted else row["firstStatus"],
        "firstFinishedAt": None if restricted else row["firstFinishedAt"],
        "actions": actions,
    }


def target_visible(db, info, device, settings):
    if info["role"] == "admin":
        return True
    if not device:
        return False
    try:
        check_settings(allowed(db, device, info["username"]), settings)
    except Problem:
        return False
    return True


def scene_targets(db, info, scene_id):
    house = info['houseId']
    scene = store.active_scene(db, house, scene_id)
    check(scene and can_run(db, house, info['username'], scene_id), 'scene', '无权查看场景', 403)
    actions = json.loads(scene['actions'])
    visible = [a for a in actions if target_visible(
        db, info, store.find_device(db, house, a['deviceId']),
        a['values'] if 'values' in a else {'climate': a.get('climate')})]
    return {'actions': visible, 'restricted': len(actions) != len(visible)}


def environment_map(db, house):
    result = {}
    now = time.time()
    for room in rooms_by_id(db, house):
        rules = room_rules.configuration(db, house, room)
        readings, _, _ = room_rules.room_conditions(
            db, house, room, now, rules['sampleSeconds'], rules['vacantSeconds'])
        result[room] = readings
    return result
