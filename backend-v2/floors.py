"""Single-floor documents. Coordinates and dimensions are millimetres, never room IDs."""
import json
import math
from typing import Annotated, Literal
from fastapi import APIRouter, Request
from pydantic import Field, StrictBool, StrictInt
from accounts import access
from base import Input, require
from catalog import LIB, TYPES
from db import ident, transaction

router = APIRouter(prefix="/api/homes/{home}")
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Axis = Annotated[StrictInt, Field(ge=-100000, le=100000)]
Size = Annotated[StrictInt, Field(ge=10, le=20000)]
Point = tuple[Axis, Axis]


class Wall(Input):
    id: Key
    a: Point
    b: Point


class Opening(Input):
    id: Key
    wall: Key
    kind: Literal["single","double","slide","passage","window"]
    t: StrictInt  # distance from the start to the centre along the wall
    width: Size = Field(ge=200)
    side: Literal[-1,1] = 1
    flip: StrictBool = False


class Object(Input):
    id: Key
    kind: Key
    x: Axis
    y: Axis
    w: Size
    h: Size
    z: Size
    r: StrictInt = 0
    color: str = Field(default="",pattern="^(#[a-fA-F0-9]{6})?$")
    parent: Key | None = None
    device: Key | None = None
    name: str = Field(default="",max_length=48)
    note: str = Field(default="",max_length=160)
    room: Key | None = None
    status: Literal["在用","闲置","待维修"] = "在用"


class Plan(Input):
    version: Literal[1] = 1
    floor: Key = "ground"
    grid: Literal[100,200] = 100
    walls: list[Wall] = Field(max_length=500)
    openings: list[Opening] = Field(max_length=300)
    items: list[Object] = Field(max_length=400)


def rotate(x,y,angle):
    a=math.radians(angle)
    return x*math.cos(a)-y*math.sin(a),x*math.sin(a)+y*math.cos(a)


def corners(i):
    return [(i.x+x,i.y+y) for x,y in (rotate(u*i.w/2,v*i.h/2,i.r)
            for u,v in ((-1,-1),(1,-1),(1,1),(-1,1)))]


def overlaps(a,b):
    # Separating axes of the two rectangles or a rectangle and a wall segment.
    for poly in (a,b):
        for (x,y),(u,v) in zip(poly,poly[1:3]):
            length=math.hypot(u-x,v-y)
            def project(p):
                return (p[0]*(v-y)+p[1]*(x-u))/length
            first=list(map(project,a))
            second=list(map(project,b))
            if max(first)<=min(second)+1 or max(second)<=min(first)+1:
                return False
    return True


