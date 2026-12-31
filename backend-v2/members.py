import json
import secrets
from time import time
from typing import Literal
from fastapi import APIRouter, Request
from base import Input, require
from db import transaction
from accounts import access, identity

router = APIRouter(prefix="/api")


def list_members(db, home):
    return db.rows("""SELECT u.username,m.uid, CASE WHEN h.owner=m.uid THEN 'owner'
        WHEN m.admin THEN 'admin' ELSE 'member' END role
        FROM members m JOIN homes h ON h.id=m.home JOIN users u ON m.uid=u.id
        WHERE m.home=? ORDER BY m.rowid""", home)


@router.post("/homes/{home}/invite")
def invite(request: Request, home: str):
    with transaction() as db:
        access(db, request, home, True)
        db.execute("DELETE FROM invites WHERE home=?", (home,))
        code = secrets.token_hex(5).upper()
        db.execute("INSERT INTO invites VALUES(?,?,?)", (code, home, time()+86400))
        return {"code": code}


class Join(Input):
    code: str


@router.post("/join")
def join(request: Request, data: Join):
    from homes import choose
    with transaction() as db:
        user = identity(db, request)
        entry = db.one("SELECT home FROM invites WHERE code=? AND expires>?", data.code.upper(), time())
        require(entry, "邀请码无效或已过期")
        home = entry["home"]
        db.execute("INSERT OR IGNORE INTO members(home,uid) VALUES(?,?)", (home, user["uid"]))
        pending = db.one("SELECT * FROM pending_members WHERE home=? AND username=?", home, user["username"])
        if pending:
            for did, value in json.loads(pending["grants"]).items():
                db.execute("INSERT INTO grants VALUES(?,?,?,?)", (home, user["uid"], did, value))
            db.execute("DELETE FROM pending_members WHERE home=? AND username=?", (home, user["username"]))
        return choose(db, request, user, home)


class Change(Input):
    action: Literal["admin", "member", "remove"]


@router.post("/homes/{home}/members/{uid}")
def change(request: Request, home: str, uid: str, data: Change):
    with transaction() as db:
        manager = access(db, request, home, True)
        target = next((m for m in list_members(db, home) if m["uid"] == uid), None)
        require(target and target["role"] != "owner", "无法操作该成员", 403)
        require(manager["role"] == "owner" or
                (target["role"] == "member" and data.action == "remove"), "只有所有者可以任免管理员", 403)
        if data.action == "remove" or (target["role"] == "admin" and data.action == "member"):
            db.execute("""UPDATE events SET result='权限已变更' WHERE home=? AND actor=? AND result IN ('处理中','等待延时')""",
                       (home, target["username"]))
        if data.action == "remove":
            db.execute("DELETE FROM members WHERE home=? AND uid=?", (home, uid))
            db.execute("DELETE FROM invites WHERE home=?", (home,))
        else:
            db.execute("UPDATE members SET admin=? WHERE home=? AND uid=?", (data.action == "admin", home, uid))
    return {"ok": True}
