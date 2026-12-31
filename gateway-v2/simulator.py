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
import json
from datetime import datetime
from catalog import TYPES, CAPS, check, describe, save_state
from environment import setup, advance, zone
from station import make_gateway, make_light, linked, reason, log, expire, PENDING


def apply(db,hid,values,physical=False):
    row=db.one("SELECT kind,state FROM hardware WHERE id=?",hid)
    require(row,"设备不存在")
    state=json.loads(row["state"])
    values=check(row["kind"],values,physical)
    for k,v in values.items():
        if k=="feed":
            state["feeds"]+=1
        elif k=="pause":
            state.pop("curtainGoal",None)
            state.pop("sheerGoal",None)
        elif k in ("curtain","sheer"):
            state[k+"Goal"]=v
        else:
            state[k]=v
    if row["kind"]=="riceCooker":
        state["stage"]="工作" if state["riceMode"]=="煮饭" else state["riceMode"]
    if row["kind"]=="fridge":
        state.update(cold=state["chill"],frozen=state["freezer"])
    if row["kind"]=="curtain":
        # A replacement command supersedes the previous travel receipt.
        db.execute("""UPDATE events SET result=? WHERE result='移动中'
                     AND device IN (SELECT id FROM devices WHERE hardware=?)""",
                   ("已暂停" if values.get("pause") else "已被新操作取代",hid))
        for k in ("curtain","sheer"):
            if state.get(k+"Goal")==state[k]:
                state.pop(k+"Goal")
    save_state(db,hid,state)
    return "移动中" if "curtainGoal" in state or "sheerGoal" in state else "成功"


def tick():
    with transaction() as db:
        db.execute("INSERT OR REPLACE INTO heartbeat VALUES(1,?)", (time(),))
        expire(db)
        advance(db)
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
                    result = apply(db, device["hardware"], json.loads(event["payload"]))
            db.execute("UPDATE events SET result=? WHERE id=?", (result, event["id"]))


async def worker():
    while True:
        await asyncio.sleep(.2)
        await asyncio.to_thread(tick)


@asynccontextmanager
async def lifespan(app):
    migrate()
    await asyncio.to_thread(tick)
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
        homes=db.rows("""SELECT s.*,h.name,h.zone,u.username AS owner
                         FROM simulation s JOIN homes h ON s.home=h.id
                         JOIN users u ON u.id=h.owner ORDER BY h.name,u.username,h.created""")
        for h in homes:
            h["local"]=datetime.fromtimestamp(h["stamp"],zone(h["zone"])).isoformat(timespec="minutes")[:16]
            h["rooms"]=db.rows("SELECT c.*,r.name FROM climate c JOIN rooms r ON r.id=c.room WHERE r.home=?",h["home"])
        return dict(homes=homes,caps=CAPS,catalog=TYPES,gates=db.rows("""SELECT g.*,h.name FROM gateways g LEFT JOIN homes h ON g.home=h.id
                                     ORDER BY g.rowid"""),
                    lights=db.rows("""SELECT l.*,d.name alias,d.room FROM hardware l
                                      LEFT JOIN devices d ON d.hardware=l.id AND d.removed=0 ORDER BY l.rowid"""))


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
        if not data.online:
            db.execute("""UPDATE samples SET wall=0 WHERE id IN (
                SELECT max(s.id) FROM samples s JOIN devices d ON s.device=d.id
                JOIN hardware h ON h.id=d.hardware WHERE h.gateway=? GROUP BY s.device)""", (gid,))
    return {"ok": True}


class LightName(Input):
    kind: str="lamp"
    name: str = Field(min_length=1, max_length=48)


@app.post("/gateways/{gid}/lights")
def create(gid: str, data: LightName):
    with transaction() as db:
        return {"id": make_light(db, gid, data.name,data.kind)}


class Fault(Input):
    fault: Literal["正常", "离线", "拒绝", "无响应"]


@app.post("/lights/{hid}/fault")
def fault(hid: str, data: Fault):
    with transaction() as db:
        require(db.execute("UPDATE hardware SET fault=? WHERE id=?", (data.fault, hid)).rowcount, "设备不存在")
        if data.fault != "正常":
            db.execute("""UPDATE samples SET wall=0 WHERE id=(
                SELECT max(s.id) FROM samples s JOIN devices d ON s.device=d.id WHERE d.hardware=?)""", (hid,))
    return {"ok": True}


@app.post("/lights/{hid}")
def manual(hid: str, data: dict):
    with transaction() as db:
        require(db.one("SELECT id FROM hardware WHERE id=?", hid), "设备不存在")
        device = db.one("SELECT * FROM devices WHERE hardware=?", hid)
        if device:
            db.execute("UPDATE events SET result='已被现场操作取代' WHERE device=? AND result=?",
                       (device["id"], PENDING))
        result=apply(db, hid, data,True)
        if device:
            log(db, device, "墙壁开关", describe(check(device["kind"],data,True)), result)
    return {"ok": True}


@app.post("/lights/{hid}/remove")
def remove(hid: str):
    with transaction() as db:
        db.execute("""UPDATE events SET result='设备已断开' WHERE result='移动中'
                       AND device IN (SELECT id FROM devices WHERE hardware=?)""",(hid,))
        db.execute("DELETE FROM hardware WHERE id=?", (hid,))
    return {"ok": True}


class Setting(Input):
    speed: Literal[0,1,10,60,360] | None=None
    local: str | None=None
    weather: Literal["晴","多云","阴","雨","雪"] | None=None
    outdoor: float | None=Field(None,ge=-60,le=60)
    humidity: float | None=Field(None,ge=0,le=100)
    people: int | None=Field(None,ge=0,le=100)


@app.post("/environment/{home}")
def simulation(home:str,data:Setting):
    with transaction() as db:
        setup(db)
        h=db.one("SELECT * FROM homes WHERE id=?",home)
        require(h,"家庭不存在")
        for k,v in data.model_dump(exclude_none=True).items():
            if k=="local":
                try:
                    wall=time()
                    instant=datetime.fromtimestamp(wall,zone(h["zone"])) if v=="now" else datetime.fromisoformat(v).replace(tzinfo=zone(h["zone"]))
                    require(1970<=instant.year<=2100,"请选择 1970 至 2100 年")
                except ValueError:
                    require(False,"日期格式不正确")
                stamp=wall if v=="now" else instant.timestamp()
                db.execute("UPDATE simulation SET stamp=?,wall=?,generation=generation+1 WHERE home=?",
                           (stamp,wall,home))
                db.execute("DELETE FROM samples WHERE home=? AND stamp>?",(home,stamp))
            else:
                db.execute(f"UPDATE simulation SET {k}=? WHERE home=?",(v,home))
    return {"ok":True}


class RoomValues(Input):
    air: float | None=Field(None,ge=-40,le=60)
    humidity: float | None=Field(None,ge=0,le=100)


@app.post("/climate/{room}")
def climate(room:str,data:RoomValues):
    with transaction() as db:
        setup(db)
        require(db.execute("UPDATE climate SET air=coalesce(?,air),humidity=coalesce(?,humidity) WHERE room=?",
                           (data.air,data.humidity,room)).rowcount,"房间不存在")
    return {"ok":True}
