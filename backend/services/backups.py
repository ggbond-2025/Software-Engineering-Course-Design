"""恢复本屋业务数据时保留现权和明确删除的设备，要求网关重新核实连接。"""

import json

from backend.core.database import types_by_id
from backend.models import backup_store as store
from backend.models import control_store, house_store
from backend.models.ledger_store import rooms_by_id, update_item
from backend.models.validation import check
from backend.services import planning
from backend.services.ledger import export_file


def create(db, house, layout):
    data = store.automation_snapshot(db, house)
    data["layout"] = layout
    data["ledger"] = export_file(db, house)
    data["types"] = list(types_by_id(db, house))
    return {"id": store.save(db, house, data)}


def restore(db, house, key):
    data = store.load(db, house, key)
    check(data, "backup", "找不到本屋备份", 404)
    layout = data["layout"]
    rooms = layout.pop("rooms")
    rules = [rule for rule in data.get("roomRules", [])
             if control_store.role(db, house, rule["username"]) == "admin"]
    store.restore_rooms(db, house, rooms, rules)

    saved = {row["itemId"]: row for row in data["ledger"]["items"]}
    scales = {row["itemId"]: row.get("iconScale", 100) for row in layout["placements"]}
    removed = store.removed_devices(db, house)
    live = set()
    for item in store.item_ids(db, house):
        if item not in saved:
            store.archive_item(db, house, item)
        elif item not in removed:
            store.restore_item(db, house, item, scales.get(item, 100))
            update_item(db, house, item, {"note": "", **saved[item]})
            live.add(item)
    room_ids = {room["roomId"] for room in rooms}
    for room in rooms_by_id(db, house):
        if room not in room_ids:
            store.remove_room(db, house, room)

    scene_ids = {scene["id"] for scene in data["scenes"]}
    triggers = [row for row in data.get("triggers", []) if row["sceneId"] in scene_ids]
    timers = [row for row in data.get("timers", []) if row["sceneId"] in scene_ids]
    store.restore_scenes(db, house, data["scenes"], triggers, timers)
    if "types" in data:
        store.restore_types(db, house, data["types"])
    layout["placements"] = [p for p in layout["placements"] if p["itemId"] in live]
    for opening in layout["openings"]:
        if opening.get("lockItemId") not in live:
            opening.pop("lockItemId", None)
    house_store.save_layout(db, house, json.dumps(layout))
    store.invalidate_routes(db, house)
    planning.restore_schedules(db, house, data)
    return {"restored": True}
