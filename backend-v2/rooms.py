from rules import require_unused
from fastapi import APIRouter, Request
from pydantic import Field
from base import Input, require
from db import transaction, ident
from accounts import access

router = APIRouter(prefix="/api/homes/{home}")
KINDS = "客厅 卧室 厨房 餐厅 卫生间 书房 阳台 儿童房 玄关 走廊 洗衣房 储物间 衣帽间 影音室 健身房 车库 庭院 其他".split()


class Room(Input):
    name: str = Field(min_length=1, max_length=40)
    kind: str


def validate_room(db, home, data, exclude=""):
    require(data.kind in KINDS and data.name not in ("全屋", "未分配"), "请选择房间类型并避开保留名称")
    require(not db.one("SELECT id FROM rooms WHERE home=? AND name=? AND id<>?", home, data.name, exclude),
            "房间名已存在，请换一个", 409)


@router.post("/rooms")
def create(request: Request, home: str, data: Room):
    with transaction() as db:
        access(db, request, home, True)
        validate_room(db, home, data)
        rid = ident()
        db.execute("INSERT INTO rooms VALUES(?,?,?,?)", (rid, home, data.name, data.kind))
        return {"id": rid}


@router.post("/rooms/{room}")
def edit(request: Request, home: str, room: str, data: Room):
    with transaction() as db:
        access(db, request, home, True)
        validate_room(db, home, data, room)
        require(db.execute("UPDATE rooms SET name=?,kind=? WHERE home=? AND id=?",
                           (data.name, data.kind, home, room)).rowcount, "房间不存在", 404)
    return {"ok": True}


@router.post("/rooms/{room}/remove")
def remove(request: Request, home: str, room: str):
    with transaction() as db:
        access(db, request, home, True)
        require_unused(db,home,room)
        plan=db.one("SELECT document FROM floor_plans WHERE home=?",home)
        if plan:
            import floors
            doc=floors.Plan.model_validate_json(plan["document"])
            assigned=[item for item in doc.items if item.room==room]
            if assigned:
                for item in assigned:
                    item.room=None
                floors.write(db,home,doc)
        require(db.execute("DELETE FROM rooms WHERE home=? AND id=?", (home, room)).rowcount, "房间不存在")
        db.execute("UPDATE devices SET room='unassigned' WHERE home=? AND room=?", (home, room))
    return {"ok": True}
