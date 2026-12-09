"""从同一场景版本的不同轮次提取可由管理员确认的改动。"""

import hashlib
import json
import time

from backend.models import control_store as store
from backend.models.validation import check
from backend.services import control, strategy

WINDOW_SECONDS = 120
MIN_ROUNDS = 3
CAPABILITIES = {"power", "brightness", "kelvin", "curtain", "sheer"}
TARGETS = {"lamp", "floorLamp", "readingLamp", "night", "curtain"}


def round_changes(db, house, run):
    following = db.execute("SELECT MIN(created) FROM scene_runs WHERE houseId=? AND created>? AND rejection IS NULL",
                           (house, run["created"])).fetchone()[0]
    start = run["firstFinishedAt"]
    until = min(start + WINDOW_SECONDS, following or float("inf"))
    rows = db.execute(
        """SELECT * FROM commands WHERE houseId=? AND created>=? AND confirmedAt<? AND status='ok'
        AND source IN ('manual','assistant') AND timedOutAt IS NULL ORDER BY confirmedAt,id""", (house, start, until),
    )
    latest = {}
    for command in rows:
        target, user = command["deviceId"], command["username"]
        device = store.find_device(db, house, target)
        if not device or device["removedAt"] or not device["enabled"] or device["icon"] not in TARGETS:
            continue
        caps = control.allowed(db, device, user)
        for key, value in json.loads(command["data"]).items():
            if key in CAPABILITIES and key in caps and store.receipt_matches(command, {key: value}):
                latest[(user, target, key)] = {
                    "username": user, "deviceId": target, "name": device["name"], "key": key, "value": value,
                    "runId": run["id"], "runAt": run["created"], "at": command["confirmedAt"], "commandId": command["id"],
                }
    return latest.values()


def generate(db, house, scene):
    runs = db.execute(
        """SELECT id,created,firstFinishedAt FROM scene_runs WHERE houseId=? AND sceneId=? AND firstFinishedAt IS NOT NULL
        AND json_extract(definition,'$.version')=? ORDER BY rowid DESC LIMIT 30""",
        (house, scene["id"], scene["version"]),
    )
    groups = {}
    for run in runs:
        for change in round_changes(db, house, run):
            key = (change["deviceId"], change["key"], change["value"])
            groups.setdefault(key, []).append(change)
    original = json.loads(scene["actions"])
    selection = {}
    for (device, capability, value), evidence in groups.items():
        count = len({item["runId"] for item in evidence})
        if count < MIN_ROUNDS:
            continue
        indices = [i for i, action in enumerate(original)
                   if action["deviceId"] == device and capability in action.get("values", {})]
        index = max(indices, key=lambda i: (original[i].get("delay", 0), i)) if indices else None
        previous = original[index]["values"][capability] if index is not None else None
        if previous == value:
            continue
        key = (device, capability)
        rank = (count, max(item["at"] for item in evidence))
        if key not in selection or rank > selection[key][0]:
            remove = capability == "power" and index is not None
            selection[key] = (rank, {"deviceId": device, "name": evidence[0]["name"], "key": capability, "index": index,
                                     "previous": previous, "value": value, "remove": remove, "evidence": evidence})
    changes = [selection[key][1] for key in sorted(selection)]
    if not changes:
        return None
    digest = hashlib.sha256(json.dumps([scene["version"], changes], sort_keys=True).encode()).hexdigest()
    return {"id": digest, "sceneId": scene["id"], "name": scene["name"], "version": scene["version"], "changes": changes}


def suggestions(db, house):
    now = time.time()
    suggestions = []
    for listed in store.house_scenes(db, house):
        scene = store.active_scene(db, house, listed["id"])
        advice = generate(db, house, scene)
        if advice is None:
            continue
        review = db.execute("SELECT decision,until FROM scene_advice_reviews WHERE houseId=? AND sceneId=? AND evidence=?",
                            (house, scene["id"], advice["id"])).fetchone()
        if not review or review["decision"] == "snooze" and review["until"] <= now:
            suggestions.append(advice)
    return suggestions


def review(db, house, user, key, payload):
    action = payload.get("action")
    check(action in ("approve", "ignore", "snooze"), "action", "无效建议处理")
    scene = store.active_scene(db, house, key)
    check(scene, "scene", "场景已失效", 404)
    proposal = generate(db, house, scene)
    check(proposal and proposal["id"] == payload.get("evidence"), "suggestion", "场景或建议依据已变化", 409)
    if action == "approve":
        actions = json.loads(scene["actions"])
        for change in proposal["changes"]:
            capability = change["key"]
            if change["index"] is None:
                actions.append({"deviceId": change["deviceId"], "values": {capability: change["value"]}})
                continue
            target = actions[change["index"]]
            if change["remove"]:
                target["values"].pop(capability)
                target.pop("onlyIfVacant", None)
            else:
                target["values"][capability] = change["value"]
        actions = [target for target in actions if target.get("values") or "climate" in target]
        strategy.save_scene(db, house, user, {"name": scene["name"], "actions": actions,
                                              "trigger": store.scene_trigger(db, key)}, key)
    db.execute("INSERT OR REPLACE INTO scene_advice_reviews VALUES (?,?,?,?,?)",
               (house, key, proposal["id"], action, time.time() + 30 if action == "snooze" else None))
    return {"status": action}
