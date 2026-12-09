import json

from backend.core.database import ROOT, new_id
from backend.models.validation import check, fields, identifier
from backend.services.ledger import insert_item


def load_sample():
    # 与二维 Demo 的家庭示例一致。户型图使用左上原点。
    return json.loads((ROOT / "backend/config/reference-layout.json").read_text(encoding="utf-8"))


def sample_items(sample):
    furniture = [
        dict(row, sampleId=row["itemId"].removeprefix("reference-"), kind="furniture")
        for row in sample["furniture"]
    ]
    return furniture + [
        dict(row, sampleId=row["id"], kind="device")
        for row in sample["layout"]["referenceItems"]
    ]


def compatible(entry, item):
    if not item or item["kind"] != entry["kind"]:
        return False
    if entry["kind"] == "furniture":
        return item["typeId"] == entry["typeId"]
    return item["icon"] == entry["typeId"] and (
        entry["typeId"] != "smartLock" or item["canLock"]
    )


def preview(db, house, sample, placements, slots):
    templates = dict(db.execute(
        """SELECT typeId,kind FROM furniture_types WHERE houseId=?
        AND typeId NOT IN (SELECT typeId FROM retired_types WHERE houseId=?)""",
        (house, house),
    ))
    gateway = db.execute(
        """SELECT g.inventory FROM bindings b JOIN gateways g ON g.id=b.gatewayId
        WHERE b.houseId=? AND b.active=1""", (house,),
    ).fetchone()
    inventory = {row["childId"]: row["name"] for row in json.loads(gateway[0] or "[]")} if gateway else {}
    active = {}
    for row in db.execute(
        """SELECT f.itemId,f.typeId,f.name,f.roomId,f.enabled,t.kind,t.icon,m.id AS mapping,m.childId,
        EXISTS (SELECT 1 FROM capabilities c WHERE c.houseId=f.houseId AND c.typeId=f.typeId
        AND c.key='locked') AS canLock
        FROM furniture f JOIN furniture_types t USING (houseId,typeId)
        LEFT JOIN devices d USING (houseId,itemId)
        LEFT JOIN bindings b ON b.houseId=f.houseId AND b.active=1
        LEFT JOIN mappings m ON m.binding=b.id AND m.deviceId=d.deviceId
        WHERE f.houseId=? AND f.removedAt IS NULL ORDER BY f.rowid""",
        (house,),
    ):
        if row["typeId"] in templates:
            item = dict(row)
            item["gatewayDeviceName"] = inventory.get(row["childId"])
            active[row["itemId"]] = item
    sample_rooms = {room["roomId"]: room["name"] for room in sample["layout"]["rooms"]}
    items = sample_items(sample)
    defaults = {}
    for entry in items:
        key = entry["sampleId"]
        item_id = slots.get(key, "reference-" + key)
        if key not in slots and item_id in slots.values():
            continue
        default = active.get(item_id)
        if compatible(entry, default):
            defaults[key] = default
    reserved = {row["itemId"] for row in defaults.values()}
    entries = []
    for entry in items:
        key = entry["sampleId"]
        default = defaults.get(key)
        connected = default is not None and default["mapping"] is not None
        candidates = []
        if entry["kind"] == "device" and not connected:
            candidates = [
                {key: item[key] for key in (
                    "itemId", "name", "roomId", "mapping", "enabled", "childId", "gatewayDeviceName",
                )}
                for item in active.values()
                if item["mapping"] and item["itemId"] not in reserved and compatible(entry, item)
            ]
        entries.append(dict(
            sampleId=key,
            name=entry["name"],
            typeId=entry["typeId"],
            kind=entry["kind"],
            roomId=entry["roomId"],
            roomName=sample_rooms[entry["roomId"]],
            itemId=default["itemId"] if default else None,
            existingName=default["name"] if default else None,
            mapping=default["mapping"] if default else None,
            connected=connected,
            templateAvailable=templates.get(entry["typeId"]) == entry["kind"],
            candidates=candidates,
        ))
    return {
        "items": entries,
        "counts": {
            "rooms": len(sample_rooms),
            "openings": len(sample["layout"]["openings"]),
            "items": len(entries),
            "reused": len(defaults),
            "created": len(entries) - len(defaults),
            "returned": sum(row["itemId"] not in reserved for row in placements),
        },
    }


