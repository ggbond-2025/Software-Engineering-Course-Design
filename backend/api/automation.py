import asyncio

from fastapi import APIRouter, Body, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from backend.api.auth import session
from backend.api.devices import view
from backend.api.gateways import connected
from backend.api.houses import read_layout, stored_layout
from backend.core.database import transaction
from backend.models import access_store, backup_store
from backend.models.validation import Problem, check, string
from backend.services import access, automation, strategy, journal, scene_examples
from backend.services import assistant as personal
from backend.services import assistant_chat
from backend.services import backups as snapshots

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


@router.post("/api/assistant/ask")
def assistant_ask(payload: dict, request: Request):
    with transaction() as db:
        info = session(db, request)
        return assistant_chat.submit(db, info, payload.get("question"))


@router.get("/api/assistant/ask/{job_id}")
def assistant_answer(job_id: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        return assistant_chat.status(info, job_id)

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
            grants=access_store.grants(db, info["houseId"], info["username"]),
            devices={
                r["deviceId"]: list(r["capabilities"])
                for r in view(db, info["houseId"], info["username"])
            },
        )


@router.get("/api/house/grants")
def house_grants(request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        return access_store.grants(db, house)


@router.get("/api/house/grant-history")
def grant_history(request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        return access.grant_history(db, house)


@router.post("/api/grants")
def grant(request: Request, payload: object = Body(None)):
    with transaction(True) as db:
        outcome = access.change_grant(db, session(db, request), payload=payload)
    if isinstance(outcome, Problem):
        raise outcome
    return outcome


@router.delete("/api/grants/{key}")
def revoke_grant(key: str, request: Request):
    with transaction(True) as db:
        outcome = access.change_grant(db, session(db, request), key=key)
    if isinstance(outcome, Problem):
        raise outcome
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
        return automation.scene_targets(db, info, sceneId)


@router.get("/api/scenes/{sceneId}")
def scene_definition(sceneId: str, request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        return automation.scene_definition(db, house, sceneId)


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
        return automation.environment_map(db, house)


@router.get("/api/house/rooms/{room}/environment")
def environment(room: str, request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        return automation.environment(db, house, room)


@router.put("/api/house/rooms/{room}/environment")
def save_environment(room: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return automation.save_environment(db, info, room, payload)


@router.delete("/api/scenes/{sceneId}/trigger", status_code=204)
def stop_trigger(sceneId: str, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        automation.stop_trigger(db, house, sceneId)
    return Response(status_code=204)


@router.get("/api/scenes")
def scenes(request: Request):
    with transaction() as db:
        info = session(db, request)
        return automation.scenes(db, info)


@router.post("/api/house/scene-examples")
def add_scene_examples(request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        house = info["houseId"]
        slots = stored_layout(db, house).get("referenceSlots")
        return scene_examples.add_examples(db, house, info["username"], slots)


@router.get("/api/scene-runs/{runId}")
def result(runId: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        return automation.result(db, info, runId)


@router.get("/api/scenes/{sceneId}/runs")
def history(sceneId: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        return automation.history(db, info, sceneId)


@router.post("/api/gateway/{gid}/sample")
def sample(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        return strategy.handle_sample(db, gid, payload)


@router.post("/api/house/backups")
def backup(request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        return snapshots.create(db, house, read_layout(db, house))


@router.get("/api/house/backups")
def backups(request: Request):
    with transaction() as db:
        house = session(db, request, True)["houseId"]
        return backup_store.backup_ids(db, house)


@router.post("/api/house/backups/{key}/restore")
def restore(key: str, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        result = snapshots.restore(db, house, key)
        journal.record(db, house, session(db, request)['username'], 'management', '恢复同屋备份')
        return result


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
