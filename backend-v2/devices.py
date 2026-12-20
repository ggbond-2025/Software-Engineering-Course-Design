import json
from typing import Annotated
from fastapi import APIRouter, Request
from pydantic import Field
from accounts import access
from base import Input, require
from db import transaction, ident
from lamp import Lamp, LAMP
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


class Add(Device):
    hardware: str = ""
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
                    data.hardware, gate["id"], data.hardware), "该灯已绑定或不可用", 409)
            hid = data.hardware
        else:
            gid = gate["id"] if gate else make_gateway(db, home)
            hid = make_light(db, gid, data.name)
        did = ident()
        db.execute("INSERT INTO devices(id,home,hardware,name,room,source,creation) VALUES(?,?,?,?,?,?,?)",
                   (did, home, hid, data.name, data.room, "发现" if data.hardware else "直接创建", data.requestId))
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
        db.execute("UPDATE devices SET name=?,room=? WHERE id=?", (data.name, data.room, did))
        log(db, dev, user["username"], "修改设备资料")
    return {"ok": True}


@router.post("/devices/{did}/remove")
def remove(request: Request, home: str, did: str):
    with transaction() as db:
        user = access(db, request, home, True)
        dev = get_device(db, home, did)
        db.execute("UPDATE devices SET removed=1,hardware=NULL WHERE id=?", (did,))
        db.execute("UPDATE events SET result='已取消' WHERE device=? AND result=?", (did, PENDING))
        log(db, dev, user["username"], "移出家庭")
    return {"ok": True}


def levels(db, home, uid):
    return {row["device"]:row["level"] for row in db.rows(
        "SELECT device,level FROM grants WHERE home=? AND uid=?", home, uid)}


class Control(Input):
    requestId: RequestId
    values: Lamp


@router.post("/devices/{did}/control")
def control(request: Request, home: str, did: str, data: Control):
    with transaction() as db:
        user = access(db, request, home)
        require(user["role"] != "member" or levels(db, home, user["uid"]).get(did, 2) == 2,
                "没有控制权限", 403)
        dev = get_device(db, home, did)
        payload = json.dumps(data.values.changes(), sort_keys=True)
        old = db.one("SELECT * FROM events WHERE home=? AND request=?", home, data.requestId)
        if old:
            require(old["device"] == did and old["payload"] == payload and old["actor"] == user["username"],
                    "请求编号冲突", 409)
            return {"id": old["id"], "result": old["result"]}
        result = reason(dev, alive(db)) or PENDING
        eid = log(db, dev, user["username"], data.values.describe(), result, data.requestId, payload)
        return {"id": eid, "result": result}


def populate(db, view):
    home = view["houseId"]
    live = alive(db)
    manage = view["role"] != "member"
    grants = {} if manage else levels(db, home, view["uid"])
    gate = db.one("SELECT id,online FROM gateways WHERE home=?", home)
    if gate:
        gate["online"] = bool(gate["online"] and live)
    view.update(gateway=gate, available=[], devices=[], definition=LAMP)
    if gate and manage and gate["online"]:
        view["available"] = db.rows("""SELECT id,name FROM hardware WHERE gateway=?
            AND NOT EXISTS(SELECT 1 FROM devices d WHERE d.hardware=hardware.id)""", gate["id"])
    for row in db.rows("SELECT id FROM devices WHERE home=? AND removed=0 ORDER BY rowid", home):
        did = row["id"]
        level = grants.get(did, 2)
        if level:
            dev = linked(db, did)
            event = db.one("SELECT id,result FROM events WHERE device=? AND action NOT LIKE '授权 · %' ORDER BY id DESC LIMIT 1", did)
            view["devices"].append(dict(id=did, name=dev["name"], room=dev["room"], source=dev["source"],
                power=bool(dev["power"]), brightness=dev["brightness"], temperature=dev["temperature"],
                level=level, issue=reason(dev, live), last=event))
