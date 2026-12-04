from .validation import check, fields, identifier, number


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
    return result
