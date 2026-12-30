import floors
import automation
import permissions
import devices
import members
import rooms
import keeper_state
from departure import checks
from time import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import Field, model_validator
from db import transaction, ident
from accounts import token, identity, access, session
from base import Input, require

router = APIRouter(prefix="/api")


class Home(Input):
    name: str = Field(min_length=1, max_length=48)
    city: str = Field(default="", max_length=48)
    zone: str = "Asia/Shanghai"
    mode: Literal["日常", "离家", "睡眠", "夜晚","度假"] = "日常"
    cover: Literal["暖阳", "松林", "暮色"] = "暖阳"
    layout: bool = True

    @model_validator(mode="after")
    def valid_zone(self):
        try:
            if self.zone.startswith(("posix/", "right/")) or self.zone in ("localtime", "posixrules"):
                raise ValueError("时区无效")
            if self.mode=="睡眠":
                self.mode="夜晚"
            ZoneInfo(self.zone)
        except (ZoneInfoNotFoundError, ValueError):
            if self.zone not in ("Asia/Shanghai", "UTC"):
                raise ValueError("时区无效")
        return self


def choose(db, request, user, home):
    db.execute("UPDATE sessions SET home=? WHERE token=?", (home, token(request)))
    db.execute("UPDATE users SET last_home=? WHERE id=?", (home, user["uid"]))
    return session(db, dict(user, home=home))


def create_home(db, uid, data, demo=False, home=None):
    home = home or ident()
    db.execute("INSERT INTO homes VALUES(?,?,?,?,?,?,?,?,?,?)",
               (home, data.name, uid, data.city, data.zone, data.cover, data.mode, data.layout, time(), demo))
    db.execute("INSERT INTO members VALUES(?,?,1)", (home, uid))
    return home


@router.post("/homes")
def create(request: Request, data: Home):
    with transaction() as db:
        user = identity(db, request)
        return choose(db, request, user, create_home(db, user["uid"], data))


@router.post("/homes/{home}/select")
def select(request: Request, home: str):
    with transaction() as db:
        user = identity(db, request)
        require(db.one("SELECT 1 FROM members WHERE home=? AND uid=?", home, user["uid"]), "无法进入该家庭", 403)
        return choose(db, request, user, home)


@router.post("/homes/{home}/edit")
def edit(request: Request, home: str, data: Home):
    with transaction() as db:
        access(db, request, home, True)
        db.execute("UPDATE homes SET name=?,city=?,zone=?,mode=?,cover=?,layout=? WHERE id=?",
                   (data.name, data.city, data.zone, data.mode, data.cover, data.layout, home))
    return {"ok": True}


def snapshot(db, request):
    user = identity(db, request)
    view = session(db, user)
    view["demos"] = {row["phase"]: row["home"] for row in db.rows("""
        SELECT d.phase,m.home FROM demo_homes d LEFT JOIN members m
        ON m.home=d.home AND m.uid=?""", user["uid"])}
    home = view["houseId"]
    if home:
        devices.populate(db, view)
        view["departure"] = checks(view["devices"])
        view["members"] = members.list_members(db, home)
        permissions.history(db, view)
        automation.populate(db,view)
        if view["role"] != "member":
            view["pending"] = db.rows("SELECT username,role FROM pending_members WHERE home=?", home)
            view["invite"] = db.one("SELECT code FROM invites WHERE home=? AND expires>?", home, time())
        view["kinds"] = rooms.KINDS
        view["rooms"] = db.rows("SELECT * FROM rooms WHERE home=? ORDER BY rowid", home)
        view["home"] = db.one("""SELECT h.*,u.username creator FROM homes h
                                JOIN users u ON u.id=h.owner WHERE h.id=?""", home)
        floors.populate(db,view)
        keeper_state.populate(db, view)
    return view


@router.get("/state")
def state(request: Request):
    with transaction(False) as db:
        return snapshot(db, request)


class DeleteHome(Input):
    name: str


@router.post("/homes/{home}/delete")
def delete_home(request: Request, home: str, data: DeleteHome):
    with transaction() as db:
        user = access(db, request, home)
        require(user["role"] == "owner", "仅所有者可删除家庭", 403)
        require(db.one("SELECT id FROM homes WHERE id=? AND name=?", home, data.name),
                "家庭名称不匹配，请重新确认", 409)
        db.execute("DELETE FROM homes WHERE id=?", (home,))
        for table, column, uid in (("sessions", "home", "uid"), ("users", "last_home", "id")):
            db.execute(f"""UPDATE {table} SET {column}=(
                SELECT m.home FROM members m JOIN homes h ON h.id=m.home
                WHERE m.uid={table}.{uid} ORDER BY h.created LIMIT 1
            ) WHERE {column}=?""", (home,))
    return {"ok": True}
