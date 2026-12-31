"""Portable household snapshots. No local identities or secrets are trusted."""
import floors
from automation import put
from engine import Context, countdown_issue
from rules import Rule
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
from catalog import TYPES, initial, valid, CAPS, save_state
from environment import setup

router = APIRouter(prefix="/api")
Ref = Annotated[str, Field(min_length=1, max_length=64)]


class Location(Room):
    id: Ref


class Light(Input):
    id: Ref
    name: str = Field(min_length=1, max_length=48)
    kind: Ref="lamp"
    state: dict | None=None
    power: StrictBool=False
    brightness: StrictInt = Field(70, ge=0, le=100)
    temperature: StrictInt = Field(3500, ge=2700, le=6500)
    fault: Literal["正常", "离线", "无响应", "拒绝"]


class Station(Input):
    online: StrictBool
    lights: list[Light]


class Binding(Device):
    kind: Ref="lamp"
    id: Ref
    hardware: Ref | None
    source: Literal["发现", "直接创建"]


class Member(Input):
    username: str = Field(min_length=1, max_length=40)
    role: Literal["owner", "admin", "member"]
    grants: dict[Ref, Annotated[StrictInt, Field(ge=0, le=2)]]


class Climate(Input):
    room: Ref
    air: float=Field(ge=-40,le=60)
    humidity: float=Field(ge=0,le=100)


class World(Input):
    stamp: Annotated[float, Field(ge=0,le=4133980800)] | Literal["now"]
    speed: Literal[0,1,10,60,360]
    outdoor: float=Field(ge=-60,le=60)
    humidity: float=Field(ge=0,le=100)
    weather: Literal["晴","多云","阴","雨","雪"]
    people: int=Field(ge=0,le=100)
    climate:list[Climate]


class SavedRule(Input):
    # Absolute household time prevents a restored countdown starting over.
    countdownEnd: float | None = Field(None, ge=0, le=1e11)
    processedUntil: float | None = Field(None, ge=0, le=1e11)
    lastDay: str = Field("",pattern=r"^(?:\d{4}-\d{2}-\d{2})?$")
    skipped: StrictBool = False
    rule: Rule
    enabled: StrictBool=True


class Package(Input):
    rules: list[SavedRule]=[]
    version: Literal[1,2,3]
    plan: floors.Plan | None = None
    simulation: World | None=None
    home: Home
    rooms: list[Location]
    members: list[Member]
    gateway: Station | None
    devices: list[Binding]


