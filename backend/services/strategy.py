"""将入口意图转为策略动作，经统一控制入口核验执行。SQL 均由数据访问函数承担。"""

import json
import time

from backend.services import control, policy
from backend.models import control_store as store
from backend.models.validation import Problem, check, fields, number, string


def single(db, house, user, device, values, request_id, retry=False):
    plan = policy.plan_actions([{"deviceId": device, "values": values}], time.time())
    return control.submit_actions(
        db, house, user, plan, request_id=request_id, retry=retry
    )


def save_scene(db, house, user, payload, scene_id=None):
    if scene_id is not None:
        check(store.active_scene(db, house, scene_id), "scene", "找不到场景", 404)
    name = string(payload.get("name"), "name")
    actions = payload.get("actions")
    for action in policy.plan_actions(actions, 0):
        device = control.device_row(db, house, action["deviceId"])
        control.check_settings(store.capabilities(db, device), action["settings"])
    trigger = payload.get("trigger")
    if trigger is not None:
        fields(trigger, ("deviceId", "metric", "above"), "trigger")
        control.device_row(db, house, trigger.get("deviceId"))
        check(
            trigger.get("metric") in ("temperature", "humidity"),
            "metric",
            "未知传感器读数",
        )
        number(trigger.get("above"), "above")
    return {"id": store.save_scene(db, house, name, actions, trigger, user, scene_id)}


def run_scene(db, house, user, scene_id):
    scene = store.active_scene(db, house, scene_id)
    check(scene, "scene", "找不到场景", 404)
    plan = policy.plan_actions(json.loads(scene["actions"]), time.time())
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
    return control.submit_actions(db, house, user, plan, scene=scene_id)


def handle_sample(db, gateway, payload):
    source = control.accept_sample(db, gateway, payload)
    if source is None:
        return {"accepted": False}
    for trigger in store.sample_triggers(db, source["houseId"], source["deviceId"]):
        if policy.trigger_matches(trigger, payload["values"]):
            try:
                run_scene(
                    db, source["houseId"], trigger["username"], trigger["sceneId"]
                )
            except Problem:
                # 有效读数仍保留。撤权或目标失效时，整场预检先于命令入队。
                continue
    return {"accepted": True}
