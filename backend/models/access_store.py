"""同屋授权和变更记录。操作失败时不把请求中的陌生编号写入审计。"""

import json
import time


def audit(db, house, kind, target, value, operator=None, result="success"):
    db.execute(
        """INSERT INTO access_changes(houseId,kind,target,value,operator,createdAt,result)
           VALUES (?,?,?,?,?,?,?)""",
        (house, kind, target, json.dumps(value, ensure_ascii=False), operator, time.time(), result),
    )


def grants(db, house, username=None):
    if username is None:
        rows = db.execute("SELECT * FROM grants WHERE houseId=?", (house,))
    else:
        rows = db.execute(
            "SELECT id,kind,target FROM grants WHERE houseId=? AND username=?", (house, username)
        )
    return [dict(row) for row in rows]


def find_grant(db, house, key):
    return db.execute("SELECT * FROM grants WHERE houseId=? AND id=?", (house, key)).fetchone()


def grant_id(db, house, username, kind, target):
    row = db.execute(
        "SELECT id FROM grants WHERE houseId=? AND username=? AND kind=? AND target=?",
        (house, username, kind, target),
    ).fetchone()
    return row["id"] if row else None


def add_grant(db, key, house, username, kind, target):
    db.execute("INSERT INTO grants VALUES (?,?,?,?,?)", (key, house, username, kind, target))


def delete_grant(db, house, key):
    db.execute("DELETE FROM grants WHERE houseId=? AND id=?", (house, key))


def clear_grants(db, house, username, operator):
    db.execute("DELETE FROM grants WHERE houseId=? AND username=?", (house, username))
    audit(db, house, "clear-grants", username, None, operator)


def grant_changes(db, house):
    return db.execute(
        """SELECT kind,target,value,operator,createdAt,result FROM access_changes
           WHERE houseId=? AND kind IN ('grant','clear-grants') ORDER BY seq""", (house,)
    )


def room_name(db, house, room):
    row = db.execute("SELECT name FROM rooms WHERE houseId=? AND roomId=?", (house, room)).fetchone()
    return row["name"] if row else None