def export(db, home):
    info = db.one("SELECT name,city,zone,cover,mode,layout FROM homes WHERE id=?", home)
    rooms = db.rows("SELECT id,name,kind FROM rooms WHERE home=?", home)
    devices = db.rows("SELECT id,name,hardware,source,room,kind,image FROM devices WHERE home=? AND removed=0", home)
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
        lights = db.rows("SELECT id,name,kind,state,fault FROM hardware WHERE gateway=?", gate["id"])
        for lamp in lights:
            lamp["state"]={k:v for k,v in json.loads(lamp["state"]).items() if k in CAPS or k in ("curtainGoal","sheerGoal")}
        gate = Station(online=bool(gate["online"]), lights=lights)
    world=db.one("SELECT stamp,speed,outdoor,humidity,weather,people FROM simulation WHERE home=?",home)
    if world:
        world["climate"]=db.rows("SELECT c.* FROM climate c JOIN rooms r ON r.id=c.room WHERE r.home=?",home)
    rules=[]
    for row in db.rows("SELECT * FROM rules WHERE home=?",home):
        rule=Rule.model_validate_json(row["spec"])
        state=json.loads(row["runtime"])
        saved=SavedRule(rule=rule,enabled=bool(row["enabled"]),skipped=bool(state.get("skip")))
        if rule.kind=="time" and rule.countdown:
            end=state.get("due")
            saved.countdownEnd=end if end and end>state.get("water",0) and not countdown_issue(db,home,state) else 0
        elif rule.kind=="time":
            saved.processedUntil=state.get("water")
            saved.lastDay=state.get("day","")
        rules.append(saved)
    _,plan=floors.read(db,home)
    return Package(version=3 if plan else 2,plan=plan,rules=rules,simulation=world, home=info, rooms=rooms, members=people, devices=devices, gateway=gate)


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
    if data.simulation:
        setup(db)
        w=data.simulation
        # Presets use the wall time captured by setup. Exported snapshots keep their saved instant.
        db.execute("UPDATE simulation SET stamp=coalesce(?,wall),speed=?,outdoor=?,humidity=?,weather=?,people=? WHERE home=?",
                   (None if w.stamp=="now" else w.stamp,w.speed,w.outdoor,w.humidity,w.weather,w.people,home))
        for item in w.climate:
            require(item.room in rooms and item.room not in ("whole","unassigned"),"环境引用有误")
            db.execute("UPDATE climate SET air=?,humidity=? WHERE room=?", (item.air,item.humidity,rooms[item.room]))
    if data.gateway:
        gid = make_gateway(db, home)
        db.execute("UPDATE gateways SET online=? WHERE id=?", (data.gateway.online, gid))
        for l in data.gateway.lights:
            require(l.id not in lights, "硬件编号重复")
            lights[l.id] = ident()
            state=initial(l.kind)
            if l.state is None and l.kind=="lamp":
                state.update(power=l.power,brightness=l.brightness,kelvin=l.temperature)
            for k,v in (l.state or {}).items():
                moving=l.kind=="curtain" and k in ("curtainGoal","sheerGoal")
                require(valid(k[:-4],v) if moving else k in state and valid(k,v),"设备状态有误")
                state[k]=v
            db.execute("INSERT INTO hardware(id,gateway,name,fault,kind) VALUES(?,?,?,?,?)",
                       (lights[l.id],gid,l.name,l.fault,l.kind))
            save_state(db,lights[l.id],state)
    for d in data.devices:
        require(data.gateway and d.room in rooms and d.id not in devices, "设备、房间或网关引用有误")
        require(d.hardware is None or d.hardware in lights, "硬件已绑定或不存在")
        devices[d.id] = ident()
        initial(d.kind)
        hid=lights.pop(d.hardware,None)
        require(not hid or db.one("SELECT id FROM hardware WHERE id=? AND kind=?",hid,d.kind),"硬件类型不匹配")
        if d.kind=="people":
            require(d.room=="whole" and not db.one("SELECT 1 FROM devices WHERE home=? AND kind='people'",home),"人数设备归属有误")
        db.execute("INSERT INTO devices VALUES(?,?,?,?,?,?,0,?,?,?)",
                   (devices[d.id],home,hid,d.name,rooms[d.room],d.source,ident(),d.kind,d.image))
    require(sum(m.role == "owner" for m in data.members) == 1, "家庭必须恰有一位所有者")
    if data.plan:
        plan=data.plan.model_copy(deep=True)
        for obj in plan.items:
            if obj.room:
                require(obj.room in rooms,"家具所属房间不存在")
                obj.room=rooms[obj.room]
            if obj.device:
                require(obj.device in devices,"户型引用的设备不存在")
                obj.device=devices[obj.device]
        floors.write(db,home,plan)
    if data.rules:
        refs={**rooms,**devices,"home":"home"}
        require(len(refs)==len(rooms)+len(devices)+1,"设备和房间编号冲突")
        ctx=Context(db,home)
        for item in data.rules:
            r=item.rule.model_copy(deep=True)
            for c in r.operands():
                c.source=refs.get(c.source,"")
            for a in r.actions:
                a.device=devices.get(a.device,"")
            if r.ac:
                r.ac=devices.get(r.ac,"")
            if r.sensor:
                r.sensor=refs.get(r.sensor,"")
            rid=put(db,ctx,r,enabled=item.enabled,uid=user["uid"])
            if item.skipped or r.kind=="time":
                state=json.loads(db.one("SELECT runtime FROM rules WHERE id=?",rid)["runtime"])
                state["skip"]=item.skipped
                if r.kind=="time" and r.countdown:
                    # Old exports cannot distinguish completed and pending commands.
                    end=item.countdownEnd or 0
                    state["due"]=end
                    if end<=ctx.now:
                        state["expired"]=True
                        db.execute("UPDATE rules SET enabled=0 WHERE id=?",(rid,))
                elif r.kind=="time":
                    # A clock rewind must not repeat a date already handled before export.
                    state["water"]=max(ctx.now,item.processedUntil or 0)
                    state["day"]=item.lastDay
                db.execute("UPDATE rules SET runtime=? WHERE id=?",(json.dumps(state),rid))
    limits={d.id:max(1,TYPES[d.kind]["level"]) for d in data.devices}
    seen = set()
    for m in data.members:
        key = m.username.casefold()
        require(key not in seen and m.grants.keys() <= devices.keys(), "成员或授权引用有误")
        require(all(v<=limits[k] for k,v in m.grants.items()),"只读设备不可授权控制")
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
        demo = db.one("SELECT phase FROM demo_homes WHERE home=?", home)
        restore(db, user, data, replace=home)
        if demo:
            db.execute("INSERT INTO demo_homes VALUES(?,?)", (demo["phase"], home))
    return {"ok": True}


