from backend.models.validation import check, fields, identifier, number


def geometry(db, house, payload):
    result = {}
    walls = set()
    openings = set()
    locks = set()
    placed = set()
    for group, allowed in [
        ("walls", ("id", "x1", "y1", "x2", "y2")),
        ("openings", ("id", "wallId", "type", "offset", "lockItemId")),
        ("placements", ("itemId", "x", "y", "angle", "roomId")),
    ]:
        rows = payload.get(group, [])
        check(isinstance(rows, list), group, "应为列表")
        if group == "placements" and group in payload:
            db.execute(
                "UPDATE furniture SET placed=0 WHERE houseId=? AND placed=1 AND removedAt IS NULL",
                (house,),
            )
        for row in rows:
            fields(row, allowed, group)
            if group == "walls":
                key = identifier(row.get("id"), "id")
                check(key not in walls, "id", "墙号重复")
                walls.add(key)
                for field in ("x1", "y1", "x2", "y2"):
                    number(row.get(field), field)
            elif group == "openings":
                key = identifier(row.get("id"), "id")
                check(
                    key not in openings and row.get("wallId") in walls,
                    "wallId",
                    "门窗或墙体引用无效",
                )
                openings.add(key)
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
                    check(lock and row["type"] == "door", "lockItemId", "门锁引用无效")
                    check(
                        row["lockItemId"] not in locks,
                        "lockItemId",
                        "门锁已配给其他门",
                    )
                    locks.add(row["lockItemId"])
            else:
                key = identifier(row.get("itemId"), "itemId")
                check(key not in placed, "itemId", "物品重复布放")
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
                check(
                    room is None
                    or db.execute(
                        "SELECT 1 FROM rooms WHERE houseId=? AND roomId=?",
                        (house, room),
                    ).fetchone(),
                    "roomId",
                    "房间不存在",
                )
                updated = db.execute(
                    """UPDATE furniture SET x=?,y=?,angle=?,roomId=?,placed=1
                    WHERE houseId=? AND itemId=? AND removedAt IS NULL""",
                    (row["x"], row["y"], row["angle"], room, house, key),
                )
                check(updated.rowcount, "itemId", "物品引用无效")
        result[group] = rows
    result["roomOutlines"] = room_outlines(db, house, payload.get("roomOutlines", []), result["walls"])
    return result


def room_outlines(db, house, rows, walls):
    check(isinstance(rows, list), "roomOutlines", "房间轮廓应为列表")
    sides = {wall["id"]: wall for wall in walls}
    outlines = set()
    reserved = set()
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
            isinstance(wall_ids, list) and len(wall_ids) == 4
            and all(isinstance(key, str) and key in sides and key not in reserved for key in wall_ids)
            and len(set(wall_ids)) == 4,
            "wallIds", "房间必须引用四段独立墙体",
        )
        top, right, bottom, left = [sides[key] for key in wall_ids]
        x1, y1, x2, y2 = top["x1"], top["y1"], top["x2"], right["y2"]
        expected = [
            (x1, y1, x2, y1), (x2, y1, x2, y2),
            (x2, y2, x1, y2), (x1, y2, x1, y1),
        ]
        check(
            x1 >= 0 and y1 >= 0 and x1 < x2 and y1 < y2
            and all(int(value) == value for value in (x1, y1, x2, y2))
            and all(
                (side["x1"], side["y1"], side["x2"], side["y2"]) == points
                for side, points in zip((top, right, bottom, left), expected)
            ),
            "roomOutlines", "轮廓须按顺序连接成网格矩形",
        )
        outlines.add(room)
        reserved.update(wall_ids)
    return rows
