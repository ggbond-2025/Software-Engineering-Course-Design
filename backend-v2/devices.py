import floors
from rules import require_unused
import json
from typing import Annotated
from fastapi import APIRouter, Request
from pydantic import Field
from accounts import access
from base import Input, require
from db import transaction, ident
from time import time
from fastapi.responses import FileResponse
from catalog import CAPS, TYPES, IMAGES, images, check, describe
from environment import clock, summarize
from station import alive, linked, reason, make_gateway, make_light, log, PENDING

router = APIRouter(prefix="/api/homes/{home}")
RequestId = Annotated[str, Field(min_length=1, max_length=64)]


class Pair(Input):
    code: str


@router.post("/pair")
def pair(request: Request, home: str, data: Pair):
    with transaction() as db:
        access(db, request, home, True)
        require(not db.one("SELECT id FROM gateways WHERE home=?", home), "已有网关")
        require(db.execute("UPDATE gateways SET home=?,code=NULL WHERE code=? AND home IS NULL",
                           (home, data.code.upper())).rowcount, "配对码无效")
    return {"ok": True}


class Device(Input):
    name: str = Field(min_length=1, max_length=48)
    room: str
    image: str = ""


class Add(Device):
    hardware: str = ""
    kind: str = "lamp"
    requestId: RequestId


def check_room(db, home, room):
    require(room in ("whole", "unassigned") or db.one(
        "SELECT id FROM rooms WHERE id=? AND home=?", room, home), "房间已不存在")


@router.post("/devices")
def add(request: Request, home: str, data: Add):
    with transaction() as db:
        user = access(db, request, home, True)
        previous = db.one("SELECT id FROM devices WHERE home=? AND creation=?", home, data.requestId)
        if previous:
            return previous
        check_room(db, home, data.room)
        gate = db.one("SELECT * FROM gateways WHERE home=?", home)
        require(alive(db) and (not gate or gate["online"]), "网关离线，请恢复连接")
        if data.hardware:
            require(gate and db.one("""SELECT id FROM hardware WHERE id=? AND gateway=? AND
                    NOT EXISTS(SELECT 1 FROM devices WHERE hardware=?)""",
                    data.hardware, gate["id"], data.hardware), "设备已绑定或不可用", 409)
            hid = data.hardware
            kind=db.one("SELECT kind FROM hardware WHERE id=?",hid)["kind"]
        else:
            gid = gate["id"] if gate else make_gateway(db, home)
            kind=data.kind
            hid = make_light(db, gid, data.name,kind)
        if kind=="people":
            require(data.room=="whole" and not db.one("SELECT 1 FROM devices WHERE home=? AND kind='people' AND removed=0",home),"每家限一个全屋人数探测器")
        require(not data.image or (kind=="camera" and data.image in images()),"图片不可用")
        did = ident()
        db.execute("INSERT INTO devices(id,home,hardware,name,room,source,creation,kind,image) VALUES(?,?,?,?,?,?,?,?,?)",
                   (did, home, hid, data.name, data.room, "发现" if data.hardware else "直接创建", data.requestId,kind,data.image))
        log(db, linked(db, did), user["username"], "接入设备")
        return {"id": did}


def get_device(db, home, did):
    device = linked(db, did)
    require(device and device["home"] == home, "找不到该设备", 404)
    return device


@router.post("/devices/{did}")
def edit(request: Request, home: str, did: str, data: Device):
    with transaction() as db:
        user = access(db, request, home, True)
        dev = get_device(db, home, did)
        check_room(db, home, data.room)
        require(dev["kind"]!="people" or data.room=="whole","人数探测器只能归属全屋")
        require(not data.image or (dev["kind"]=="camera" and data.image in images()),"图片不可用")
        image=data.image if "image" in data.model_fields_set else dev["image"]
        db.execute("UPDATE devices SET name=?,room=?,image=? WHERE id=?", (data.name,data.room,image,did))
        if dev["room"]!=data.room:
            db.execute("DELETE FROM samples WHERE device=?",(did,))
        log(db, dev, user["username"], "修改设备资料")
    return {"ok": True}


@router.post("/devices/{did}/remove")
def remove(request: Request, home: str, did: str):
    with transaction() as db:
        user = access(db, request, home, True)
        dev = get_device(db, home, did)
        require_unused(db,home,did)
        db.execute("UPDATE devices SET removed=1,hardware=NULL WHERE id=?", (did,))
        db.execute("UPDATE events SET result='已取消' WHERE device=? AND result IN ('处理中','等待延时','移动中')", (did,))
        floors.prune(db,home,did)
        log(db, dev, user["username"], "移出家庭")
    return {"ok": True}


def levels(db, home, uid):
    return {row["id"]:row["level"] if row["level"] is not None else TYPES[row["kind"]]["level"]
            for row in db.rows("""SELECT d.id,d.kind,g.level FROM devices d LEFT JOIN grants g
                           ON d.id=g.device AND g.uid=? WHERE d.home=?""", uid,home)}


