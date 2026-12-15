"""控制链路使用调用方的同一事务读取台账、权限与映射，保存命令、回执和采样。"""

import json
import time

from backend.core.database import new_id

GATEWAY_LEASE = 15
COMMAND_TIMEOUT = 8

DEVICE = """SELECT d.houseId,d.deviceId,f.itemId,f.name,f.note,f.roomId,f.typeId,f.placed,f.enabled,f.removedAt,t.icon
 FROM devices d JOIN furniture f USING(houseId,itemId) JOIN furniture_types t USING(houseId,typeId)"""
ROUTE = """SELECT m.*,b.houseId,b.gatewayId,g.connection,g.seen,g.inventory,
 f.roomId,f.roomRevision,f.placed,f.enabled,f.removedAt,room.name AS roomName FROM mappings m
 JOIN bindings b ON b.id=m.binding JOIN gateways g ON g.id=b.gatewayId
 JOIN devices d ON d.houseId=b.houseId AND d.deviceId=m.deviceId
 JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
 LEFT JOIN rooms room ON room.houseId=f.houseId AND room.roomId=f.roomId WHERE b.active=1"""


def registered_gateway(db, gateway):
    return db.execute("SELECT * FROM gateways WHERE id=?", (gateway,)).fetchone()


def record_heartbeat(db, gateway, now):
    db.execute("UPDATE gateways SET seen=? WHERE id=?", (now, gateway))


def visible_device_rows(db, house):
    return db.execute(DEVICE + " WHERE d.houseId=? AND f.removedAt IS NULL", (house,))


def state_history(db, house, device):
    return db.execute(
        """SELECT l.*,c.username,c.source AS commandSource FROM state_logs l
        LEFT JOIN commands c ON c.id=l.commandId AND c.houseId=l.houseId
        AND c.deviceId=l.deviceId AND c.mapping=l.mapping AND c.connection=l.connection
        WHERE l.houseId=? AND l.deviceId=? ORDER BY l.id""",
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


def save_command(db, house, user, device, rid, route, values, now, source):
    key = new_id("cmd")
    db.execute(
        """INSERT INTO commands(id,houseId,username,deviceId,requestId,binding,mapping,connection,data,status,created,source)
        VALUES (?,?,?,?,?,?,?,?,?,'pending',?,?)""",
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
            source,
        ),
    )
    return key


def retry_command(db, key, now):
    db.execute("UPDATE commands SET status='pending',created=? WHERE id=?", (now, key))


def expire_commands(db, now):
    db.execute(
        """UPDATE commands SET status=CASE status WHEN 'sent' THEN 'timeout' ELSE 'denied' END,
        timedOutAt=CASE status WHEN 'sent' THEN ? ELSE timedOutAt END
        WHERE status IN ('pending','sent') AND created<?""",
        (now, now - COMMAND_TIMEOUT),
    )


def outgoing_commands(db, gateway):
    return db.execute(
        """SELECT c.*,r.sceneId,r.definition,
         (SELECT e.roomId FROM environment_decisions e WHERE e.commandId=c.id LIMIT 1) AS environmentRoom
         FROM commands c JOIN bindings b ON b.id=c.binding
        LEFT JOIN scene_actions a ON a.commandId=c.id LEFT JOIN scene_runs r ON r.id=a.runId
        WHERE b.gatewayId=? AND c.status='pending'""",
        (gateway,),
    ).fetchall()


def command_status(db, key, status):
    db.execute("UPDATE commands SET status=? WHERE id=?", (status, key))


def receive_command(db, route, key, status, now=None, values=None):
    return db.execute(
        """UPDATE commands SET status=?,confirmedAt=COALESCE(confirmedAt,?),
        confirmedValues=COALESCE(confirmedValues,?) WHERE id=? AND binding=? AND mapping=? AND connection=?
        AND (status IN ('sent','timeout') OR (status='failed' AND ?='failed'))""",
        (status, now, json.dumps(values) if values is not None else None,
         key, route["binding"], route["id"], route["connection"], status),
    ).rowcount


