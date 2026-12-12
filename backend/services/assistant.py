"""授权查询和按账号保存的灯光偏好。"""

import json
import time

from backend.core.database import new_id
from backend.models import assistant_store
from backend.models import control_store as store
from backend.models.validation import check
from backend.services import control

PREFERENCE_SAMPLES = 3


def query(db, house, user, device):
    row = control.device_row(db, house, device)
    caps = control.allowed(db, row, user)
    check(caps and not row["removedAt"], "deviceId", "当前账号无权查看设备", 403)
    state = store.last_state(db, house, device)
    raw = json.loads(state["state"]) if state else {}
    return {"name": row["name"], "at": state["at"] if state else None,
            "values": {key: value for key, value in raw.items() if key in caps},
            "ready": control.ready(store.route(db, house, device))}


def light(db, house, user, device):
    row = control.device_row(db, house, device)
    caps = control.allowed(db, row, user)
    check("brightness" in caps and not row["removedAt"], "deviceId", "当前账号无权调光", 403)
    return row


def suggestion(db, house, user, device):
    history = assistant_store.history(db, house, user, device)
    samples = []
    for command in history:
        value = json.loads(command["data"])["brightness"]
        if store.receipt_matches(command, {"brightness": value}):
            samples.append({"id": command["id"], "at": command["confirmedAt"], "brightness": value})
        if len(samples) == PREFERENCE_SAMPLES:
            break
    if len(samples) < PREFERENCE_SAMPLES or len({item["brightness"] for item in samples}) != 1:
        return None
    return {"id": samples[0]["id"], "brightness": samples[0]["brightness"], "samples": samples}


def preferences(db, house, user):
    rows = []
    for device in store.visible_device_rows(db, house):
        device_id = device["deviceId"]
        if "brightness" not in control.allowed(db, device, user):
            continue
        saved = assistant_store.brightness(db, house, user, device_id)
        proposed = suggestion(db, house, user, device_id)
        review = assistant_store.review(db, house, user, device_id, proposed["id"]) if proposed else None
        rows.append({"deviceId": device_id, "name": device["name"],
                     "brightness": saved["brightness"] if saved else None,
                     "suggestion": proposed if not review else None,
                     "reviewStatus": ("timeout" if review["timedOutAt"] else review["status"]) if review else None})
    return rows


def save_preference(db, house, user, device, brightness, at, before):
    assistant_store.save_preference(db, house, user, device, brightness, at, before)


def preference_action(db, house, user, device, payload):
    row = light(db, house, user, device)
    action = payload.get("action")
    check(action in ("edit", "apply", "accept", "reject"), "action", "未知偏好操作")
    if action == "edit":
        brightness = payload.get("brightness")
        control.values_ok(control.allowed(db, row, user), {"brightness": brightness}, True)
        now = time.time()
        save_preference(db, house, user, device, brightness, now, now)
        return {"updated": True}
    if action == "apply":
        saved = assistant_store.brightness(db, house, user, device)
        check(saved, "brightness", "尚无保存的亮度偏好", 409)
        return control.dispatch(db, house, user, device, new_id("pref"),
                                {"brightness": saved["brightness"]}, source="preference")
    proposed = suggestion(db, house, user, device)
    check(proposed and payload.get("evidence") == proposed["id"], "suggestion", "建议依据已变化，请重新查看", 409)
    review = assistant_store.review_command(db, house, user, device, proposed["id"])
    if review:
        command = store.command_receipt(db, review["commandId"])
        return {"status": command["status"]} if command else {"status": "rejected"}
    command = None
    if action == "accept":
        command = control.dispatch(db, house, user, device, "pref-" + proposed["id"],
                                   {"brightness": proposed["brightness"]}, source="preference")
    assistant_store.save_review(db, house, user, device, proposed["id"], command["id"] if command else None)
    return command or {"status": "rejected"}


def settle(db, command_id):
    command = store.command_receipt(db, command_id)
    if not command or command["source"] != "preference" or command["timedOutAt"] is not None:
        return
    approved = assistant_store.reviewed(db, command_id)
    house, user, device = command["houseId"], command["username"], command["deviceId"]
    row = store.find_device(db, house, device)
    if not approved or not row or row["removedAt"] or "brightness" not in control.allowed(db, row, user):
        return
    values = json.loads(command["data"])
    if store.receipt_matches(command, values):
        save_preference(db, house, user, device, values["brightness"], command["confirmedAt"], command["created"])
