import sqlite3

from backend.core.database import types_by_id
from backend.models.validation import (
    EDITABLE,
    Problem,
    check,
    fields,
    identifier,
    item_values,
    record,
    string,
    template,
)

ITEM_QUERY = """
    SELECT i.itemId,i.typeId,i.name,i.note,i.roomId,i.x,i.y,i.angle,i.placed,i.enabled,
           d.deviceId,t.category,EXISTS(
               SELECT 1 FROM mappings m JOIN bindings b ON b.id=m.binding
               WHERE b.houseId=i.houseId AND b.active=1 AND m.deviceId=d.deviceId
           ) AS connected FROM furniture i
    JOIN furniture_types t USING(houseId,typeId)
    LEFT JOIN devices d USING(houseId,itemId) WHERE i.houseId=? AND i.removedAt IS NULL
"""


def items(db, house, room=None, category=None, keyword="", item_id=None):
    sql = ITEM_QUERY
    args = [house]
    for column, value in [
        ("i.roomId", room),
        ("t.category", category),
        ("i.itemId", item_id),
    ]:
        if value is not None:
            sql += " AND " + column + "=?"
            args.append(value)
    sql += " AND (instr(lower(i.name),lower(?))>0 OR instr(lower(i.note),lower(?))>0) ORDER BY i.rowid"
    args.extend((keyword, keyword))
    result = []
    for row in db.execute(sql, args):
        data = dict(row)
        if not data["note"]:
            del data["note"]  # 无备注时保持原有的台账交换格式。
        data["placed"] = bool(data["placed"])
        data["enabled"] = bool(data["enabled"])
        data["connected"] = bool(data["connected"])
        result.append(data)
    return result


