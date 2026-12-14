import asyncio
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.api import automation, devices, gateways, guardian, houses, household
from backend.services import control, environment, guardian as guard, strategy, journal, planning
from backend.api.auth import router, session
from backend.core.database import ROOT, initialize, new_id, save_type, transaction, types_by_id
from backend.services.ledger import (
    export_file,
    import_file,
    insert_item,
    items,
    rooms_by_id,
    update_item,
)
from backend.models.validation import (
    CATALOG,
    EDITABLE,
    REGISTRY,
    Problem,
    check,
    fields,
    item_note,
    item_values,
    string,
    template,
)


@asynccontextmanager
async def lifespan(app):
    initialize()
    with transaction(True) as db:
        db.execute("UPDATE gateways SET seen=0,codeHash=NULL,inventory=NULL")

    async def schedule():
        previous = time.time()
        next_scan = previous
        while True:
            now = time.time()
            with transaction(True) as db:
                strategy.run_timers(db, previous, now)
                planning.advance(db, previous, now)
                control.advance(db)
                environment.advance(db, now)
                if now >= next_scan:
                    guard.advance(db, now)
                    next_scan = now + 1
            previous = now
            await asyncio.sleep(0.25)

    worker = asyncio.create_task(schedule())
    try:
        yield
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


app = FastAPI(title="栖居 · 家具库与台账", version="1.0-alpha.1", lifespan=lifespan)

app.include_router(router)
app.include_router(houses.router)
app.include_router(gateways.router)
app.include_router(devices.router)
app.include_router(automation.router)
app.include_router(guardian.router)
app.include_router(household.router)


@app.exception_handler(Problem)
async def field_error(request, error):
    return JSONResponse(error.detail, status_code=error.status)


@app.exception_handler(RequestValidationError)
async def body_error(request, error):
    first = error.errors()[0]
    if first["type"] == "json_invalid":
        return JSONResponse(
            {"field": "file", "message": "JSON 文件损坏，无法解析"}, status_code=400
        )
    return JSONResponse(
        {"field": str(first["loc"][-1]), "message": "请求格式错误，请检查输入"},
        status_code=422,
    )


@app.exception_handler(sqlite3.DatabaseError)
async def db_error(request, error):
    return JSONResponse(
        {"field": "database", "message": "数据库操作失败，请重新查询已保存记录"},
        status_code=503,
    )


@app.get("/api/catalog")
def catalog(request: Request):
    with transaction() as db:
        session(db, request)
        return {"capabilities": REGISTRY, "art": {t["id"]: t["name"] for t in CATALOG}}


@app.get("/api/furniture-types")
def list_types(request: Request, keyword: str = ""):
    with transaction() as db:
        house = session(db, request)["houseId"]
        return {
            "items": [
                dict(typeId=key, **spec)
                for key, spec in types_by_id(db, house).items()
                if keyword.casefold() in spec["name"].casefold()
            ]
        }


@app.post("/api/furniture-types", status_code=201)
def add_type(payload: dict, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        spec = template(payload)
        key = new_id("t")
        save_type(db, house, key, spec)
        return dict(typeId=key, **spec)


@app.get("/api/furniture")
def list_items(
    request: Request,
    roomId: str | None = None,
    category: str | None = None,
    keyword: str = "",
):
    with transaction() as db:
        house = session(db, request)["houseId"]
        return {"items": items(db, house, roomId, category, keyword)}


@app.post("/api/furniture", status_code=201)
def add_item(payload: dict, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        fields(payload, (*EDITABLE, "note", "typeId"), "item")
        key = string(payload.get("typeId"), "typeId")
        kind = db.execute(
            "SELECT kind FROM furniture_types WHERE houseId=? AND typeId=? AND typeId NOT IN (SELECT typeId FROM retired_types WHERE houseId=?)",
            (house, key, house),
        ).fetchone()
        check(kind is not None, "typeId", "当前房屋找不到该模板")
        values = item_values(payload, defaults=True)
        validate_room(db, house, values)
        item_id = new_id("i")
        device = new_id("d") if kind[0] == "device" else None
        insert_item(db, house, key, item_id, device, values)
        journal.record(db, house, session(db, request)['username'], 'management', '登记物品 · ' + values['name'], device=device)
        return items(db, house, item_id=item_id)[0]


def validate_room(db, house, values):
    room = values["roomId"]
    check(
        room is None or room in rooms_by_id(db, house), "roomId", "当前房屋找不到该房间"
    )


@app.put("/api/furniture/{item_id}")
def edit_item(item_id: str, payload: dict, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        check(items(db, house, item_id=item_id), "itemId", "当前房屋找不到该物品", 404)
        fields(payload, (*EDITABLE, "note"), "item")
        check(all(k in payload for k in EDITABLE), "item", "请提交完整的可编辑资料")
        values = item_values(payload)
        validate_room(db, house, values)
        update_item(db, house, item_id, values)
        journal.record(db, house, session(db, request)['username'], 'management', '修改物品 · ' + values['name'])
        return items(db, house, item_id=item_id)[0]


@app.patch("/api/furniture/{item_id}")
def rename_item(item_id: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        house = info['houseId']
        fields(payload, ('name', 'note', 'previous'), 'item')
        name = string(payload.get('name'), 'name')
        note = item_note(payload.get('note'))
        rows = items(db, house, item_id=item_id)
        check(rows, 'itemId', '当前房屋找不到该物品', 404)
        item = rows[0]
        previous = {'name': item['name'], 'note': item.get('note', '')}
        if previous != {'name': name, 'note': note}:
            check(previous == payload.get('previous'), 'name', '名称或备注已变更，请取消编辑后核对最新内容', 409)
            db.execute('UPDATE furniture SET name=?,note=? WHERE houseId=? AND itemId=?', (name, note, house, item_id))
            detail = '修改备注 · ' + name if name == item['name'] else '重命名 · ' + item['name'] + ' → ' + name
            journal.record(db, house, info['username'], 'management', detail, device=item['deviceId'])
        return items(db, house, item_id=item_id)[0]


@app.delete("/api/furniture/{item_id}", status_code=204)
def remove_item(item_id: str, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        devices.forget(db, house, item_id)
        result = db.execute(
            """UPDATE furniture SET removedAt=CURRENT_TIMESTAMP WHERE houseId=?
                               AND itemId=? AND removedAt IS NULL""",
            (house, item_id),
        )
        check(result.rowcount == 1, "itemId", "当前房屋找不到该物品", 404)
        journal.record(db, house, session(db, request)['username'], 'management', '删除物品 · ' + item_id)
        return Response(status_code=204)


@app.get("/api/furniture/export")
def download(request: Request):
    with transaction() as db:
        return export_file(db, session(db, request, True)["houseId"])


@app.post("/api/furniture/import")
def upload(payload: dict, request: Request):
    with transaction(True) as db:
        return import_file(db, session(db, request, True)["houseId"], payload)


dist = Path(os.environ.get("SMART_HOME_FRONTEND_DIST", ROOT / "frontend/dist"))
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