def add_demo_scenes(db):
    """Upgrade existing built-in demos once. Leave edited, ambiguous and private homes alone."""
    if not db.execute("INSERT OR IGNORE INTO initialized VALUES('manual-scenes-v1')").rowcount:
        return
    for row in db.rows("SELECT phase,home FROM demo_homes"):
        home=row["home"]
        data=Package.model_validate_json((ROOT / "examples" / (row["phase"]+"-home.json")).read_bytes())
        ctx=Context(db,home)
        manual={r.name for entry in db.rows("SELECT spec FROM rules WHERE home=?",home)
                if (r:=Rule.model_validate_json(entry["spec"])).kind=="manual"}
        refs={}
        for ref in data.devices:
            matches=[d["id"] for d in ctx.devices.values() if d["kind"]==ref.kind and d["name"]==ref.name]
            if len(matches)==1:
                refs[ref.id]=matches[0]
        for item in data.rules:
            r=item.rule
            if r.kind!="manual" or r.name not in ("回家","离家") or r.name in manual:
                continue
            if all(k in refs for k in r.targets()+[c.source for c in r.conditions]):
                for c in r.conditions:
                    c.source=refs[c.source]
                for a in r.actions:
                    a.device=refs[a.device]
                put(db,ctx,r)


def seed_demo():
    with transaction() as db:
        add_demo_scenes(db)
        if not db.execute("INSERT OR IGNORE INTO initialized VALUES('demo')").rowcount:
            return
        data = Package.model_validate_json((ROOT/"examples/standard-home.json").read_bytes())
        owner = db.one("SELECT id uid,username FROM users WHERE username='admin'")
        home = restore(db, owner, data, seed=True)
        other = db.one("SELECT id FROM users WHERE username='other'")["id"]
        second = create_home(db, other, Home(name="湖滨公寓 6-1203"), True)
        db.execute("UPDATE users SET last_home=? WHERE username IN ('admin','member') AND last_home IS NULL", (home,))
        db.execute("UPDATE users SET last_home=? WHERE id=? AND last_home IS NULL", (second, other))


@router.post("/demo/{phase}")
def open_demo(request: Request, phase: Literal["phase4", "phase5"]):
    with transaction() as db:
        user = identity(db, request)
        demo = db.one("SELECT home FROM demo_homes WHERE phase=?", phase)
        if demo:
            home = demo["home"]
            require(db.one("SELECT 1 FROM members WHERE home=? AND uid=?", home, user["uid"]),
                    "演示家庭已存在，请凭邀请码加入", 403)
        else:
            data = Package.model_validate_json((ROOT / "examples" / f"{phase}-home.json").read_bytes())
            home = restore(db, user, data)
            db.execute("INSERT INTO demo_homes VALUES(?,?)", (phase, home))
        return choose(db, request, user, home)
