"""控制链路使用调用方的同一事务读取台账、权限与映射，保存命令、回执和采样。"""

import json

from backend.core.database import new_id

GATEWAY_LEASE = 15

DEVICE = """SELECT d.houseId,d.deviceId,f.itemId,f.name,f.roomId,f.typeId,f.enabled,f.removedAt,t.icon
 FROM devices d JOIN furniture f USING(houseId,itemId) JOIN furniture_types t USING(houseId,typeId)"""
ROUTE = """SELECT m.*,b.houseId,b.gatewayId,g.connection,g.seen,g.inventory,
 f.roomId,f.enabled,f.removedAt FROM mappings m
 JOIN bindings b ON b.id=m.binding JOIN gateways g ON g.id=b.gatewayId
 JOIN devices d ON d.houseId=b.houseId AND d.deviceId=m.deviceId
 JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId WHERE b.active=1"""


def registered_gateway(db, gateway):
    return db.execute("SELECT * FROM gateways WHERE id=?", (gateway,)).fetchone()


def record_heartbeat(db, gateway, now):
    db.execute("UPDATE gateways SET seen=? WHERE id=?", (now, gateway))


def visible_device_rows(db, house):
    return db.execute(DEVICE + " WHERE d.houseId=? AND f.removedAt IS NULL", (house,))


def state_history(db, house, device):
    return db.execute(
        "SELECT * FROM state_logs WHERE houseId=? AND deviceId=? ORDER BY id",
        (house, device),
    )


def route(db, house, device):
    return db.execute(
        ROUTE + " AND b.houseId=? AND m.deviceId=?", (house, device)
    ).fetchone()


def child_route(db, gateway, child):
    return db.execute(
        ROUTE + " AND b.gatewayId=? AND m.childId=?", (gateway, child)
    ).fetchone()


def gateway_routes(db, gateway):
    return db.execute(ROUTE + " AND b.gatewayId=?", (gateway,)).fetchall()


def find_device(db, house, device):
    return db.execute(
        DEVICE + " WHERE d.houseId=? AND d.deviceId=?", (house, device)
    ).fetchone()


def capabilities(db, row):
    return {
        r["key"]: json.loads(r["definition"])
        for r in db.execute(
            "SELECT key,definition FROM capabilities WHERE houseId=? AND typeId=?",
            (row["houseId"], row["typeId"]),
        )
    }


def role(db, house, user):
    row = db.execute(
        "SELECT role FROM memberships WHERE houseId=? AND username=?", (house, user)
    ).fetchone()
    return row[0] if row else None


def has_device_grant(db, row, user):
    return (
        db.execute(
            """SELECT 1 FROM grants WHERE houseId=? AND username=? AND
        ((kind='device' AND target=?) OR (kind='room' AND target=?))""",
            (row["houseId"], user, row["deviceId"], row["roomId"]),
        ).fetchone()
        is not None
    )


def living_room(db, house):
    row = db.execute(
        "SELECT roomId FROM living_rooms WHERE houseId=?", (house,)
    ).fetchone()
    return row[0] if row else None


def has_scene_grant(db, house, user, scene):
    return (
        db.execute(
            "SELECT 1 FROM grants WHERE houseId=? AND username=? AND kind='scene' AND target=?",
            (house, user, scene),
        ).fetchone()
        is not None
    )


def request_command(db, house, user, request_id):
    return db.execute(
        "SELECT * FROM commands WHERE houseId=? AND username=? AND requestId=?",
        (house, user, request_id),
    ).fetchone()


def save_command(db, house, user, device, rid, route, values, now):
    key = new_id("cmd")
    db.execute(
        "INSERT INTO commands VALUES (?,?,?,?,?,?,?,?,?,'pending',?)",
        (
            key,
            house,
            user,
            device,
            rid,
            route["binding"],
            route["id"],
            route["connection"],
            json.dumps(values),
            now,
        ),
    )
    return key


def retry_command(db, key, now):
    db.execute("UPDATE commands SET status='pending',created=? WHERE id=?", (now, key))


def expire_commands(db, cutoff):
    db.execute(
        """UPDATE commands SET status=CASE status WHEN 'sent' THEN 'timeout' ELSE 'denied' END
        WHERE status IN ('pending','sent') AND created<?""",
        (cutoff,),
    )


def outgoing_commands(db, gateway):
    return db.execute(
        """SELECT c.*,r.sceneId FROM commands c JOIN bindings b ON b.id=c.binding
        LEFT JOIN scene_actions a ON a.commandId=c.id LEFT JOIN scene_runs r ON r.id=a.runId
        WHERE b.gatewayId=? AND c.status IN ('pending','sent')""",
        (gateway,),
    ).fetchall()


def command_status(db, key, status):
    db.execute("UPDATE commands SET status=? WHERE id=?", (status, key))


def receive_command(db, route, key, status):
    previous = ("sent", "timeout", status)
    return db.execute(
        """UPDATE commands SET status=? WHERE id=? AND mapping=? AND connection=?
        AND status IN (?,?,?)""",
        (status, key, route["id"], route["connection"], *previous),
    ).rowcount


def save_state(db, route, seq, now, source, values):
    db.execute(
        """INSERT OR IGNORE INTO state_logs(houseId,deviceId,mapping,connection,seq,at,source,state)
        VALUES (?,?,?,?,?,?,?,?)""",
        (
            route["houseId"],
            route["deviceId"],
            route["id"],
            route["connection"],
            seq,
            now,
            source,
            json.dumps(values),
        ),
    )
    db.execute(
        """UPDATE mappings SET snapshotSeq=?,verified=?,lastSeq=? WHERE id=?""",
        (
            seq if route["verified"] != route["connection"] else route["snapshotSeq"],
            route["connection"],
            seq,
            route["id"],
        ),
    )


