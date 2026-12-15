"""将入口意图转为策略动作，经统一控制入口核验执行。SQL 均由数据访问函数承担。"""

import json
import time

from backend.models import control_store as store
from backend.models.validation import Problem, check, fields, number, string
from backend.models import control_rules as priority
from backend.services import control, environment, policy, journal


def single(db, house, user, device, values, request_id, retry=False, source="manual"):
    return control.dispatch(db, house, user, device, request_id, values, retry, source)


def save_scene(db, house, user, payload, scene_id=None):
    prior_scene = None
    if scene_id is not None:
        prior_scene = store.active_scene(db, house, scene_id)
        check(prior_scene, "scene", "找不到场景", 404)
    name = string(payload.get("name"), "name")
    actions = payload.get("actions")
    plan = policy.plan_actions(actions, 0)
    trigger = payload.get("trigger")
    prior_trigger = store.scene_trigger(db, scene_id) if prior_scene else None
    room = None
    if trigger is not None:
        fields(trigger, ("deviceId", "metric", "above", "below", "roomId"), "trigger")
        sensor = string(trigger.get("deviceId"), "deviceId")
        if "roomId" in trigger:
            room = string(trigger["roomId"], "roomId")
        elif prior_trigger and prior_trigger.get("roomId"):
            room = prior_trigger["roomId"]
            trigger = dict(trigger, roomId=room)
        check(
            trigger.get("metric") in control.SAMPLE_METRICS,
            "metric",
            "未知传感器读数",
        )
        check(("above" in trigger) != ("below" in trigger), "trigger", "请选择一个阈值方向")
        direction = "below" if "below" in trigger else "above"
        number(trigger[direction], direction)
        if trigger != prior_trigger:
            control.check_configuration_device(db, house, sensor, "trigger", room)
            check(control.device_row(db, house, sensor)["roomId"], "trigger", "触发设备尚未分房", 409)
    previous = []
    if prior_scene and (room is None or room == (prior_trigger or {}).get("roomId")):
        previous = policy.plan_actions(json.loads(prior_scene["actions"]), 0)
    for action in plan:
        if action in previous:
            previous.remove(action)
            continue
        control.check_configuration_device(db, house, action["deviceId"], room=room)
        control.check_scene_targets(db, house, user, [action])
        if "climate" in action["settings"] or action["onlyIfVacant"]:
            check(control.device_row(db, house, action["deviceId"])["roomId"], "deviceId", "请选已分房的设备", 409)
    prior = store.scene_timer(db, scene_id) if scene_id else None
    scheduled_at = payload.get("scheduledAt")
    if scheduled_at is not None:
        number(scheduled_at, "scheduledAt")
        check(scheduled_at > time.time() or prior and scheduled_at == prior["scheduledAt"],
              "scheduledAt", "请选择将来的触发时刻")
        if scene_id and (not prior or scheduled_at != prior['scheduledAt']):
            check(not store.scene_plan_at(db, house, scene_id, scheduled_at),
                  'scheduledAt', '这个场景在该时刻已有计划', 409)
    key = store.save_scene(db, house, name, actions, trigger, user, scene_id)
    if "scheduledAt" in payload:
        store.set_scene_timer(db, key, user, scheduled_at)
    journal.record(db, house, user, 'management', ('编辑场景 · ' if scene_id else '新建场景 · ') + name, link=key)
    return {"id": key}


def check_scene_condition(db, house, trigger, now):
    route = control.scene_sensor(db, house, trigger)
    max_age = environment.configuration(db, house, route["roomId"])["sampleSeconds"]
    value = store.sensor_reading(db, route, trigger["metric"], now - max_age, now)
    if value is None:
        problem = Problem("trigger", "条件设备缺少本次连接的有效读数", 409)
        problem.detail["code"] = "sensor_reading_missing"
        raise problem
    direction = "below" if "below" in trigger else "above"
    threshold = trigger[direction]
    if not policy.threshold_matches(value, direction, threshold):
        metric, unit, _, _ = control.SAMPLE_METRICS[trigger["metric"]]
        comparator = "低于" if direction == "below" else "高于"
        message = f"条件未满足：{metric} {value:g} {unit}，须{comparator} {threshold:g} {unit}"
        problem = Problem("trigger", message, 409)
        problem.detail["code"] = "condition_not_met"
        raise problem