def validate(plan, devices, rooms=()):
    walls={w.id:w for w in plan.walls}
    holes={o.id:o for o in plan.openings}
    items={i.id:i for i in plan.items}
    require(len(set(walls)|set(holes)|set(items))==len(plan.walls)+len(plan.openings)+len(plan.items),
            "户型对象编号重复")
    spans={}
    for w in plan.walls:
        dx,dy=w.b[0]-w.a[0],w.b[1]-w.a[1]
        require((dx or dy) and (not dx or not dy or abs(dx)==abs(dy)),"墙体只支持横、竖和 45°")
        slope=0 if not dy else 2 if not dx else 1 if dx*dy>0 else -1
        line=(slope,w.a[0] if not dx else w.a[1]-slope*w.a[0])
        lo,hi=sorted([p[0 if dx else 1] for p in (w.a,w.b)])
        require(all(lo>=b or hi<=a for a,b in spans.get(line,[])),"公共墙体不可重复")
        spans.setdefault(line,[]).append((lo,hi))
    intervals={}
    for o in plan.openings:
        w=walls.get(o.wall)
        require(w,"门窗缺少依附墙体")
        a,b=o.t-o.width/2,o.t+o.width/2
        require(a>=-1 and b<=math.dist(w.a,w.b)+1,"门窗超过墙体长度")
        require(all(a>=d or b<=c for c,d in intervals.get(w.id,[])),"门窗位置重叠")
        intervals.setdefault(w.id,[]).append((a,b))
    placed=set()
    mounts=set()
    layers={}
    for i in plan.items:
        spec=LIB.get(i.kind)
        require(spec and i.r in range(0,360,45),"未知物品或角度")
        require(bool(i.device)==(i.kind in TYPES),"请使用有效的设备引用")
        require(not i.room or i.room in rooms,"物品所属房间不存在")
        if i.device:
            require(not (i.name or i.note or i.room) and i.status=="在用","智能设备请使用设备资料")
            require(devices.get(i.device)==i.kind and i.device not in placed,"设备已移除、重复或不属于当前家庭")
            placed.add(i.device)
        layer=spec["layer"]
        if layer in ("window","door","opening","wall"):
            w=walls.get(i.parent)
            if layer!="wall":
                o=holes.get(i.parent)
                require(o and o.kind!="passage" and (layer=="opening" or
                        (layer=="window")== (o.kind=="window")),"请将设备放在对应门窗上")
                require((i.parent,i.kind) not in mounts,"此门窗已有同类设备")
                mounts.add((i.parent,i.kind))
                w=walls[o.wall]
                length=math.dist(w.a,w.b)
                target=[a+(b-a)*o.t/length for a,b in zip(w.a,w.b)]
                require(math.dist(target,(i.x,i.y))<=2,"门窗附件位置无效")
            else:
                require(w and abs(math.dist(w.a,(i.x,i.y))+math.dist(w.b,(i.x,i.y))-math.dist(w.a,w.b))<=1
                        and abs((i.x-w.a[0])*(w.b[1]-w.a[1])-(i.y-w.a[1])*(w.b[0]-w.a[0]))<=math.dist(w.a,w.b),
                        "请将物品挂在墙上")
                t=math.dist(w.a,(i.x,i.y))
                require(i.w/2-1<=t<=math.dist(w.a,w.b)-i.w/2+1 and
                        all(t+i.w/2<=a+1 or t-i.w/2>=b-1 for a,b in intervals.get(w.id,[])),"墙面空间不足")
                require(all(abs(t-p)>=(i.w+width)/2-1 for p,width in layers.get(("wall",w.id),[])),"墙面物品重叠")
                layers.setdefault(("wall",w.id),[]).append((t,i.w))
            continue
        poly=corners(i)
        if i.parent:
            base=items.get(i.parent)
            require(spec.get("stack") and base and not base.parent and LIB.get(base.kind,{}).get("surface"),
                    "无效的台面挂载")
            for x,y in poly:
                u,v=rotate(x-base.x,y-base.y,-base.r)
                require(abs(u)<=base.w/2+1 and abs(v)<=base.h/2+1,"物品超出台面")
            layer=("top",i.parent)
        require(not any(overlaps(poly,[w.a,w.b]) for w in plan.walls),spec["name"]+"与墙体相交")
        require(not any(overlaps(poly,p) for p in layers.get(layer,[])),spec["name"]+"与其他物品重叠")
        layers.setdefault(layer,[]).append(poly)


def read(db,home):
    row=db.one("SELECT * FROM floor_plans WHERE home=?",home)
    return (row["revision"],json.loads(row["document"])) if row else ("",None)


def write(db,home,plan):
    devices={d["id"]:d["kind"] for d in db.rows("SELECT id,kind FROM devices WHERE home=? AND removed=0",home)}
    rooms={r["id"] for r in db.rows("SELECT id FROM rooms WHERE home=?",home)}
    validate(plan,devices,rooms)
    rev=ident()
    db.execute("INSERT OR REPLACE INTO floor_plans VALUES(?,?,?)",(home,rev,plan.model_dump_json()))
    return rev


def prune(db,home,did):
    _,plan=read(db,home)
    if not plan:
        return
    ids={i["id"] for i in plan["items"] if i["device"]==did}
    if ids:
        plan["items"]=[i for i in plan["items"] if i["id"] not in ids and i["parent"] not in ids]
        write(db,home,Plan.model_validate(plan))


def populate(db,view):
    if not view["home"]["layout"]:
        return
    rev,plan=read(db,view["houseId"])
    view.update(plan=plan,planRevision=rev)
    if not plan or view["role"]!="member":
        return
    visible={d["id"] for d in view["devices"]}
    # Private instruments disappear. Large appliances retain an inert silhouette only.
    safe=[]
    for i in plan["items"]:
        if not i["device"] or i["device"] in visible:
            safe.append(i)
        elif i["kind"] in ("tv","airConditioner","fridge","recliner","liftDesk"):
            safe.append(dict(i,device=None,masked=True,color=""))
    plan["items"]=safe


class Save(Input):
    revision: str
    plan: Plan


@router.post("/plan")
def save(request:Request,home:str,data:Save):
    with transaction() as db:
        access(db,request,home,True)
        require(db.one("SELECT layout FROM homes WHERE id=?",home)["layout"],"请先启用户型")
        require(data.revision==read(db,home)[0],"户型已在其他窗口更新，请取消并重新编辑",409)
        return {"revision":write(db,home,data.plan)}


@router.post("/plan/preview")
def preview(request:Request,home:str,data:Plan):
    with transaction(False) as db:
        access(db,request,home,True)
        validate(data,{})
        return data
