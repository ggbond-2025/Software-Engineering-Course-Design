import asyncio
import json

from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect

from backend.models import control_store as store
from backend.services import strategy
from backend.api.auth import session
from backend.services.control import allowed, can_run, device_row, room_readings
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
        )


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
        key = new_id("grant")
        db.execute(
            "INSERT INTO grants VALUES (?,?,?,?,?)", (key, house, user, kind, target)
        )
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
        audit(db, house, "grant", key, None)
    return Response(status_code=204)


@router.post("/api/scenes")
def create_scene(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return strategy.save_scene(db, info["houseId"], info["username"], payload)


@router.get("/api/scenes/{sceneId}")
def scene_definition(sceneId: str, request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        scene = store.active_scene(db, house, sceneId)
        check(scene, "scene", "找不到场景", 404)
        return {
            "id": scene["id"],
            "name": scene["name"],
            "actions": json.loads(scene["actions"]),
            "trigger": store.scene_trigger(db, sceneId),
        }


@router.put("/api/scenes/{sceneId}")
def update_scene(sceneId: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return strategy.save_scene(db, info["houseId"], info["username"], payload, sceneId)


@router.post("/api/scenes/{sceneId}/runs")
def run_scene(sceneId: str, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        return strategy.run_scene(db, info["houseId"], info["username"], sceneId)


@router.get("/api/house/rooms/{room}/environment")
def environment(room: str, request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        check(
            db.execute("SELECT 1 FROM rooms WHERE houseId=? AND roomId=?", (house, room)).fetchone(),
            "roomId", "当前房屋没有此房间", 404,
        )
        triggers = db.execute(
            """SELECT s.id,s.name,t.deviceId,t.metric,t.threshold
            FROM triggers t JOIN scenes s ON s.id=t.sceneId
            JOIN devices d ON d.houseId=s.houseId AND d.deviceId=t.deviceId
            JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
            WHERE s.houseId=? AND f.roomId=? AND f.removedAt IS NULL
            AND s.id NOT IN (SELECT id FROM retired_scenes)
            ORDER BY s.rowid""",
            (house, room),
        )
        return {"readings": room_readings(db, house, room), "policies": [dict(row) for row in triggers]}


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
        return {
            "actions": [
                {k: r[k] for k in r.keys() if r[k] is not None}
                for r in store.run_actions(db, runId)
                if allowed(
                    db, device_row(db, info["houseId"], r["deviceId"]), info["username"]
                )
            ]
        }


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
            update_item(db, house, item, row)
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
            if r[0] not in saved_scenes:
                db.execute("INSERT OR IGNORE INTO retired_scenes VALUES (?)", (r[0],))
        for trigger in data.get("triggers", []):
            if trigger["sceneId"] in saved_scenes:
                db.execute(
                    "INSERT INTO triggers VALUES (?,?,?,?,?)",
                    tuple(
                        trigger[k]
                        for k in (
                            "sceneId",
                            "username",
                            "deviceId",
                            "metric",
                            "threshold",
                        )
                    ),
                )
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
            "UPDATE scene_actions SET status='denied' WHERE status='waiting' AND runId IN (SELECT id FROM scene_runs WHERE houseId=?)",
            (house,),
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
                "UPDATE scenes SET name=?,actions=? WHERE id=? AND houseId=?",
                (scene["name"], scene["actions"], scene["id"], house),
            )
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