def save_state(db, route, seq, now, source, values, command=None):
    db.execute(
        """INSERT OR IGNORE INTO state_logs(houseId,deviceId,mapping,connection,seq,at,source,state,commandId)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            route["houseId"],
            route["deviceId"],
            route["id"],
            route["connection"],
            seq,
            now,
            source,
            json.dumps(values),
            command,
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
        "SELECT at,state,mapping,connection FROM state_logs WHERE houseId=? AND deviceId=? ORDER BY id DESC LIMIT 1",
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
        "SELECT deviceId,metric,threshold,direction,roomId FROM triggers WHERE sceneId=?",
        (scene,),
    ).fetchone()
    if row is None:
        return None
    trigger = {"deviceId": row["deviceId"], "metric": row["metric"], row["direction"]: row["threshold"]}
    if row["roomId"] is not None:
        trigger["roomId"] = row["roomId"]
    return trigger


def save_scene(db, house, name, actions, trigger, user, key=None):
    if key is None:
        key = new_id("scene")
        db.execute(
            "INSERT INTO scenes(id,houseId,name,actions) VALUES (?,?,?,?)", (key, house, name, json.dumps(actions))
        )
    else:
        prior = active_scene(db, house, key)
        if prior["name"] != name or json.loads(prior["actions"]) != actions or trigger != scene_trigger(db, key):
            db.execute("UPDATE scenes SET name=?,actions=?,version=version+1 WHERE id=? AND houseId=?",
                       (name, json.dumps(actions), key, house))
    if trigger == scene_trigger(db, key):
        return key
    db.execute("DELETE FROM triggers WHERE sceneId=?", (key,))
    if trigger is not None:
        direction = "below" if "below" in trigger else "above"
        db.execute(
            "INSERT INTO triggers(sceneId,username,deviceId,metric,threshold,direction,roomId) VALUES (?,?,?,?,?,?,?)",
            (key, user, trigger["deviceId"], trigger["metric"], trigger[direction], direction, trigger.get("roomId")),
        )
    return key


def scene_timer(db, scene):
    return db.execute("SELECT * FROM scene_timers WHERE sceneId=?", (scene,)).fetchone()


def set_scene_timer(db, scene, user, scheduled_at):
    prior = scene_timer(db, scene)
    if scheduled_at is None:
        db.execute("DELETE FROM scene_timers WHERE sceneId=?", (scene,))
    elif not prior or prior["scheduledAt"] != scheduled_at:
        db.execute("INSERT OR REPLACE INTO scene_timers VALUES (?,?,?)", (scene, user, scheduled_at))


def command_receipt(db, key):
    return db.execute("SELECT * FROM commands WHERE id=?", (key,)).fetchone()


def receipt_matches(command, values):
    if not command or command["status"] != "ok" or not command["confirmedValues"]:
        return False
    confirmed = json.loads(command["confirmedValues"])
    return all(confirmed.get(key) == value for key, value in values.items())


def due_timers(db, after, now):
    return db.execute(
        """SELECT t.*,s.houseId FROM scene_timers t JOIN scenes s ON s.id=t.sceneId
        WHERE t.scheduledAt>? AND t.scheduledAt<=? AND s.id NOT IN (SELECT id FROM retired_scenes)
        AND NOT EXISTS (SELECT 1 FROM scene_timer_fires f WHERE f.sceneId=t.sceneId AND f.scheduledAt=t.scheduledAt)
        ORDER BY t.scheduledAt,t.sceneId""",
        (after, now),
    ).fetchall()


def scene_plan_at(db, house, scene, due, exclude=None):
    return db.execute("""SELECT 1 FROM household_plans WHERE houseId=? AND kind='scene'
        AND target=? AND due=? AND id IS NOT ?""", (house, scene, due, exclude)).fetchone()


def claim_timer(db, timer):
    return db.execute("INSERT OR IGNORE INTO scene_timer_fires VALUES (?,?)",
                      (timer["sceneId"], timer["scheduledAt"])).rowcount


def start_run(db, scene, house, user, source, now, definition, rejection=None):
    key = new_id("run")
    db.execute(
        """INSERT INTO scene_runs(id,sceneId,houseId,username,source,created,definition,rejection)
        VALUES (?,?,?,?,?,?,?,?)""",
        (key, scene, house, user, source, now, json.dumps(definition),
         json.dumps(rejection) if rejection else None),
    )
    return key


def schedule_action(db, run, action, route):
    key = new_id("action")
    db.execute(
        """INSERT INTO scene_actions(id,runId,deviceId,data,binding,mapping,due,status,reason,onlyIfVacant)
        VALUES (?,?,?,?,?,?,?,'waiting',?,?)""",
        (
            key,
            run,
            action["deviceId"],
            json.dumps(action["settings"]),
            route["binding"] if route else None,
            route["id"] if route else None,
            action["due"],
            action.get("reason"),
            action.get("onlyIfVacant", False),
        ),
    )
    return key


def due_actions(db, now):
    return db.execute(
        """SELECT a.*,r.houseId,r.username,r.sceneId,r.source AS runSource,r.definition
        FROM scene_actions a JOIN scene_runs r ON r.id=a.runId
        WHERE a.status='waiting' AND a.due<=? ORDER BY a.due,a.rowid""",
        (now,),
    ).fetchall()


def action_status(db, action, status, command=None, reason=None):
    db.execute(
        "UPDATE scene_actions SET status=?,commandId=?,reason=?,resultAt=? WHERE id=?",
        (status, command, reason, None if status in ('pending', 'sent') else time.time(), action),
    )


def climate_values(db, action, settings):
    db.execute("UPDATE scene_actions SET data=? WHERE id=?", (json.dumps(settings), action))


def command_failure(db, command, message):
    db.execute("UPDATE scene_actions SET failure=? WHERE commandId=?", (message, command))


def refresh_actions(db, now):
    db.execute("""UPDATE scene_actions SET status=c.status,
        resultAt=CASE WHEN c.status='sent' THEN NULL ELSE ? END,
        timeoutAt=CASE WHEN c.status='timeout' THEN COALESCE(timeoutAt,?) ELSE timeoutAt END
        FROM commands c WHERE c.id=scene_actions.commandId
        AND scene_actions.status IN ('pending','sent','timeout')
        AND scene_actions.status<>c.status""", (now, now))
    db.execute("""WITH outcomes AS (
        SELECT a.runId,
            CASE WHEN SUM(a.status='ok')=COUNT(*) THEN 'success'
                 WHEN SUM(a.status='ok')>0 THEN 'partial' ELSE 'incomplete' END AS outcome
        FROM scene_actions a JOIN scene_runs r ON r.id=a.runId
        WHERE r.created IS NOT NULL AND r.firstStatus IS NULL
        GROUP BY a.runId HAVING SUM(a.status IN ('waiting','pending','sent'))=0
        )
        UPDATE scene_runs SET firstStatus=outcomes.outcome,firstFinishedAt=?
        FROM outcomes WHERE outcomes.runId=scene_runs.id""", (now,))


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


def save_sample(db, route, seq, readings, now):
    db.execute(
        """INSERT INTO samples(houseId,roomId,deviceId,mapping,connection,seq,data,at,roomRevision)
        VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            route["houseId"],
            route["roomId"],
            route["deviceId"],
            route["id"],
            route["connection"],
            seq,
            json.dumps(readings),
            now,
            route["roomRevision"],
        ),
    )


