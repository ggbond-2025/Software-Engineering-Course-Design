import json

from backend.models.validation import CATALOG, REGISTRY, boolean, check, fields, identifier, number, string


REFERENCE_TYPES = {entry["id"]: set(entry["keys"]) for entry in CATALOG if entry["keys"]}


def icon_scale(value):
    scale = number(value, "iconScale")
    check(50 <= scale <= 200 and int(scale) == scale,
          "iconScale", "图标大小须为 50 至 200 的整数百分比")
    return scale


def geometry(db, house, payload):
    result = {}
    walls = {}
    openings = {}
    curtain_windows = set()
    locks = set()
    placed = set()
    for group, allowed in [
        ("walls", ("id", "x1", "y1", "x2", "y2", "outlineOnly")),
        ("openings", ("id", "wallId", "type", "offset", "lockItemId", "width", "side")),
        ("placements", ("itemId", "x", "y", "angle", "roomId", "iconScale", "openingId")),
    ]:
        rows = payload.get(group, [])
        check(isinstance(rows, list), group, "应为列表")
        for index, row in enumerate(rows, 1):
            fields(row, allowed, group)
            if group == "walls":
                key = identifier(row.get("id"), "id")
                check(key not in walls, "id", "墙号重复")
                walls[key] = not boolean(row.get("outlineOnly", False), "outlineOnly")
                for field in ("x1", "y1", "x2", "y2"):
                    number(row.get(field), field)
            elif group == "openings":
                key = identifier(row.get("id"), "id")
                check(
                    key not in openings and walls.get(identifier(row.get("wallId"), "wallId"), False),
                    "wallId",
                    f"第 {index} 条门窗的编号重复或墙体引用无效",
                )
                openings[key] = row.get("type")
                if "width" in row:
                    check(0 < number(row["width"], "width") <= 30, "width", "门窗宽度无效")
                if "side" in row:
                    check(number(row["side"], "side") in (-1, 1), "side", "门的方向无效")
                check(
                    row.get("type") in ("door", "window")
                    and 0 <= number(row.get("offset"), "offset") <= 1,
                    "opening",
                    "门窗类型或位置无效",
                )
                if row.get("lockItemId"):
                    lock = db.execute(
                        """SELECT 1 FROM furniture f JOIN capabilities c USING(houseId,typeId)
                        WHERE f.houseId=? AND itemId=? AND removedAt IS NULL AND c.key='locked'""",
                        (house, row["lockItemId"]),
                    ).fetchone()
                    check(lock and row["type"] == "door", "lockItemId", f"第 {index} 条门窗的门锁引用无效")
                    check(
                        row["lockItemId"] not in locks,
                        "lockItemId",
                        f"第 {index} 条门窗的门锁已配给其他门",
                    )
                    locks.add(row["lockItemId"])
            else:
                key = identifier(row.get("itemId"), "itemId")
                check(key not in placed, "itemId", f"第 {index} 条布放的物品重复")
                placed.add(key)
                for field in ("x", "y", "angle"):
                    value = number(row.get(field), field)
                    if field != "angle":
                        check(
                            value >= 0 and int(value) == value,
                            field,
                            "坐标应为非负整数",
                        )
                room = row.get("roomId")
                scale = icon_scale(row.get("iconScale", 100))
                if "openingId" in row:
                    opening = identifier(row["openingId"], "openingId")
                    curtain = db.execute(
                        """SELECT 1 FROM furniture JOIN furniture_types USING (houseId,typeId)
                        WHERE houseId=? AND itemId=? AND removedAt IS NULL AND icon='curtain'""",
                        (house, key),
                    ).fetchone()
                    check(curtain and openings.get(opening) == "window" and opening not in curtain_windows,
                          "openingId", f"第 {index} 条布放的窗帘应挂在尚未配置窗帘的窗户上")
                    curtain_windows.add(opening)
                check(
                    room is None
                    or db.execute(
                        "SELECT 1 FROM rooms WHERE houseId=? AND roomId=?",
                        (house, room),
                    ).fetchone(),
                    "roomId",
                    f"第 {index} 条布放引用的房间不存在",
                )
                updated = db.execute(
                    """UPDATE furniture SET x=?,y=?,angle=?,roomId=?,placed=1,iconScale=?
                    WHERE houseId=? AND itemId=? AND removedAt IS NULL""",
                    (row["x"], row["y"], row["angle"], room, scale, house, key),
                )
                check(updated.rowcount, "itemId", f"第 {index} 条布放的物品引用无效")
        if group == "placements" and group in payload:
            db.execute(
                """UPDATE furniture SET placed=0 WHERE houseId=? AND placed=1 AND removedAt IS NULL
                AND itemId NOT IN (SELECT value FROM json_each(?))""",
                (house, json.dumps(list(placed))),
            )
        result[group] = rows
    result["roomOutlines"] = room_outlines(db, house, payload.get("roomOutlines", []), result["walls"])
    if "referenceItems" in payload:
        result["referenceItems"] = reference_items(
            db, house, payload["referenceItems"], {row["id"]: row["type"] for row in result["openings"]}
        )
    return result


