"""Local simulation only. Hardware state changes belong to this process."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from time import time
from typing import Literal
from fastapi.responses import FileResponse
from pydantic import Field
from base import service, Input, require
from db import migrate, transaction
from lamp import Lamp
from station import make_gateway, make_light, linked, reason, log, expire, PENDING


def apply(db, hid, update):
    for key, value in update.changes().items():
        # Keys come exclusively from the validated Lamp schema.
        db.execute(f"UPDATE hardware SET {key}=? WHERE id=?", (value, hid))


def tick():
    with transaction() as db:
        db.execute("INSERT OR REPLACE INTO heartbeat VALUES(1,?)", (time(),))
        expire(db)
        for event in db.rows("""SELECT * FROM events WHERE result=? AND created<?
                              ORDER BY id""", PENDING, time()-.22):
            device = linked(db, event["device"])
            result = reason(device, True)
            if not result:
                if device["fault"] == "无响应":
                    continue
                if device["fault"] == "拒绝":
                    result = "设备拒绝执行"
                else:
                    apply(db, device["hardware"], Lamp.model_validate_json(event["payload"]))
                    result = "成功"
            db.execute("UPDATE events SET result=? WHERE id=?", (result, event["id"]))


async def worker():
    while True:
        await asyncio.to_thread(tick)
        await asyncio.sleep(.2)


@asynccontextmanager
async def lifespan(app):
    migrate()
    task = asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        with transaction() as db:
            db.execute("DELETE FROM heartbeat")


app = service("模拟控制台", lifespan)


@app.get("/")
def index():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/world")
def world():
    with transaction(False) as db:
        return dict(gates=db.rows("""SELECT g.*,h.name FROM gateways g LEFT JOIN homes h ON g.home=h.id
                                     ORDER BY g.rowid"""),
                    lights=db.rows("""SELECT l.*,d.name alias FROM hardware l
                                      LEFT JOIN devices d ON d.hardware=l.id ORDER BY l.rowid"""))


@app.post("/gateways")
def gateway():
    with transaction() as db:
        return {"id": make_gateway(db)}


class Link(Input):
    online: bool


@app.post("/gateways/{gid}")
def connect(gid: str, data: Link):
    with transaction() as db:
        require(db.execute("UPDATE gateways SET online=? WHERE id=?", (data.online, gid)).rowcount, "找不到网关")
    return {"ok": True}


class LightName(Input):
    name: str = Field(min_length=1, max_length=48)


@app.post("/gateways/{gid}/lights")
def create(gid: str, data: LightName):
    with transaction() as db:
        return {"id": make_light(db, gid, data.name)}


class Fault(Input):
    fault: Literal["正常", "离线", "拒绝", "无响应"]


@app.post("/lights/{hid}/fault")
def fault(hid: str, data: Fault):
    with transaction() as db:
        require(db.execute("UPDATE hardware SET fault=? WHERE id=?", (data.fault, hid)).rowcount, "设备不存在")
    return {"ok": True}


@app.post("/lights/{hid}")
def manual(hid: str, data: Lamp):
    with transaction() as db:
        require(db.one("SELECT id FROM hardware WHERE id=?", hid), "设备不存在")
        device = db.one("SELECT * FROM devices WHERE hardware=?", hid)
        if device:
            db.execute("UPDATE events SET result='已被现场操作取代' WHERE device=? AND result=?",
                       (device["id"], PENDING))
            log(db, device, "墙壁开关", data.describe())
        apply(db, hid, data)
    return {"ok": True}


@app.post("/lights/{hid}/remove")
def remove(hid: str):
    with transaction() as db:
        db.execute("DELETE FROM hardware WHERE id=?", (hid,))
    return {"ok": True}
