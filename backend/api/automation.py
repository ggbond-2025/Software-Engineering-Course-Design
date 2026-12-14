import asyncio
import json
import time

from backend.services import journal, planning
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from backend.models import control_store as store
from backend.services import assistant as personal, environment as room_rules, strategy
from backend.api.auth import session
from backend.services.control import allowed, can_run, check_configuration_device, check_settings, configuration_issue
from backend.models.control_store import role
from backend.core.database import new_id, transaction, types_by_id
from backend.api.devices import view
from backend.api.gateways import connected
from backend.api.houses import audit, read_layout
from backend.services.ledger import export_file, update_item
from backend.models.validation import Problem, check, string

router = APIRouter()


@router.post("/api/assistant/commands")
def assistant(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        return strategy.single(
            db, info["houseId"], info["username"],
            string(payload.get("deviceId"), "deviceId"), payload.get("values"),
            request_id=string(payload.get("requestId"), "requestId"),
            source="assistant",
        )

@router.get("/api/assistant/devices/{device}")
def assistant_query(device: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        return personal.query(db, info["houseId"], info["username"], device)


@router.get("/api/assistant/preferences")
def preferences(request: Request):
    with transaction() as db:
        info = session(db, request)
        return personal.preferences(db, info["houseId"], info["username"])


@router.post("/api/assistant/preferences/{device}")
def preference_action(device: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        return personal.preference_action(db, info["houseId"], info["username"], device, payload)


@router.get("/api/me/permissions")
def permissions(request: Request):
    with transaction() as db:
        info = session(db, request)
        return dict(
            role=info["role"],
            grants=[
                dict(r)
                for r in db.execute(
                    "SELECT id,kind,target FROM grants WHERE houseId=? AND username=?",
                    (info["houseId"], info["username"]),
                )
            ],
            devices={
                r["deviceId"]: list(r["capabilities"])
                for r in view(db, info["houseId"], info["username"])
            },
        )


@router.get("/api/house/grants")
def house_grants(request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        return [
            dict(r)
            for r in db.execute("SELECT * FROM grants WHERE houseId=?", (house,))
        ]


@router.post("/api/grants")
def grant(payload: dict, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        user = string(payload.get("username"), "username")
        check(role(db, house, user), "username", "目标尚未入屋")
        kind = payload.get("kind")
        target = string(payload.get("target"), "target")
        queries = {
            "room": "SELECT 1 FROM rooms WHERE houseId=? AND roomId=?",
            "device": "SELECT 1 FROM devices JOIN furniture USING(houseId,itemId) WHERE houseId=? AND deviceId=? AND removedAt IS NULL",
            "scene": "SELECT 1 FROM scenes WHERE houseId=? AND id=?",
        }
        check(
            kind in queries and db.execute(queries[kind], (house, target)).fetchone(),
            "target",
            "本屋中找不到授权目标",
        )
        row = db.execute(
            "SELECT id FROM grants WHERE houseId=? AND username=? AND kind=? AND target=?",
            (house, user, kind, target),
        ).fetchone()
        if row:
            return {"id": row[0]}
        if kind == "device":
            check_configuration_device(db, house, target, "target", require_enabled=False)
        key = new_id("grant")
        db.execute(
            "INSERT INTO grants VALUES (?,?,?,?,?)", (key, house, user, kind, target)
        )
        journal.record(db, house, session(db, request)['username'], 'management', '授权 · ' + user + ' · ' + target)
        audit(db, house, "grant", key, [user, kind, target])
        return {"id": key}


@router.delete("/api/grants/{key}")
def revoke_grant(key: str, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        check(
            db.execute(
                "DELETE FROM grants WHERE id=? AND houseId=?", (key, house)
            ).rowcount,
            "grant",
            "找不到授权",
            404,
        )
        journal.record(db, house, session(db, request)['username'], 'management', '撤销授权 · ' + key)
        audit(db, house, "grant", key, None)
    return Response(status_code=204)


@router.post("/api/scenes")
def create_scene(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return strategy.save_scene(db, info["houseId"], info["username"], payload)


@router.get("/api/scenes/{sceneId}/targets")
def scene_targets(sceneId: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        house = info['houseId']
        scene = store.active_scene(db, house, sceneId)
        check(scene and can_run(db, house, info['username'], sceneId), 'scene', '无权查看场景', 403)
        actions = json.loads(scene['actions'])
        visible = [a for a in actions if target_visible(
            db, info, store.find_device(db, house, a['deviceId']),
            a['values'] if 'values' in a else {'climate': a.get('climate')})]
        return {'actions': visible, 'restricted': len(actions) != len(visible)}


@router.get("/api/scenes/{sceneId}")
def scene_definition(sceneId: str, request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        scene = store.active_scene(db, house, sceneId)
        check(scene, "scene", "找不到场景", 404)
        definition = {
            "id": scene["id"],
            "name": scene["name"],
            "actions": json.loads(scene["actions"]),
            "trigger": store.scene_trigger(db, sceneId),
        }
        timer = store.scene_timer(db, sceneId)
        if timer:
            definition["scheduledAt"] = timer["scheduledAt"]
        return definition


@router.put("/api/scenes/{sceneId}")
def update_scene(sceneId: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return strategy.save_scene(db, info["houseId"], info["username"], payload, sceneId)


@router.post("/api/scenes/{sceneId}/runs")
def run_scene(sceneId: str, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        outcome = strategy.run_scene(db, info["houseId"], info["username"], sceneId)
        if isinstance(outcome, Problem):
            return JSONResponse(outcome.detail, status_code=outcome.status)
        return outcome


@router.get("/api/house/environment-map")
def environment_map(request: Request):
    with transaction() as db:
        house = session(db, request, True)['houseId']
        result = {}
        now = time.time()
        for row in db.execute('SELECT roomId FROM rooms WHERE houseId=?', (house,)):
            room = row['roomId']
            rules = room_rules.configuration(db, house, room)
            readings, _, _ = room_rules.room_conditions(
                db, house, room, now, rules['sampleSeconds'], rules['vacantSeconds'])
            result[room] = readings
        return result


@router.get("/api/house/rooms/{room}/environment")
def environment(room: str, request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        check(
            db.execute("SELECT 1 FROM rooms WHERE houseId=? AND roomId=?", (house, room)).fetchone(),
            "roomId", "当前房屋没有此房间", 404,
        )
        triggers = db.execute(
            """SELECT s.id,s.name,s.actions,t.deviceId,t.metric,t.threshold,t.direction,t.roomId
            FROM triggers t JOIN scenes s ON s.id=t.sceneId
            LEFT JOIN devices d ON d.houseId=s.houseId AND d.deviceId=t.deviceId
            LEFT JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
            WHERE s.houseId=? AND (t.roomId=? OR (t.roomId IS NULL AND f.roomId=? AND f.removedAt IS NULL))
            AND s.id NOT IN (SELECT id FROM retired_scenes)
            ORDER BY s.rowid""",
            (house, room, room),
        )
        rules = room_rules.configuration(db, house, room)
        readings, sample_times, vacant_since = room_rules.room_conditions(
            db, house, room, time.time(), rules["sampleSeconds"], rules["vacantSeconds"],
        )
        decisions = db.execute(
            """SELECT e.at,e.deviceId,e.reason,e.context,c.status,c.confirmedAt,c.confirmedValues
            FROM environment_decisions e LEFT JOIN commands c ON c.id=e.commandId
            WHERE e.houseId=? AND e.roomId=? ORDER BY e.id DESC LIMIT 20""", (house, room),
        )
        policies = []
        for trigger in triggers:
            entry = dict(trigger)
            actions = json.loads(entry.pop("actions"))
            source_issue = configuration_issue(db, house, entry["deviceId"], entry["roomId"])
            if source_issue:
                entry["issue"] = "读数来源：" + source_issue
            else:
                for action in actions:
                    target_issue = configuration_issue(db, house, action["deviceId"], entry["roomId"])
                    if target_issue:
                        entry["issue"] = "执行目标：" + target_issue
                        break
            policies.append(entry)
        return {"readings": readings, "sampleTimes": sample_times, "vacantSince": vacant_since,
                "rules": rules, "decisions": [
                    dict(row, context=json.loads(row["context"]),
                         confirmedValues=json.loads(row["confirmedValues"]) if row["confirmedValues"] else None)
                    for row in decisions
                ],
                "policies": policies}


@router.put("/api/house/rooms/{room}/environment")
def save_environment(room: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        house = info["houseId"]
        check(db.execute("SELECT 1 FROM rooms WHERE houseId=? AND roomId=?", (house, room)).fetchone(),
              "roomId", "当前房屋没有此房间", 404)
        return room_rules.set_configuration(db, house, room, info["username"], payload)


@router.delete("/api/scenes/{sceneId}/trigger", status_code=204)
def stop_trigger(sceneId: str, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        deleted = db.execute(
            "DELETE FROM triggers WHERE sceneId IN (SELECT id FROM scenes WHERE id=? AND houseId=?)",
            (sceneId, house),
        )
        check(deleted.rowcount == 1, "scene", "未找到本屋的自动触发策略", 404)
    return Response(status_code=204)


@router.get("/api/scenes")
def scenes(request: Request):
    with transaction() as db:
        info = session(db, request)
        house = info["houseId"]
        return [
            dict(id=r["id"], name=r["name"])
            for r in store.house_scenes(db, house)
            if can_run(db, house, info["username"], r["id"])
        ]


@router.get("/api/scene-runs/{runId}")
def result(runId: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        row = store.find_run(db, info["houseId"], runId)
        check(
            row
            and (
                info["role"] == "admin"
                or row["username"] == info["username"]
                and can_run(db, info["houseId"], info["username"], row["sceneId"])
            ),
            "run",
            "无权查看场景结果",
            403,
        )
        return run_result(db, info, row)


@router.get("/api/scenes/{sceneId}/runs")
def history(sceneId: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        house = info["houseId"]
        check(store.active_scene(db, house, sceneId) and can_run(db, house, info["username"], sceneId),
              "scene", "无权查看场景历史", 403)
        user = None if info["role"] == "admin" else info["username"]
        return [run_result(db, info, row) for row in store.scene_history(db, house, sceneId, user)]


def run_result(db, info, row):
    definition = json.loads(row["definition"]) if row["definition"] else None
    names = definition["deviceNames"] if definition else {}
    rejection = json.loads(row["rejection"]) if row["rejection"] else None
    admin = info["role"] == "admin"
    restricted = False
    actions = []
    for action in store.run_actions(db, row["id"]):
        device = store.find_device(db, info["houseId"], action["deviceId"])
        settings = json.loads(action["data"])
        if not target_visible(db, info, device, settings):
            restricted = True
            continue
        status = action["status"]
        default_reason = {"failed": "设备拒绝命令", "denied": "未下发或当前权限已失效",
                          "timeout": "已下发，未在时限内收到回执"}.get(status)
        entry = {key: action[key] for key in ("id", "deviceId", "status", "timeoutAt", "commandId")
                 if action[key] is not None}
        if status == "waiting":
            entry["due"] = action["due"]
        entry["name"] = names.get(action["deviceId"], device["name"] if device else action["deviceId"])
        entry["values"] = settings.get("values") if "climate" in settings else settings
        if action["confirmedAt"] is not None and action["confirmedValues"]:
            confirmed = json.loads(action["confirmedValues"])
            entry["confirmedAt"] = action["confirmedAt"]
            entry["confirmedValues"] = {key: confirmed[key] for key in (entry["values"] or {}) if key in confirmed}
        reason = action["failure"] or default_reason or action["reason"]
        if reason:
            entry["reason"] = reason
        actions.append(entry)
    if definition and not admin:
        permitted = [
            action for action in definition["actions"]
            if target_visible(db, info, store.find_device(db, info["houseId"], action["deviceId"]),
                              action["values"] if "values" in action else {"climate": action.get("climate")})
        ]
        restricted |= len(permitted) != len(definition["actions"])
        permitted_ids = {action["deviceId"] for action in permitted}
        definition = dict(definition, actions=permitted,
                          deviceNames={key: name for key, name in names.items() if key in permitted_ids})
        if definition["trigger"]:
            source = store.find_device(db, info["houseId"], definition["trigger"].get("deviceId"))
            if not source or not allowed(db, source, info["username"]):
                definition["trigger"] = None
                if rejection and rejection["field"] == "trigger":
                    rejection = {"field": "trigger", "code": rejection["code"], "message": "场景条件未通过"}
    if rejection:
        status = "rejected"
    elif restricted:
        status = "restricted"
    elif any(action["status"] in ("waiting", "pending", "sent") for action in actions):
        status = "running"
    else:
        confirmed = sum(action["status"] == "ok" for action in actions)
        status = "success" if confirmed and confirmed == len(actions) else "partial" if confirmed else "incomplete"
    return {
        "id": row["id"], "sceneId": row["sceneId"], "username": row["username"],
        "created": row["created"], "source": row["source"], "definition": definition,
        "status": status, "rejection": rejection,
        "firstStatus": None if restricted else row["firstStatus"],
        "firstFinishedAt": None if restricted else row["firstFinishedAt"],
        "actions": actions,
    }


def target_visible(db, info, device, settings):
    if info["role"] == "admin":
        return True
    if not device:
        return False
    try:
        check_settings(allowed(db, device, info["username"]), settings)
    except Problem:
        return False
    return True


@router.post("/api/gateway/{gid}/sample")
def sample(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        return strategy.handle_sample(db, gid, payload)


@router.post("/api/house/backups")
def backup(request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        key = new_id("backup")
        data = {
            "layout": read_layout(db, house),
            "ledger": export_file(db, house),
            "types": list(types_by_id(db, house)),
            "triggers": [
                dict(r)
                for r in db.execute(
                    "SELECT t.* FROM triggers t JOIN scenes s ON s.id=t.sceneId WHERE s.houseId=?",
                    (house,),
                )
            ],
            "scenes": [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM scenes WHERE houseId=? AND id NOT IN (SELECT id FROM retired_scenes)",
                    (house,),
                )
            ],
            "timers": [dict(r) for r in db.execute(
                "SELECT t.* FROM scene_timers t JOIN scenes s ON s.id=t.sceneId WHERE s.houseId=?",
                (house,),
            )],
            "plans": [dict(r) for r in db.execute(
                "SELECT * FROM household_plans WHERE houseId=? AND kind='scene' AND due IS NOT NULL", (house,)
            )],
            "roomRules": [dict(r) for r in db.execute("SELECT * FROM room_rules WHERE houseId=?", (house,))],
        }
        db.execute("INSERT INTO backups VALUES (?,?,?)", (key, house, json.dumps(data)))
        return {"id": key}


@router.get("/api/house/backups")
def backups(request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        return [
            r[0]
            for r in db.execute(
                "SELECT id FROM backups WHERE houseId=? ORDER BY rowid DESC", (house,)
            )
        ]


@router.post("/api/house/backups/{key}/restore")
def restore(key: str, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        saved = db.execute(
            "SELECT data FROM backups WHERE id=? AND houseId=?", (key, house)
        ).fetchone()
        check(saved, "backup", "找不到本屋备份", 404)
        data = json.loads(saved[0])
        # Permission and routing tables stay outside the business snapshot.
        for room in data["layout"]["rooms"]:
            db.execute(
                "INSERT INTO rooms VALUES (?,?,?) ON CONFLICT(houseId,roomId) DO UPDATE SET name=excluded.name",
                (house, room["roomId"], room["name"]),
            )
        db.execute("DELETE FROM room_rules WHERE houseId=?", (house,))
        for rule in data.get("roomRules", []):
            if role(db, house, rule["username"]) == "admin":
                db.execute("INSERT INTO room_rules VALUES (?,?,?,?)",
                           (house, rule["roomId"], rule["username"], rule["data"]))
        saved_items = {row["itemId"]: row for row in data["ledger"]["items"]}
        scales = {row["itemId"]: row.get("iconScale", 100) for row in data["layout"]["placements"]}
        live = set()
        for current in db.execute(
            "SELECT itemId,removedAt FROM furniture WHERE houseId=?", (house,)
        ).fetchall():
            item = current["itemId"]
            row = saved_items.get(item)
            if row is None:
                db.execute(
                    "UPDATE furniture SET roomId=NULL,removedAt=COALESCE(removedAt,CURRENT_TIMESTAMP) WHERE houseId=? AND itemId=?",
                    (house, item),
                )
                continue
            tombstone = db.execute(
                "SELECT 1 FROM access_changes WHERE houseId=? AND kind='removed-device' AND target=?",
                (house, item),
            ).fetchone()
            if tombstone:
                continue
            db.execute(
                "UPDATE furniture SET removedAt=NULL,iconScale=? WHERE houseId=? AND itemId=?",
                (scales.get(item, 100), house, item),
            )
            update_item(db, house, item, {"note": "", **row})
            live.add(item)
        room_ids = {r["roomId"] for r in data["layout"]["rooms"]}
        for r in db.execute(
            "SELECT roomId FROM rooms WHERE houseId=?", (house,)
        ).fetchall():
            if r[0] not in room_ids:
                db.execute(
                    "UPDATE furniture SET roomId=NULL WHERE houseId=? AND roomId=?",
                    (house, r[0]),
                )
                db.execute(
                    "DELETE FROM rooms WHERE houseId=? AND roomId=?", (house, r[0])
                )
        saved_scenes = {s["id"] for s in data["scenes"]}
        for r in db.execute("SELECT id FROM scenes WHERE houseId=?", (house,)):
            db.execute("DELETE FROM triggers WHERE sceneId=?", (r[0],))
            db.execute("DELETE FROM scene_timers WHERE sceneId=?", (r[0],))
            if r[0] not in saved_scenes:
                db.execute("INSERT OR IGNORE INTO retired_scenes VALUES (?)", (r[0],))
        for trigger in data.get("triggers", []):
            if trigger["sceneId"] in saved_scenes:
                db.execute(
                    "INSERT INTO triggers(sceneId,username,deviceId,metric,threshold,direction,roomId) VALUES (?,?,?,?,?,?,?)",
                    tuple(
                        trigger[k]
                        for k in (
                            "sceneId",
                            "username",
                            "deviceId",
                            "metric",
                            "threshold",
                        )
                    ) + (trigger.get("direction", "above"), trigger.get("roomId")),
                )
        for timer in data.get("timers", []):
            if timer["sceneId"] in saved_scenes:
                store.set_scene_timer(db, timer["sceneId"], timer["username"], timer["scheduledAt"])
        if "types" in data:
            for t in db.execute(
                "SELECT typeId FROM furniture_types WHERE houseId=?", (house,)
            ).fetchall():
                key = t[0]
                if key in data["types"]:
                    db.execute(
                        "DELETE FROM retired_types WHERE houseId=? AND typeId=?",
                        (house, key),
                    )
                else:
                    db.execute(
                        "INSERT OR IGNORE INTO retired_types VALUES (?,?)", (house, key)
                    )
        layout = data["layout"]
        layout.pop("rooms")
        layout["placements"] = [p for p in layout["placements"] if p["itemId"] in live]
        for o in layout["openings"]:
            if o.get("lockItemId") not in live:
                o.pop("lockItemId", None)
        db.execute(
            "INSERT OR REPLACE INTO layouts VALUES (?,?)", (house, json.dumps(layout))
        )
        db.execute(
            "UPDATE scene_actions SET status='denied',resultAt=? WHERE status='waiting' AND runId IN (SELECT id FROM scene_runs WHERE houseId=?)",
            (time.time(), house),
        )
        db.execute(
            "UPDATE commands SET status='denied' WHERE houseId=? AND status='pending'",
            (house,),
        )
        db.execute(
            """UPDATE gateways SET seen=0,connection=?,codeHash=NULL,inventory=NULL WHERE id IN
            (SELECT gatewayId FROM bindings WHERE houseId=? AND active=1)""",
            (new_id("restore"), house),
        )
        for scene in data["scenes"]:
            db.execute("DELETE FROM retired_scenes WHERE id=?", (scene["id"],))
            db.execute(
                "UPDATE scenes SET name=?,actions=?,version=version+1 WHERE id=? AND houseId=?",
                (scene["name"], scene["actions"], scene["id"], house),
            )
        planning.restore_schedules(db, house, data)
        journal.record(db, house, session(db, request)['username'], 'management', '恢复同屋备份')
        return {"restored": True}


@router.websocket("/ws/state")
async def stream(socket: WebSocket):
    previous = None
    await socket.accept()
    try:
        while True:
            with transaction() as db:
                info = session(db, socket)
                check(
                    socket.query_params.get("house") == info["houseId"],
                    "house",
                    "房屋已切换",
                    403,
                )
                current = view(db, info["houseId"], info["username"])
            if current != previous:
                await socket.send_json(current)
                previous = current
            try:
                message = await asyncio.wait_for(socket.receive(), timeout=0.45)
                if message["type"] == "websocket.disconnect":
                    return
            except asyncio.TimeoutError:
                pass
    except Problem:
        await socket.close(code=1008)
    except (WebSocketDisconnect, RuntimeError):
        pass
