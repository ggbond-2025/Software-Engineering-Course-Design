from fastapi import APIRouter, Request
from pydantic import Field
from base import Input, require
from accounts import access
from db import transaction
from devices import levels
from members import list_members
from catalog import TYPES
from station import log, PENDING

router = APIRouter(prefix="/api/homes/{home}")


class Cell(Input):
    uid: str
    device: str
    before: int = Field(strict=True, ge=0, le=2)
    level: int = Field(strict=True, ge=0, le=2)


class Patch(Input):
    cells: list[Cell] = Field(min_length=1)


@router.post("/permissions")
def permissions(request: Request, home: str, data: Patch):
    with transaction() as db:
        actor = access(db, request, home, True)
        users = {m["uid"]:m["username"] for m in list_members(db, home) if m["role"] == "member"}
        for cell in data.cells:
            dev = db.one("SELECT * FROM devices WHERE home=? AND id=? AND removed=0", home, cell.device)
            require(dev and cell.uid in users, "家庭成员或设备已变更", 409)
            original = db.one("SELECT level FROM grants WHERE uid=? AND device=?", cell.uid, cell.device)
            require((original["level"] if original else TYPES[dev["kind"]]["level"]) == cell.before, "权限已变更，请检查后重试", 409)
            require(cell.level<=max(1,TYPES[dev["kind"]]["level"]), "该设备只支持查看")
            db.execute("INSERT OR REPLACE INTO grants VALUES(?,?,?,?)", (home, cell.uid, cell.device, cell.level))
            if cell.level < 2:
                db.execute("""UPDATE events SET result='权限已撤回' WHERE device=? AND actor=? AND result IN (?, '等待延时')""",
                           (cell.device, users[cell.uid], PENDING))
            label = ("不可见", "仅查看", "可控制")[cell.level]
            log(db, dev, actor["username"], "授权 · "+users[cell.uid]+" · "+label)
    return {"ok": True}


def history(db, view):
    home = view["houseId"]
    admin = view["role"] != "member"
    if admin:
        view["grants"] = {m["uid"]: levels(db, home, m["uid"])
                          for m in view["members"] if m["role"] == "member"}
    view["logs"] = db.rows("""SELECT e.id,e.device,e.name,e.actor,e.action,e.result,e.created,e.stamp,e.run
        FROM events e JOIN devices d ON d.id=e.device LEFT JOIN grants g ON g.device=e.device AND g.uid=?
        WHERE e.home=? AND (? OR (coalesce(g.level,CASE WHEN d.kind IN ('camera','people') THEN 0 ELSE 2 END)>0 AND e.action NOT LIKE '授权 · %'))
        ORDER BY e.id DESC LIMIT 200""", view["uid"], home, admin)
