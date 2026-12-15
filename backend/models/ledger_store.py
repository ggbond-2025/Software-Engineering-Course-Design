from backend.models.validation import EDITABLE


def active_type(db, house, key):
    return db.execute(
        "SELECT kind FROM furniture_types WHERE houseId=? AND typeId=? AND typeId NOT IN (SELECT typeId FROM retired_types WHERE houseId=?)",
        (house, key, house),
    ).fetchone()


def remove_item(db, house, item):
    return db.execute(
        """UPDATE furniture SET removedAt=CURRENT_TIMESTAMP WHERE houseId=?
        AND itemId=? AND removedAt IS NULL""",
        (house, item),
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


def rename_item(db, house, item, name, note):
    db.execute("UPDATE furniture SET name=?,note=? WHERE houseId=? AND itemId=? AND removedAt IS NULL",
               (name, note, house, item))


def rooms_by_id(db, house):
    return dict(
        db.execute("SELECT roomId,name FROM rooms WHERE houseId=?", (house,)).fetchall()
    )


def original_item(db, house, item):
    return db.execute(
        """SELECT i.*,d.deviceId FROM furniture i LEFT JOIN devices d
        USING(houseId,itemId) WHERE i.houseId=? AND i.itemId=?""",
        (house, item),
    ).fetchone()


def device_exists(db, house, device):
    return db.execute(
        "SELECT 1 FROM devices WHERE houseId=? AND deviceId=?", (house, device)
    ).fetchone()


def templates(db, house):
    return db.execute(
        """SELECT typeId,kind FROM furniture_types WHERE houseId=?
        AND typeId NOT IN (SELECT typeId FROM retired_types WHERE houseId=?)""",
        (house, house),
    )


def inventory(db, house):
    return db.execute(
        """SELECT g.inventory FROM bindings b JOIN gateways g ON g.id=b.gatewayId
        WHERE b.houseId=? AND b.active=1""",
        (house,),
    ).fetchone()


def active_items(db, house):
    return db.execute(
        """SELECT f.itemId,f.typeId,f.name,f.roomId,f.enabled,t.kind,t.icon,m.id AS mapping,m.childId,
        EXISTS (SELECT 1 FROM capabilities c WHERE c.houseId=f.houseId AND c.typeId=f.typeId
        AND c.key='locked') AS canLock
        FROM furniture f JOIN furniture_types t USING (houseId,typeId)
        LEFT JOIN devices d USING (houseId,itemId)
        LEFT JOIN bindings b ON b.houseId=f.houseId AND b.active=1
        LEFT JOIN mappings m ON m.binding=b.id AND m.deviceId=d.deviceId
        WHERE f.houseId=? AND f.removedAt IS NULL ORDER BY f.rowid""",
        (house,),
    )


def existing_item(db, house, item):
    return db.execute(
        "SELECT 1 FROM furniture WHERE houseId=? AND itemId=?", (house, item)
    ).fetchone()


def template_for_item(db, house, item):
    return db.execute(
        """SELECT f.typeId,t.kind,t.icon,EXISTS (SELECT 1 FROM capabilities c
        WHERE c.houseId=f.houseId AND c.typeId=f.typeId AND c.key='locked') AS canLock
        FROM furniture f JOIN furniture_types t USING (houseId,typeId)
        WHERE f.houseId=? AND f.itemId=? AND f.removedAt IS NULL""",
        (house, item),
    ).fetchone()
