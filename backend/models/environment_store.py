"""读写房间规则、传感器触发器及环境决策记录，使用调用方的事务。"""

import json


def room_rule(db, house, room):
    row = db.execute("SELECT data FROM room_rules WHERE houseId=? AND roomId=?", (house, room)).fetchone()
    return json.loads(row["data"]) if row else {}


def all_rules(db):
    return db.execute("SELECT * FROM room_rules").fetchall()


def save_rule(db, house, room, user, config):
    db.execute("INSERT OR REPLACE INTO room_rules VALUES (?,?,?,?)", (house, room, user, json.dumps(config)))


def delete_rule(db, house, room):
    db.execute("DELETE FROM room_rules WHERE houseId=? AND roomId=?", (house, room))


def room_triggers(db, house, room):
    return db.execute(
        """SELECT s.id,s.name,s.actions,t.deviceId,t.metric,t.threshold,t.direction,t.roomId
        FROM triggers t JOIN scenes s ON s.id=t.sceneId
        LEFT JOIN devices d ON d.houseId=s.houseId AND d.deviceId=t.deviceId
        LEFT JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
        WHERE s.houseId=? AND (t.roomId=? OR (t.roomId IS NULL AND f.roomId=? AND f.removedAt IS NULL))
        AND s.id NOT IN (SELECT id FROM retired_scenes)
        ORDER BY s.rowid""",
        (house, room, room),
    )


def delete_trigger(db, house, key):
    return db.execute(
        "DELETE FROM triggers WHERE sceneId IN (SELECT id FROM scenes WHERE id=? AND houseId=?)",
        (key, house),
    ).rowcount


def room_decisions(db, house, room):
    return db.execute(
        """SELECT e.at,e.deviceId,e.reason,e.context,c.status,c.confirmedAt,c.confirmedValues
        FROM environment_decisions e LEFT JOIN commands c ON c.id=e.commandId
        WHERE e.houseId=? AND e.roomId=? ORDER BY e.id DESC LIMIT 20""", (house, room),
    )


def latest_decision(db, house, room, device):
    return db.execute(
        """SELECT e.context,e.reason,c.status,c.confirmedAt FROM environment_decisions e
        LEFT JOIN commands c ON c.id=e.commandId
        WHERE e.houseId=? AND e.roomId=? AND e.deviceId=? ORDER BY e.id DESC LIMIT 1""",
        (house, room, device),
    ).fetchone()


def save_decision(db, house, room, device, now, context, reason, command):
    db.execute(
        """INSERT INTO environment_decisions(houseId,roomId,deviceId,at,context,reason,commandId)
        VALUES (?,?,?,?,?,?,?)""", (house, room, device, now, context, reason, command),
    )
