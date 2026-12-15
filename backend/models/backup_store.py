"""仅读写本屋业务快照，成员、授权、网关映射和历史记录不在快照中。"""

import json
import time

from backend.core.database import new_id
from backend.models import control_store, house_store


def automation_snapshot(db, house):
    return {
        "triggers": [dict(r) for r in db.execute(
            "SELECT t.* FROM triggers t JOIN scenes s ON s.id=t.sceneId WHERE s.houseId=?", (house,)
        )],
        "scenes": [dict(r) for r in db.execute(
            "SELECT * FROM scenes WHERE houseId=? AND id NOT IN (SELECT id FROM retired_scenes)", (house,)
        )],
        "timers": [dict(r) for r in db.execute(
            "SELECT t.* FROM scene_timers t JOIN scenes s ON s.id=t.sceneId WHERE s.houseId=?", (house,)
        )],
        "plans": [dict(r) for r in db.execute(
            "SELECT * FROM household_plans WHERE houseId=? AND kind='scene' AND due IS NOT NULL", (house,)
        )],
        "roomRules": [dict(r) for r in db.execute("SELECT * FROM room_rules WHERE houseId=?", (house,))],
    }


def save(db, house, data):
    key = new_id("backup")
    db.execute("INSERT INTO backups VALUES (?,?,?)", (key, house, json.dumps(data)))
    return key


def backup_ids(db, house):
    return [row["id"] for row in db.execute(
        "SELECT id FROM backups WHERE houseId=? ORDER BY rowid DESC", (house,)
    )]


def load(db, house, key):
    row = db.execute("SELECT data FROM backups WHERE id=? AND houseId=?", (key, house)).fetchone()
    return json.loads(row["data"]) if row else None


def restore_rooms(db, house, rooms, rules):
    for room in rooms:
        house_store.save_room(db, house, room["roomId"], room["name"])
    db.execute("DELETE FROM room_rules WHERE houseId=?", (house,))
    for rule in rules:
        db.execute("INSERT INTO room_rules VALUES (?,?,?,?)",
                   (house, rule["roomId"], rule["username"], rule["data"]))


def remove_room(db, house, room):
    db.execute("UPDATE furniture SET roomId=NULL WHERE houseId=? AND roomId=?", (house, room))
    db.execute("DELETE FROM rooms WHERE houseId=? AND roomId=?", (house, room))


def item_ids(db, house):
    return [r["itemId"] for r in db.execute("SELECT itemId FROM furniture WHERE houseId=?", (house,))]


def removed_devices(db, house):
    return {r["target"] for r in db.execute(
        "SELECT target FROM access_changes WHERE houseId=? AND kind='removed-device'", (house,)
    )}


def archive_item(db, house, item):
    db.execute(
        """UPDATE furniture SET roomId=NULL,removedAt=COALESCE(removedAt,CURRENT_TIMESTAMP)
           WHERE houseId=? AND itemId=?""", (house, item)
    )


def restore_item(db, house, item, scale):
    db.execute(
        "UPDATE furniture SET removedAt=NULL,iconScale=? WHERE houseId=? AND itemId=?",
        (scale, house, item),
    )


def restore_scenes(db, house, scenes, triggers, timers):
    for row in db.execute("SELECT id FROM scenes WHERE houseId=?", (house,)):
        key = row["id"]
        db.execute("DELETE FROM triggers WHERE sceneId=?", (key,))
        db.execute("DELETE FROM scene_timers WHERE sceneId=?", (key,))
        db.execute("INSERT OR IGNORE INTO retired_scenes VALUES (?)", (key,))
    for scene in scenes:
        db.execute("DELETE FROM retired_scenes WHERE id=?", (scene["id"],))
        db.execute(
            "UPDATE scenes SET name=?,actions=?,version=version+1 WHERE id=? AND houseId=?",
            (scene["name"], scene["actions"], scene["id"], house),
        )
    for trigger in triggers:
        db.execute(
            """INSERT INTO triggers(sceneId,username,deviceId,metric,threshold,direction,roomId)
               VALUES (?,?,?,?,?,?,?)""",
            (trigger["sceneId"], trigger["username"], trigger["deviceId"], trigger["metric"],
             trigger["threshold"], trigger.get("direction", "above"), trigger.get("roomId")),
        )
    for timer in timers:
        control_store.set_scene_timer(db, timer["sceneId"], timer["username"], timer["scheduledAt"])


def restore_types(db, house, types):
    db.execute("""INSERT OR IGNORE INTO retired_types
                  SELECT houseId,typeId FROM furniture_types WHERE houseId=?""", (house,))
    for key in types:
        db.execute("DELETE FROM retired_types WHERE houseId=? AND typeId=?", (house, key))


def invalidate_routes(db, house):
    db.execute(
        """UPDATE scene_actions SET status='denied',resultAt=? WHERE status='waiting'
           AND runId IN (SELECT id FROM scene_runs WHERE houseId=?)""", (time.time(), house)
    )
    db.execute("UPDATE commands SET status='denied' WHERE houseId=? AND status='pending'", (house,))
    db.execute(
        """UPDATE gateways SET seen=0,connection=?,codeHash=NULL,inventory=NULL WHERE id IN
           (SELECT gatewayId FROM bindings WHERE houseId=? AND active=1)""",
        (new_id("restore"), house),
    )