def reference_items(db, house, rows, openings):
    check(isinstance(rows, list) and len(rows) <= 100, "referenceItems", "参考图标应为最多 100 项的列表")
    rooms = {row[0] for row in db.execute("SELECT roomId FROM rooms WHERE houseId=?", (house,))}
    ids = set()
    attached = set()
    for row in rows:
        fields(row, ("id", "typeId", "name", "roomId", "x", "y", "angle", "openingId", "appearance", "iconScale"),
               "referenceItems")
        key = identifier(row.get("id"), "id")
        check(key not in ids, "id", "参考图标编号重复")
        ids.add(key)
        kind = string(row.get("typeId"), "typeId")
        check(kind in REFERENCE_TYPES, "typeId", "参考图标类型无效")
        string(row.get("name"), "name")
        room = row.get("roomId")
        check(room is None or identifier(room, "roomId") in rooms, "roomId", "房间不存在")
        for field in ("x", "y"):
            check(number(row.get(field), field) >= 0, field, "坐标应为非负数")
        number(row.get("angle"), "angle")
        icon_scale(row.get("iconScale", 100))
        if "openingId" in row:
            opening = identifier(row["openingId"], "openingId")
            expected = {"smartLock": "door", "curtain": "window"}.get(kind)
            check(expected and openings.get(opening) == expected and opening not in attached,
                  "openingId", "参考门锁或窗帘的挂载点无效")
            attached.add(opening)
        values = row.get("appearance", {})
        fields(values, REFERENCE_TYPES[kind], "appearance")
        for name, value in values.items():
            spec = REGISTRY[name]
            if spec["valueType"] == "number":
                check(spec["min"] <= number(value, name) <= spec["max"], name, "参考图标的数值超出范围")
            elif spec["valueType"] == "boolean":
                boolean(value, name)
            else:
                check(value in spec["options"], name, "参考图标参数无效")
    return rows


def room_outlines(db, house, rows, walls):
    check(isinstance(rows, list), "roomOutlines", "房间轮廓应为列表")
    sides = {wall["id"]: wall for wall in walls}
    outlines = set()
    for row in rows:
        fields(row, ("roomId", "wallIds"), "roomOutlines")
        room = identifier(row.get("roomId"), "roomId")
        check(
            room not in outlines and db.execute(
                "SELECT 1 FROM rooms WHERE houseId=? AND roomId=?", (house, room),
            ).fetchone(),
            "roomId", "房间不存在或已有轮廓",
        )
        wall_ids = row.get("wallIds")
        check(
            isinstance(wall_ids, list) and len(wall_ids) in (4, 6)
            and all(isinstance(key, str) and key in sides for key in wall_ids)
            and len(set(wall_ids)) == len(wall_ids),
            "wallIds", "房间须引用四段或六段不同的墙体",
        )
        points = closed_points([sides[key] for key in wall_ids])
        if len(wall_ids) == 6:
            validate_corner_room(points)
            outlines.add(room)
            continue
        xs, ys = {x for x, _ in points}, {y for _, y in points}
        check(
            len(xs) == 2 and len(ys) == 2 and len(set(points)) == 4 and
            all(value >= 0 and int(value) == value for value in xs | ys),
            "roomOutlines", "轮廓须按顺序连接成网格矩形",
        )
        outlines.add(room)
    return rows


def closed_points(walls):
    edges = [((wall["x1"], wall["y1"]), (wall["x2"], wall["y2"])) for wall in walls]
    for first, last in (edges[0], edges[0][::-1]):
        points = [first, last]
        for left, right in edges[1:]:
            if points[-1] == left:
                points.append(right)
            elif points[-1] == right:
                points.append(left)
            else:
                break
        if len(points) == len(walls) + 1 and points[0] == points[-1] and all(
                (x == xx) != (y == yy) for (x, y), (xx, yy) in zip(points, points[1:])):
            return points[:-1]
    check(False, "roomOutlines", "请按顺序选取首尾相接的水平或竖直墙段")


def validate_corner_room(points):
    turns = []
    check(len(set(points)) == 6, "roomOutlines", "房间拐点重复")
    for index, (x, y) in enumerate(points):
        xx, yy = points[(index + 1) % 6]
        dx, dy = xx - x, yy - y
        check(
            min(x, y) >= 0 and int(x) == x and int(y) == y
            and bool(dx) != bool(dy),
            "roomOutlines", "轮廓须由首尾相接的水平和竖直墙体组成",
        )
        px, py = points[index - 1]
        turns.append((x - px) * dy - (y - py) * dx)
    check(sorted((sum(turn > 0 for turn in turns), sum(turn < 0 for turn in turns))) == [1, 5],
          "roomOutlines", "六段墙体须形成 L 形房间")
