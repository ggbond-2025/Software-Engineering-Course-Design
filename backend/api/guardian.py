from fastapi import APIRouter, Request

from backend.api.auth import session
from backend.core.database import transaction
from backend.services import guardian, scene_advice

router = APIRouter(prefix="/api/guard")


@router.get("")
def dashboard(request: Request):
    with transaction() as db:
        info = session(db, request)
        return guardian.dashboard(db, info["houseId"], info["username"], info["role"] == "admin")


@router.put("/config")
def configure(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return guardian.configure(db, info["houseId"], info["username"], payload)


@router.post("/presence")
def presence(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        guardian.mark(db, info["houseId"], info["username"], payload.get("status"))
    return {"updated": True}


@router.post("/confirmation")
def confirm(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        return guardian.confirm(db, info["houseId"], info["username"], payload.get("token"), payload.get("approved"),
                                payload.get('expected'), payload.get('scenes'))


@router.post("/events/{key}/handle")
def handle(key: str, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        return guardian.handle(db, info["houseId"], info["username"], key)


@router.post("/reminders")
def reminder(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        guardian.remind(db, info["houseId"], info["username"], payload)
    return {"updated": True}


@router.get("/scene-advice")
def suggestions(request: Request):
    with transaction() as db:
        info = session(db, request, True)
        return scene_advice.suggestions(db, info["houseId"])


@router.post("/scene-advice/{key}")
def review(key: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        return scene_advice.review(db, info["houseId"], info["username"], key, payload)


@router.post('/choices')
def choice(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        return guardian.choose(db, info['houseId'], info['username'], payload.get('token'), payload.get('kind'),
                               payload.get('target'), payload.get('keep'))
