"""将入口意图转为策略动作，经统一控制入口核验执行。SQL 均由数据访问函数承担。"""

import json
import time

from backend.services import control, policy, journal
from backend.models import control_store as store
from backend.models.validation import Problem, check, fields, number, string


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
            control.check_scene_condition(db, house, trigger)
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
    for action in plan:
        settings = action["settings"]
        if "climate" in settings:
            device = control.device_row(db, house, action["deviceId"])
            readings = control.room_readings(db, house, device["roomId"])
            state = store.last_state(db, house, action["deviceId"])
            power = json.loads(state["state"]).get("power", False) if state else False
            settings["values"], action["reason"] = policy.climate_decision(
                settings["climate"], readings, power
            )
    run = store.start_run(db, scene_id, house, user, source, now, definition)
    return control.submit_scene_actions(db, house, plan, run, source, scene_id)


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
