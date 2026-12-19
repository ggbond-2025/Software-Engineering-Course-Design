"""Version 1 portable household snapshots. No local identities or secrets are trusted."""
import json
from typing import Literal, Annotated
from fastapi import APIRouter, Request
from pydantic import Field, StrictBool, StrictInt
from accounts import access, identity
from base import Input, require
from db import ROOT, ident, transaction
from devices import Device, levels
from homes import Home, create_home, choose
from members import list_members
from rooms import Room, validate_room
from station import make_gateway

router = APIRouter(prefix="/api")
Ref = Annotated[str, Field(min_length=1, max_length=64)]


class Location(Room):
    id: Ref


class Light(Input):
    id: Ref
    name: str = Field(min_length=1, max_length=48)
    power: StrictBool
    brightness: StrictInt = Field(ge=0, le=100)
    temperature: StrictInt = Field(ge=2700, le=6500)
    fault: Literal["正常", "离线", "无响应", "拒绝"]


class Station(Input):
    online: StrictBool
    lights: list[Light]


class Binding(Device):
    id: Ref
    hardware: Ref | None
    source: Literal["发现", "直接创建"]


class Member(Input):
    username: str = Field(min_length=1, max_length=40)
    role: Literal["owner", "admin", "member"]
    grants: dict[Ref, Annotated[StrictInt, Field(ge=0, le=2)]]


class Package(Input):
    version: Literal[1]
    home: Home
    rooms: list[Location]
    members: list[Member]
    gateway: Station | None
    devices: list[Binding]


def export(db, home):
    info = db.one("SELECT name,city,zone,cover,mode,layout FROM homes WHERE id=?", home)
    rooms = db.rows("SELECT id,name,kind FROM rooms WHERE home=?", home)
    devices = db.rows("SELECT id,name,hardware,source,room FROM devices WHERE home=? AND removed=0", home)
    ids = {d["id"] for d in devices}
    people = []
    for m in list_members(db, home):
        values = levels(db, home, m["uid"])
        people.append(Member(username=m["username"], role=m["role"],
                             grants={k:v for k,v in values.items() if k in ids}))
    for m in db.rows("SELECT * FROM pending_members WHERE home=?", home):
        people.append(Member(username=m["username"], role=m["role"],
                             grants={k:v for k,v in json.loads(m["grants"]).items() if k in ids}))
    gate = db.one("SELECT * FROM gateways WHERE home=?", home)
    if gate:
        lights = db.rows("SELECT id,name,power,brightness,temperature,fault FROM hardware WHERE gateway=?", gate["id"])
        for lamp in lights:
            lamp["power"] = bool(lamp["power"])
        gate = Station(online=bool(gate["online"]), lights=lights)
    return Package(version=1, home=info, rooms=rooms, members=people, devices=devices, gateway=gate)


def restore(db, user, data, replace=None, seed=False):
    known = {}
    if replace:
        known = {m["username"]:m for m in list_members(db, replace)}
        db.execute("DELETE FROM homes WHERE id=?", (replace,))
    home = create_home(db, user["uid"], data.home, True, replace)
    rooms = {"whole":"whole", "unassigned":"unassigned"}
    lights, devices = {}, {}
    for r in data.rooms:
        require(r.id not in rooms, "房间编号重复")
        validate_room(db, home, r)
        rooms[r.id] = ident()
        db.execute("INSERT INTO rooms VALUES(?,?,?,?)", (rooms[r.id], home, r.name, r.kind))
    if data.gateway:
        gid = make_gateway(db, home)
        db.execute("UPDATE gateways SET online=? WHERE id=?", (data.gateway.online, gid))
        for l in data.gateway.lights:
            require(l.id not in lights, "硬件编号重复")
            lights[l.id] = ident()
            db.execute("INSERT INTO hardware VALUES(?,?,?,?,?,?,?)",
                       (lights[l.id], gid, l.name, l.fault, l.power, l.brightness, l.temperature))
    for d in data.devices:
        require(data.gateway and d.room in rooms and d.id not in devices, "设备、房间或网关引用有误")
        require(d.hardware is None or d.hardware in lights, "硬件已绑定或不存在")
        devices[d.id] = ident()
        db.execute("INSERT INTO devices VALUES(?,?,?,?,?,?,0,?)",
                   (devices[d.id], home, lights.pop(d.hardware, None), d.name, rooms[d.room], d.source, ident()))
    require(sum(m.role == "owner" for m in data.members) == 1, "家庭必须恰有一位所有者")
    seen = set()
    for m in data.members:
        key = m.username.casefold()
        require(key not in seen and m.grants.keys() <= devices.keys(), "成员或授权引用有误")
        seen.add(key)
        if m.role == "owner" or key == user["username"].casefold():
            continue
        grants = {devices[d]:v for d,v in m.grants.items()}
        local = known.get(m.username)
        if seed:
            local = db.one("SELECT id uid FROM users WHERE username=?", m.username)
        if local:
            admin = m.role == "admin" and (seed or local["role"] == "admin")
            db.execute("INSERT INTO members VALUES(?,?,?)", (home, local["uid"], admin))
            for d, value in grants.items():
                db.execute("INSERT INTO grants VALUES(?,?,?,?)", (home, local["uid"], d, value))
        else:
            db.execute("INSERT INTO pending_members VALUES(?,?,?,?)",
                       (home, m.username, m.role, json.dumps(grants)))
    return home


@router.get("/homes/{home}/package")
def package(request: Request, home: str):
    with transaction(False) as db:
        require(access(db, request, home)["role"] == "owner", "仅所有者可导出", 403)
        return export(db, home)


@router.post("/import")
def load(request: Request, data: Package):
    with transaction() as db:
        user = identity(db, request)
        return choose(db, request, user, restore(db, user, data))


@router.post("/homes/{home}/reload")
def reload_demo(request: Request, home: str, data: Package):
    with transaction() as db:
        user = access(db, request, home)
        require(user["role"] == "owner" and db.one("SELECT id FROM homes WHERE id=? AND demo=1", home),
                "仅所有者可重载演示家庭", 403)
        restore(db, user, data, replace=home)
    return {"ok": True}


def seed_demo():
    with transaction() as db:
        if not db.execute("INSERT OR IGNORE INTO initialized VALUES('demo')").rowcount:
            return
        data = Package.model_validate_json((ROOT/"examples/standard-home.json").read_bytes())
        owner = db.one("SELECT id uid,username FROM users WHERE username='admin'")
        home = restore(db, owner, data, seed=True)
        other = db.one("SELECT id FROM users WHERE username='other'")["id"]
        second = create_home(db, other, Home(name="湖滨公寓"), True)
        db.execute("UPDATE users SET last_home=? WHERE username IN ('admin','member') AND last_home IS NULL", (home,))
        db.execute("UPDATE users SET last_home=? WHERE id=? AND last_home IS NULL", (second, other))