def room_samples(db, house, room, since, now):
    return db.execute(
        """SELECT s.data,s.at,s.deviceId,s.mapping,s.connection,m.childId,g.inventory FROM samples s
        JOIN mappings m ON m.id=s.mapping JOIN bindings b ON b.id=m.binding
        JOIN gateways g ON g.id=b.gatewayId
        JOIN devices d ON d.houseId=b.houseId AND d.deviceId=m.deviceId
        JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
        WHERE b.active=1 AND b.houseId=? AND s.houseId=b.houseId AND s.roomId=? AND f.roomId=s.roomId
        AND s.roomRevision=f.roomRevision AND s.deviceId=m.deviceId AND s.at BETWEEN ? AND ?
        AND f.placed=1 AND f.enabled=1 AND f.removedAt IS NULL AND m.verified=g.connection
        AND s.connection=g.connection AND g.seen>?
        AND s.seq > m.snapshotSeq
        ORDER BY s.at DESC,s.id DESC""",
        (house, room, since, now, now - GATEWAY_LEASE),
    )


def sensor_reading(db, route, metric, since, now):
    for sample in db.execute(
        """SELECT data FROM samples WHERE houseId=? AND deviceId=? AND roomId=?
        AND mapping=? AND connection=? AND roomRevision=? AND seq>?
        AND at BETWEEN ? AND ? ORDER BY at DESC,seq DESC""",
        (route["houseId"], route["deviceId"], route["roomId"],
         route["id"], route["connection"], route["roomRevision"], route["snapshotSeq"], since, now),
    ):
        readings = json.loads(sample["data"])
        if metric in readings:
            return readings[metric]
    return None


def find_run(db, house, run):
    return db.execute(
        "SELECT * FROM scene_runs WHERE id=? AND houseId=?", (run, house)
    ).fetchone()


def run_actions(db, run):
    return db.execute(
        """SELECT a.id,a.deviceId,a.data,a.due,a.status,a.reason,a.failure,a.timeoutAt,a.commandId,
        c.confirmedAt,c.confirmedValues FROM scene_actions a LEFT JOIN commands c ON c.id=a.commandId
        WHERE a.runId=? ORDER BY a.rowid""",
        (run,),
    )


def scene_history(db, house, scene, user):
    return db.execute(
        """SELECT * FROM scene_runs WHERE houseId=? AND sceneId=? AND (? IS NULL OR username=?)
        ORDER BY rowid DESC LIMIT 30""",
        (house, scene, user, user),
    )


def pending_command(db, house, device, route=None):
    query = "SELECT 1 FROM commands WHERE houseId=? AND deviceId=? AND status IN ('pending','sent')"
    parameters = (house, device)
    if route is not None:
        query += " AND mapping=? AND connection=?"
        parameters += (route["id"], route["connection"])
    return db.execute(query + " LIMIT 1", parameters).fetchone()


def last_manual_control(db, route, after):
    return db.execute(
        """SELECT MAX(at) FROM (
            SELECT confirmedAt AS at FROM commands c WHERE houseId=? AND deviceId=? AND mapping=? AND connection=?
            AND status='ok' AND confirmedAt>? AND source IN ('manual','assistant','scene-manual','preference','guard')
            AND NOT EXISTS (SELECT 1 FROM json_each(c.data) p
                            WHERE json_extract(c.confirmedValues,'$.' || p.key) IS NOT p.value)
            UNION ALL
            SELECT at FROM state_logs WHERE houseId=? AND deviceId=? AND mapping=? AND connection=?
            AND at>? AND source IN ('physical','physical_snapshot')
        )""",
        (route["houseId"], route["deviceId"], route["id"], route["connection"], after,
         route["houseId"], route["deviceId"], route["id"], route["connection"], after),
    ).fetchone()[0]