def resolve(preview_data, raw_choices):
    previews = {row["sampleId"]: row for row in preview_data["items"]}
    fields(raw_choices, previews, "selections")
    resolved = {}
    seen = set()
    for sample_id, entry in previews.items():
        item_id = entry["itemId"]
        if sample_id in raw_choices:
            choice = raw_choices[sample_id]
            fields(choice, ("itemId", "mapping"), "selections")
            item_id = identifier(choice.get("itemId"), "itemId")
            mapping = identifier(choice.get("mapping"), "mapping")
            check(
                any(row["itemId"] == item_id and row["mapping"] == mapping for row in entry["candidates"]),
                "selections", "「" + entry["name"] + "」选用的设备已变更，请重新预览", 409,
            )
        if item_id:
            check(item_id not in seen, "selections", "同一设备不能用于两个参考位置", 409)
            seen.add(item_id)
        else:
            check(entry["templateAvailable"], "typeId", "缺少「" + entry["name"] + "」的类型模板")
        resolved[sample_id] = item_id
    return resolved


def prepare_rooms(plan, current):
    available = {room["roomId"]: room["name"] for room in current["rooms"]}
    by_name = {}
    for room_id, name in available.items():
        by_name.setdefault(name, room_id)
    room_ids = {}
    for room in plan["rooms"]:
        previous = room["roomId"]
        target = previous if available.get(previous) == room["name"] else by_name.get(room["name"])
        if target is None:
            target = new_id("room") if previous in available else previous
        room["roomId"] = room_ids[previous] = target
    for outline in plan["roomOutlines"]:
        outline["roomId"] = room_ids[outline["roomId"]]
    return room_ids


def place_items(db, house, plan, entries, room_ids, resolved):
    openings = {row["id"]: row for row in plan["openings"]}
    plan["referenceSlots"] = {}
    plan["placements"] = []
    for entry in entries:
        key = entry["sampleId"]
        item_id = resolved[key]
        point = dict(roomId=room_ids[entry["roomId"]], x=round(entry["x"]), y=round(entry["y"]), angle=entry["angle"])
        if item_id is None:
            item_id = "reference-" + key
            if db.execute("SELECT 1 FROM furniture WHERE houseId=? AND itemId=?", (house, item_id)).fetchone():
                item_id = new_id("i")
            device_id = new_id("d") if entry["kind"] == "device" else None
            insert_item(db, house, entry["typeId"], item_id, device_id,
                        dict(point, name=entry["name"], placed=True, enabled=True))
        if entry.get("openingId"):
            opening = openings[entry["openingId"]]
            if opening["type"] == "door":
                opening["lockItemId"] = item_id
            else:
                point["openingId"] = opening["id"]
        plan["referenceSlots"][key] = item_id
        plan["placements"].append(dict(point, itemId=item_id))


def validate_slots(db, house, slots):
    entries = {entry["sampleId"]: entry for entry in sample_items(load_sample())}
    fields(slots, entries, "referenceSlots")
    seen = set()
    for sample_id, value in slots.items():
        item_id = identifier(value, "itemId")
        check(item_id not in seen, "referenceSlots", "参考位置引用了重复物品")
        item = db.execute(
            """SELECT f.typeId,t.kind,t.icon,EXISTS (SELECT 1 FROM capabilities c
            WHERE c.houseId=f.houseId AND c.typeId=f.typeId AND c.key='locked') AS canLock
            FROM furniture f JOIN furniture_types t USING (houseId,typeId)
            WHERE f.houseId=? AND f.itemId=? AND f.removedAt IS NULL""",
            (house, item_id),
        ).fetchone()
        check(compatible(entries[sample_id], item), "referenceSlots", "参考位置的物品引用无效")
        seen.add(item_id)