def insert_item(db, house, type_id, item_id, device, values):
    db.execute(
        """INSERT INTO furniture(houseId,typeId,itemId,name,roomId,x,y,angle,placed,enabled,note)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (house, type_id, item_id, *(values[k] for k in EDITABLE), values.get("note", "")),
    )
    if device is not None:
        db.execute(
            "INSERT INTO devices(houseId,deviceId,itemId) VALUES (?,?,?)",
            (house, device, item_id),
        )


def update_item(db, house, item_id, values):
    db.execute(
        """UPDATE furniture SET name=?,roomId=?,x=?,y=?,angle=?,placed=?,enabled=?,note=COALESCE(?,note)
                  WHERE houseId=? AND itemId=? AND removedAt IS NULL""",
        (*(values[k] for k in EDITABLE), values.get("note"), house, item_id),
    )


def rooms_by_id(db, house):
    return dict(
        db.execute("SELECT roomId,name FROM rooms WHERE houseId=?", (house,)).fetchall()
    )


def export_file(db, house):
    """Version 1 uses a top-left origin and 0.20 metres per grid unit, also for layout geometry."""
    rows = items(db, house)
    types = types_by_id(db, house)
    rooms = rooms_by_id(db, house)
    type_refs = {}
    room_refs = {}
    for row in rows:
        del row["category"]
        del row["connected"]
        type_refs[row["typeId"]] = types[row["typeId"]]
        if row["roomId"] is not None:
            room_refs[row["roomId"]] = rooms[row["roomId"]]
    return {
        "format": "furniture-ledger",
        "version": 1,
        "coordinateSystem": "top-left-grid",
        "typeRefs": type_refs,
        "roomRefs": room_refs,
        "items": rows,
    }


def type_signature(spec):
    definitions = {cap["key"]: cap for cap in spec["capabilities"]}
    return (
        spec["category"],
        spec["kind"],
        spec["size"],
        spec["icon"],
        spec["images"],
        definitions,
    )


def resolve_ref(source_id, references, candidates, field, target_types=None):
    check(source_id in references, field, "文件缺少此编号的对照资料")
    value = references[source_id]
    if target_types is not None:
        source = template(value)
        value = type_signature(source)
        if (
            source_id in candidates
            and candidates[source_id] == value
            and source["name"] == target_types[source_id]["name"]
        ):
            return source_id
    else:
        value = string(value, field)
        if source_id in candidates and candidates[source_id] == value:
            return source_id
    matches = [key for key, candidate in candidates.items() if candidate == value]
    check(bool(matches), field, "当前房屋找不到匹配的房间或模板")
    check(len(matches) == 1, field, "当前房屋有多个匹配项，无法唯一确定")
    return matches[0]


def import_file(db, house, payload):
    fields(
        payload,
        ("format", "version", "coordinateSystem", "typeRefs", "roomRefs", "items"),
        "file",
    )
    check(payload.get("format") == "furniture-ledger", "format", "请选择物品台账 JSON")
    check(
        type(payload.get("version")) is int and payload["version"] == 1,
        "version",
        "不支持的文件版本",
    )
    check(
        payload.get("coordinateSystem") == "top-left-grid",
        "coordinateSystem",
        "坐标系不匹配",
    )
    type_refs = record(payload.get("typeRefs"), "typeRefs")
    room_refs = record(payload.get("roomRefs"), "roomRefs")
    rows = payload.get("items")
    check(isinstance(rows, list), "items", "台账清单须为数组")
    types = types_by_id(db, house)
    signatures = {key: type_signature(spec) for key, spec in types.items()}
    rooms = rooms_by_id(db, house)
    seen_items = set()
    seen_devices = set()
    for index, row in enumerate(rows, 1):
        try:
            fields(row, (*EDITABLE, "note", "typeId", "itemId", "deviceId"), "items")
            check(
                all(k in row for k in (*EDITABLE, "deviceId")),
                "items",
                "条目缺少管理字段",
            )
            values = item_values(row)
            item_id = identifier(row.get("itemId"), "itemId")
            check(item_id not in seen_items, "itemId", "批内物品编号重复", 409)
            seen_items.add(item_id)
            type_id = resolve_ref(
                string(row.get("typeId"), "typeId"),
                type_refs,
                signatures,
                "typeId",
                types,
            )
            if values["roomId"] is not None:
                values["roomId"] = resolve_ref(
                    values["roomId"], room_refs, rooms, "roomId"
                )
            device = row["deviceId"]
            if types[type_id]["kind"] == "device":
                device = identifier(device, "deviceId")
                check(device not in seen_devices, "deviceId", "批内设备编号重复", 409)
                seen_devices.add(device)
            else:
                check(device is None, "deviceId", "普通家具不能绑定设备", 409)
            old = db.execute(
                """SELECT i.*,d.deviceId FROM furniture i LEFT JOIN devices d
                                USING(houseId,itemId) WHERE i.houseId=? AND i.itemId=?""",
                (house, item_id),
            ).fetchone()
            if old:
                check(old["removedAt"] is None, "itemId", "已移除的编号不能复用", 409)
                check(old["typeId"] == type_id, "typeId", "已有物品的类型冲突", 409)
                check(old["deviceId"] == device, "deviceId", "已有设备绑定冲突", 409)
                if old["placed"]:
                    for key in ("roomId", "x", "y", "angle"):
                        check(
                            old[key] == values[key], key, "导入会改变已有布放位置", 409
                        )
                values["placed"] = old["placed"]
                update_item(db, house, item_id, values)
            else:
                occupied = db.execute(
                    "SELECT 1 FROM devices WHERE houseId=? AND deviceId=?",
                    (house, device),
                ).fetchone()
                check(not occupied, "deviceId", "设备编号已由其他物品使用", 409)
                values["placed"] = False
                insert_item(db, house, type_id, item_id, device, values)
        except (Problem, sqlite3.DatabaseError) as cause:
            error = cause
            if isinstance(cause, sqlite3.DatabaseError):
                error = Problem("database", "写入失败，本批已回滚，请重新查询台账", 503)
            error.detail["row"] = index
            if isinstance(row, dict) and isinstance(row.get("itemId"), str):
                error.detail["itemId"] = row["itemId"]
            if error is cause:
                raise
            raise error from cause
    return {"count": len(rows)}