class Control(Input):
    requestId: RequestId
    values: dict


@router.post("/devices/{did}/control")
def control(request: Request, home: str, did: str, data: Control):
    with transaction() as db:
        user = access(db, request, home)
        return submit(db, user, home, did, data)


def submit(db, user, home, did, data):
    require(user["role"] != "member" or levels(db, home, user["uid"]).get(did, 2) == 2,
            "没有控制权限", 403)
    dev = get_device(db, home, did)
    values=check(dev["kind"],data.values)
    payload = json.dumps(values, sort_keys=True)
    old = db.one("SELECT * FROM events WHERE home=? AND request=?", home, data.requestId)
    if old:
        require(old["device"] == did and old["payload"] == payload and old["actor"] == user["username"],
                "请求编号冲突", 409)
        return {"id": old["id"], "result": old["result"]}
    result = reason(dev, alive(db)) or PENDING
    eid = log(db, dev, user["username"], describe(values), result, data.requestId, payload)
    return {"id": eid, "result": result}


def latest_sample(db, dev, issue):
    readings=db.one("SELECT * FROM samples WHERE device=? AND room=? ORDER BY id DESC LIMIT 1",dev["id"],dev["room"])
    fresh=readings and not issue and time()-readings["wall"]<6 and dev["fault"]=="正常"
    return (readings and readings["stamp"]), json.loads(readings["readings"]) if fresh else {}


def populate(db, view):
    home = view["houseId"]
    live = alive(db)
    manage = view["role"] != "member"
    grants = {} if manage else levels(db, home, view["uid"])
    gate = db.one("SELECT id,online FROM gateways WHERE home=?", home)
    if gate:
        gate["online"] = bool(gate["online"] and live)
    view.update(gateway=gate, available=[], devices=[], catalog=TYPES,caps=CAPS,images=images() if manage else [])
    if gate and manage and gate["online"]:
        view["available"] = db.rows("""SELECT id,name,kind FROM hardware WHERE gateway=?
            AND NOT EXISTS(SELECT 1 FROM devices d WHERE d.hardware=hardware.id)""", gate["id"])
    for row in db.rows("SELECT id FROM devices WHERE home=? AND removed=0 ORDER BY rowid", home):
        did = row["id"]
        level = grants.get(did, 2)
        if level:
            dev = linked(db, did)
            event = db.one("SELECT id,result FROM events WHERE device=? AND action NOT LIKE '授权 · %' ORDER BY id DESC LIMIT 1", did)
            state=json.loads(dev["state"] or "{}")
            keys=TYPES[dev["kind"]]["keys"]
            issue=reason(dev,live)
            sampled, measurements=latest_sample(db,dev,issue)
            values={k:state[k] for k in keys if k in state and CAPS[k]["mode"]!="measure"}
            # Writable attributes come from the current confirmed hardware state,
            # never from a previous trend sample.
            values.update({k:v for k,v in measurements.items() if CAPS[k]["mode"]=="measure"})
            moving={k:state[k+"Goal"] for k in ("curtain","sheer") if k+"Goal" in state}
            view["devices"].append(dict(id=did, name=dev["name"], room=dev["room"], source=dev["source"],
                power=bool(dev["power"]), brightness=dev["brightness"], temperature=dev["temperature"],
                kind=dev["kind"],keys=keys, values=values, sampled=sampled, moving=moving,
                image=dev["image"] if dev["image"] in images() and not issue else "",
                level=level, issue=issue, last=event))
    view["environment"]=summarize(view["devices"])
    c=clock(db,home)
    view["clock"]=dict(stamp=int(c["stamp"]),speed=c["speed"],weather=c["weather"],
                       outdoor=c["outdoor"],outdoorHumidity=c["humidity"])


@router.get("/devices/{did}/image")
def photo(request:Request,home:str,did:str):
    with transaction(False) as db:
        user=access(db,request,home)
        require(user["role"]!="member" or levels(db,home,user["uid"]).get(did), "无权查看",403)
        d=get_device(db,home,did)
        require(d["kind"]=="camera" and d["image"] in images() and not reason(d,alive(db)), "暂无画面",404)
        return FileResponse(IMAGES/d["image"])


@router.get("/devices/{did}/history")
def trend(request:Request,home:str,did:str):
    with transaction(False) as db:
        user=access(db,request,home)
        require(user["role"]!="member" or levels(db,home,user["uid"]).get(did), "无权查看",403)
        dev=get_device(db,home,did)
        return [dict(stamp=r["stamp"],**json.loads(r["readings"])) for r in db.rows(
            "SELECT stamp,readings FROM samples WHERE device=? AND room=? ORDER BY id DESC LIMIT 1440",
            did,dev["room"])][::-1]