def run_scene(db, house, user, scene_id, source="manual", once_actions=None):
    scene = store.active_scene(db, house, scene_id)
    check(scene, "scene", "找不到场景", 404)
    check(control.can_run(db, house, user, scene_id), "role", "没有场景权限", 403)
    now = time.time()
    trigger = store.scene_trigger(db, scene_id)
    actions = once_actions or json.loads(scene["actions"])
    definition = {"name": scene["name"], "version": scene["version"], "actions": actions,
                  "trigger": trigger, "deviceNames": {}}
    timer = store.scene_timer(db, scene_id)
    if timer:
        definition["scheduledAt"] = timer["scheduledAt"]
    try:
        plan = policy.plan_actions(actions, now)
        control.check_scene_targets(db, house, user, plan)
        definition["deviceNames"] = {
            action["deviceId"]: control.device_row(db, house, action["deviceId"])["name"]
            for action in plan
        }
        if trigger:
            check_scene_condition(db, house, trigger, now)
    except Problem as error:
        reason = dict(error.detail)
        reason.setdefault("code", "target_preflight_failed")
        run = store.start_run(db, scene_id, house, user, source, now, definition, reason)
        if trigger and reason["field"] == "trigger":
            sensor = store.find_device(db, house, trigger["deviceId"])
            if not sensor or not control.allowed(db, sensor, user):
                reason["message"] = "场景条件未通过"
        error.detail = dict(reason, runId=run)
        return error
    run = store.start_run(db, scene_id, house, user, source, now, definition)
    for action in plan:
        device = action["deviceId"]
        key = store.schedule_action(db, run, action, store.route(db, house, device))
        # 离家期间被拦截的延时动作不能在归家后补发。
        reason = priority.away_conflict(db, house, device, "scene-" + source, scene_id)
        if reason:
            store.action_status(db, key, "skipped", reason=reason)
    advance(db)
    return {"id": run}


def execute_due(db, action, now):
    settings = json.loads(action["data"])
    row = control.check_due_target(db, action, settings)
    if row is None:
        return
    house, user, device = action["houseId"], action["username"], action["deviceId"]
    reason = action["reason"]
    if action["onlyIfVacant"] or "climate" in settings:
        room = row["roomId"]
        max_age = environment.configuration(db, house, room)["sampleSeconds"]
        readings, _, _ = environment.room_conditions(db, house, room, now, max_age, vacant_seconds=0)
        if action["onlyIfVacant"] and readings.get("occupancy") != "vacant":
            reason = "房间有人" if readings.get("occupancy") == "present" else "房间占用未知"
            store.action_status(db, action["id"], "skipped", reason=reason)
            return
        if "climate" in settings:
            state = store.last_state(db, house, device)
            power = json.loads(state["state"]).get("power", False) if state else False
            values, reason = policy.climate_decision(settings["climate"], readings, power)
            store.climate_values(db, action["id"], dict(settings, values=values))
            if values is None:
                store.action_status(db, action["id"], "skipped", reason=reason)
                return
            settings = values
    command = control.dispatch(db, house, user, device, action["id"], settings,
                               source="scene-" + (action["runSource"] or "legacy"))
    store.action_status(db, action["id"], command["status"], command["id"], reason)


def advance(db):
    now = time.time()
    store.expire_commands(db, now)
    for action in store.due_actions(db, now):
        try:
            execute_due(db, action, now)
        except Problem as error:
            store.action_status(db, action["id"], "denied", reason=str(error))
    store.refresh_actions(db, now)


def handle_sample(db, gateway, payload):
    source = control.accept_sample(db, gateway, payload)
    if source is None:
        return {"accepted": False}
    for trigger in store.sample_triggers(db, source["houseId"], source["deviceId"]):
        value = payload["values"].get(trigger["metric"])
        if value is not None and policy.threshold_matches(value, trigger["direction"], trigger["threshold"]):
            try:
                run_scene(
                    db, source["houseId"], trigger["username"], trigger["sceneId"], "sensor"
                )
            except Problem:
                # 有效读数仍保留。撤权或目标失效时，整场预检先于命令入队。
                continue
    return {"accepted": True}


def run_timers(db, after, now):
    for timer in store.due_timers(db, after, now):
        if store.claim_timer(db, timer):
            try:
                run_scene(db, timer["houseId"], timer["username"], timer["sceneId"], "schedule")
            except Problem as error:
                journal.record(db, timer['houseId'], timer['username'], 'plan', '单次定时 · ' + str(error), 'denied')