def last_state(db, house, device):
    return db.execute(
        "SELECT at,state FROM state_logs WHERE houseId=? AND deviceId=? ORDER BY id DESC LIMIT 1",
        (house, device),
    ).fetchone()


def house_scenes(db, house):
    return db.execute(
        "SELECT id,name FROM scenes WHERE houseId=? AND id NOT IN (SELECT id FROM retired_scenes)",
        (house,),
    )


def active_scene(db, house, scene):
    return db.execute(
        "SELECT * FROM scenes WHERE houseId=? AND id=? AND id NOT IN (SELECT id FROM retired_scenes)",
        (house, scene),
    ).fetchone()


def scene_trigger(db, scene):
    row = db.execute(
        "SELECT deviceId,metric,threshold AS above FROM triggers WHERE sceneId=?",
        (scene,),
    ).fetchone()
    return dict(row) if row else None


def save_scene(db, house, name, actions, trigger, user, key=None):
    if key is None:
        key = new_id("scene")
        db.execute(
            "INSERT INTO scenes VALUES (?,?,?,?)", (key, house, name, json.dumps(actions))
        )
    else:
        db.execute(
            "UPDATE scenes SET name=?,actions=? WHERE id=? AND houseId=?",
            (name, json.dumps(actions), key, house),
        )
    if trigger == scene_trigger(db, key):
        return key
    db.execute("DELETE FROM triggers WHERE sceneId=?", (key,))
    if trigger is not None:
        db.execute(
            "INSERT INTO triggers VALUES (?,?,?,?,?)",
            (key, user, trigger["deviceId"], trigger["metric"], trigger["above"]),
        )
    return key


def start_run(db, scene, house, user):
    key = new_id("run")
    db.execute("INSERT INTO scene_runs VALUES (?,?,?,?)", (key, scene, house, user))
    return key


def schedule_action(db, run, action, route):
    db.execute(
        """INSERT INTO scene_actions(id,runId,deviceId,data,binding,mapping,due,status,reason)
        VALUES (?,?,?,?,?,?,?,'waiting',?)""",
        (
            new_id("action"),
            run,
            action["deviceId"],
            json.dumps(action["settings"]),
            route["binding"] if route else None,
            route["id"] if route else None,
            action["due"],
            action.get("reason"),
        ),
    )


def due_actions(db, now):
    return db.execute(
        """SELECT a.*,r.houseId,r.username,r.sceneId FROM scene_actions a JOIN scene_runs r ON r.id=a.runId
        WHERE a.status='waiting' AND a.due<=? ORDER BY a.due,a.rowid""",
        (now,),
    ).fetchall()


def action_status(db, action, status, command=None, reason=None):
    db.execute(
        "UPDATE scene_actions SET status=?,commandId=?,reason=? WHERE id=?",
        (status, command, reason, action),
    )


def refresh_actions(db):
    db.execute("""UPDATE scene_actions SET status=(SELECT status FROM commands c WHERE c.id=scene_actions.commandId)
        WHERE commandId IS NOT NULL AND status IN ('pending','sent','timeout')""")


def sample_triggers(db, house, device):
    return db.execute(
        """SELECT t.* FROM triggers t JOIN scenes s ON t.sceneId=s.id
        WHERE s.houseId=? AND t.deviceId=? AND s.id NOT IN (SELECT id FROM retired_scenes)""",
        (house, device),
    ).fetchall()


def last_sample_seq(db, route):
    return db.execute(
        "SELECT max(seq) FROM samples WHERE mapping=? AND connection=?",
        (route["id"], route["connection"]),
    ).fetchone()[0]


def save_sample(db, route, seq, readings):
    db.execute(
        """INSERT INTO samples(houseId,roomId,deviceId,mapping,connection,seq,data)
        VALUES (?,?,?,?,?,?,?)""",
        (
            route["houseId"],
            route["roomId"],
            route["deviceId"],
            route["id"],
            route["connection"],
            seq,
            json.dumps(readings),
        ),
    )


def room_samples(db, house, room, lease_cutoff):
    return db.execute(
        """SELECT s.data,m.childId,g.inventory FROM samples s
        JOIN mappings m ON m.id=s.mapping JOIN bindings b ON b.id=m.binding
        JOIN gateways g ON g.id=b.gatewayId
        JOIN devices d ON d.houseId=b.houseId AND d.deviceId=m.deviceId
        JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
        WHERE b.active=1 AND b.houseId=? AND s.houseId=b.houseId AND s.roomId=? AND f.roomId=s.roomId
        AND f.enabled=1 AND f.removedAt IS NULL AND m.verified=g.connection
        AND s.connection=g.connection AND g.seen>?
        AND s.seq > m.snapshotSeq
        ORDER BY s.id DESC""",
        (house, room, lease_cutoff),
    )


def find_run(db, house, run):
    return db.execute(
        "SELECT * FROM scene_runs WHERE id=? AND houseId=?", (run, house)
    ).fetchone()


def run_actions(db, run):
    return db.execute(
        "SELECT deviceId,status,reason FROM scene_actions WHERE runId=? ORDER BY rowid",
        (run,),
    )
