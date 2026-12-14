import json
import sqlite3
import time
from hashlib import sha256

from fastapi import APIRouter, Request, Response

from backend.api.auth import account, select_house, session
from backend.core.database import new_id, transaction
from backend.models.validation import Problem, check, fields, identifier, string
from backend.services import reference_layout, journal

router = APIRouter(prefix="/api")
LAYOUT_FIELDS = (
    "rooms", "walls", "openings", "placements", "roomOutlines", "referenceItems", "referenceSlots",
)


def managed(db, request, house):
    info = session(db, request, True)
    check(info["houseId"] == house, "houseId", "需要本屋管理员权限", 403)
    return info


def audit(db, house, kind, target, value):
    db.execute(
        "INSERT INTO access_changes(houseId,kind,target,value) VALUES (?,?,?,?)",
        (house, kind, target, json.dumps(value, ensure_ascii=False)),
    )


@router.get("/invitations")
def received(request: Request):
    with transaction() as db:
        actor = account(db, request)["username"]
        rows = db.execute(
            """SELECT i.id,i.houseId,h.name FROM invitations i JOIN houses h USING(houseId)
            WHERE target=? AND status='pending' AND expires>?""",
            (actor, time.time()),
        )
        return [dict(r) for r in rows]


@router.get("/houses/{house}/members")
def members(house: str, request: Request):
    with transaction() as db:
        managed(db, request, house)
        return {
            "members": [
                dict(r)
                for r in db.execute(
                    "SELECT username,role FROM memberships WHERE houseId=?", (house,)
                )
            ],
            "invitations": [
                dict(r)
                for r in db.execute(
                    """SELECT id,target,expires FROM invitations
                WHERE houseId=? AND status='pending' AND expires>?""",
                    (house, time.time()),
                )
            ],
        }


@router.post("/houses/{house}/invitations")
def invite(house: str, payload: dict, request: Request):
    target = identifier(payload.get("username"), "username")
    with transaction(True) as db:
        managed(db, request, house)
        check(
            db.execute("SELECT 1 FROM accounts WHERE username=?", (target,)).fetchone(),
            "username",
            "账号尚未注册",
        )
        check(
            not db.execute(
                "SELECT 1 FROM memberships WHERE username=? AND houseId=?",
                (target, house),
            ).fetchone(),
            "username",
            "已是本屋成员",
        )
        db.execute(
            "UPDATE invitations SET status='revoked' WHERE houseId=? AND target=? AND status='pending'",
            (house, target),
        )
        inv = new_id("invite")
        db.execute(
            "INSERT INTO invitations VALUES (?,?,?,?,'pending')",
            (inv, house, target, int(time.time()) + 86400),
        )
        journal.record(db, house, session(db, request)['username'], 'management', '发出邀请 · ' + target)
        return {"id": inv}


@router.delete("/houses/{house}/invitations/{inv}")
def revoke(house: str, inv: str, request: Request):
    with transaction(True) as db:
        managed(db, request, house)
        db.execute(
            "UPDATE invitations SET status='revoked' WHERE houseId=? AND id=? AND status='pending'",
            (house, inv),
        )
    return Response(status_code=204)


@router.post("/invitations/{inv}/accept")
def accept(inv: str, request: Request):
    with transaction(True) as db:
        actor = account(db, request)["username"]
        row = db.execute(
            "SELECT * FROM invitations WHERE id=? AND target=?", (inv, actor)
        ).fetchone()
        check(row and row["status"] != "revoked", "invitation", "邀请无效", 403)
        house = row["houseId"]
        if row["status"] == "pending":
            check(row["expires"] > time.time(), "invitation", "邀请已过期", 410)
            result = db.execute(
                "INSERT OR IGNORE INTO memberships VALUES (?,?,'member')",
                (actor, house),
            )
            if result.rowcount:
                audit(db, house, "membership", actor, "member")
                journal.record(db, house, actor, 'management', '加入家庭')
            db.execute("UPDATE invitations SET status='accepted' WHERE id=?", (inv,))
        return select_house(db, request, actor, house)


@router.patch("/houses/{house}/members/{target}")
def change_role(house: str, target: str, payload: dict, request: Request):
    role = payload.get("role")
    check(role in ("admin", "member"), "role", "角色无效")
    return update_member(house, target, role, request)


@router.delete("/houses/{house}/members/{target}")
def remove_member(house: str, target: str, request: Request):
    return update_member(house, target, None, request)


def update_member(house, target, role, request):
    with transaction(True) as db:
        actor = managed(db, request, house)['username']
        row = db.execute(
            "SELECT role FROM memberships WHERE houseId=? AND username=?",
            (house, target),
        ).fetchone()
        check(row, "username", "该账号尚未入屋", 404)
        if row[0] == "admin" and role != "admin":
            count = db.execute(
                "SELECT count(*) FROM memberships WHERE houseId=? AND role='admin'",
                (house,),
            ).fetchone()[0]
            check(count > 1, "role", "至少保留一名管理员", 409)
        if role:
            db.execute(
                "UPDATE memberships SET role=? WHERE houseId=? AND username=?",
                (role, house, target),
            )
        else:
            db.execute(
                "DELETE FROM memberships WHERE houseId=? AND username=?",
                (house, target),
            )
            db.execute(
                "UPDATE sessions SET houseId=NULL WHERE houseId=? AND username=?",
                (house, target),
            )
            db.execute(
                "UPDATE invitations SET status='revoked' WHERE houseId=? AND target=?",
                (house, target),
            )
            db.execute(
                "DELETE FROM grants WHERE houseId=? AND username=?", (house, target)
            )
            audit(db, house, "clear-grants", target, None)
        audit(db, house, "membership", target, role)
        journal.record(db, house, actor, 'management', '成员变更 · ' + target + ' · ' +
                       {'admin': '管理员', 'member': '普通成员', None: '移除'}[role])
        if role is None:
            db.execute('UPDATE household_plans SET due=NULL WHERE houseId=? AND username=?', (house, target))
    return Response(status_code=204)


@router.get("/houses/{house}/layout")
def layout(house: str, request: Request, response: Response):
    with transaction() as db:
        check(session(db, request)["houseId"] == house, "houseId", "房屋不匹配", 403)
        data = read_layout(db, house)
        response.headers["ETag"] = layout_etag(data)
        return data


def layout_etag(data):
    return '"' + sha256(json.dumps(data, sort_keys=True).encode()).hexdigest() + '"'


def stored_layout(db, house):
    row = db.execute("SELECT data FROM layouts WHERE houseId=?", (house,)).fetchone()
    return json.loads(row[0]) if row else {"walls": [], "openings": [], "placements": []}


def read_layout(db, house):
    data = stored_layout(db, house)
    anchors = {row["itemId"]: row for row in data["placements"] if row.get("openingId")}
    data.setdefault("roomOutlines", [])
    data["rooms"] = [
        dict(r)
        for r in db.execute(
            "SELECT roomId,name FROM rooms WHERE houseId=? ORDER BY rowid", (house,)
        )
    ]
    data["placements"] = [
        dict(r)
        for r in db.execute(
            """SELECT itemId,x,y,angle,roomId,iconScale FROM furniture
        WHERE houseId=? AND placed=1 AND removedAt IS NULL ORDER BY rowid""",
            (house,),
        )
    ]
    for placement in data["placements"]:
        if placement["iconScale"] == 100:
            del placement["iconScale"]
        anchor = anchors.get(placement["itemId"])
        if anchor and all(anchor.get(key) == placement[key] for key in ("x", "y", "roomId")):
            placement["openingId"] = anchor["openingId"]
    if "referenceSlots" in data:
        active = {row[0] for row in db.execute(
            "SELECT itemId FROM furniture WHERE houseId=? AND removedAt IS NULL", (house,)
        )}
        data["referenceSlots"] = {
            key: item_id for key, item_id in data["referenceSlots"].items() if item_id in active
        }
    for opening in data["openings"]:
        if (
            opening.get("lockItemId")
            and not db.execute(
                "SELECT 1 FROM furniture WHERE houseId=? AND itemId=? AND removedAt IS NULL",
                (house, opening["lockItemId"]),
            ).fetchone()
        ):
            opening.pop("lockItemId")
    return data


@router.put("/houses/{house}/layout")
def save_layout(house: str, payload: dict, request: Request, response: Response):
    fields(payload, LAYOUT_FIELDS, "layout")
    with transaction(True) as db:
        managed(db, request, house)
        expected = request.headers.get("If-Match")
        if expected:
            check(
                expected == layout_etag(read_layout(db, house)),
                "layout", "户型已在另一处更新，请核对当前图纸后重试", 409,
            )
        data = write_layout(db, house, payload)
        response.headers["ETag"] = layout_etag(data)
        return data


@router.get("/houses/{house}/layout/reference")
def preview_reference_layout(house: str, request: Request, response: Response):
    with transaction() as db:
        managed(db, request, house)
        current = read_layout(db, house)
        slots = stored_layout(db, house).get("referenceSlots", {})
        result = reference_layout.preview(db, house, reference_layout.load_sample(), current["placements"], slots)
        response.headers["ETag"] = layout_etag(current)
        from backend.api.gateways import simulation_host
        return dict(result, validationToken=layout_etag(result), simulator=bool(simulation_host(db, house)))


@router.post("/houses/{house}/layout/reference")
def import_reference_layout(house: str, request: Request, response: Response, payload: dict | None = None):
    if payload is None:
        payload = {}
    fields(payload, ("selections", "validationToken"), "reference")
    sample = reference_layout.load_sample()
    try:
        with transaction(True) as db:
            managed(db, request, house)
            current = read_layout(db, house)
            check(
                request.headers.get("If-Match") == layout_etag(current),
                "layout", "户型已在另一处更新，请核对当前图纸后重试", 409,
            )
            slots = stored_layout(db, house).get("referenceSlots", {})
            preview = reference_layout.preview(db, house, sample, current["placements"], slots)
            check("validationToken" not in payload or payload["validationToken"] == layout_etag(preview),
                  "reference", "台账或网关映射已更新，请重新预览参考户型", 409)
            resolved = reference_layout.resolve(preview, payload.get("selections", {}))
            entries = reference_layout.sample_items(sample)
            plan = sample["layout"]
            del plan["referenceItems"]
            room_ids = reference_layout.prepare_rooms(plan, current)
            store_rooms(db, house, plan["rooms"])
            reference_layout.place_items(db, house, plan, entries, room_ids, resolved)
            data = write_layout(db, house, plan, replace_reference_slots=True)
            response.headers["ETag"] = layout_etag(data)
            return data
    except sqlite3.DatabaseError as error:
        raise Problem("database", "导入参考户型失败，本次变更已回滚", 503) from error


def store_rooms(db, house, rooms):
    check(isinstance(rooms, list), "rooms", "房间列表无效")
    ids = set()
    for room in rooms:
        fields(room, ("roomId", "name"), "rooms")
        key = identifier(room.get("roomId"), "roomId")
        check(key not in ids, "roomId", "重复房间")
        ids.add(key)
        db.execute(
            "INSERT INTO rooms VALUES (?,?,?) ON CONFLICT(houseId,roomId) DO UPDATE SET name=excluded.name",
            (house, key, string(room.get("name"), "name")),
        )
        if room["name"] == "客厅":
            db.execute("INSERT OR IGNORE INTO living_rooms VALUES (?,?)", (house, key))


def write_layout(db, house, payload, replace_reference_slots=False):
    store_rooms(db, house, payload.get("rooms", []))
    from backend.models.layout import geometry

    data = geometry(db, house, payload)
    if replace_reference_slots:
        slots = payload.get("referenceSlots", {})
        reference_layout.validate_slots(db, house, slots)
    else:
        slots = stored_layout(db, house).get("referenceSlots", {})
    if slots:
        data["referenceSlots"] = slots
    db.execute(
        "INSERT OR REPLACE INTO layouts VALUES (?,?)",
        (house, json.dumps(data, ensure_ascii=False)),
    )
    return read_layout(db, house)


@router.get("/houses/{house}/layout/export")
def export_layout(house: str, request: Request):
    from backend.services.ledger import export_file

    with transaction() as db:
        managed(db, request, house)
        data = read_layout(db, house)
        ledger = export_file(db, house)
        return {
            "format": "house-layout",
            "version": 1,
            "layout": data,
            "ledger": ledger,
        }


@router.post("/houses/{house}/layout/import")
def import_layout(house: str, payload: dict, request: Request):
    from backend.services.ledger import import_file

    fields(payload, ("format", "version", "layout", "ledger"), "file")
    check(
        payload.get("format") == "house-layout" and payload.get("version") == 1,
        "file",
        "布局格式无效",
    )
    data = payload.get("layout")
    fields(data, LAYOUT_FIELDS, "layout")
    for group in ("rooms", "placements", "walls", "openings"):
        check(isinstance(data.get(group), list), group, "完整布局缺少列表")
    with transaction(True) as db:
        managed(db, request, house)
        target = read_layout(db, house)
        existing_item = db.execute(
            "SELECT 1 FROM furniture WHERE houseId=? AND removedAt IS NULL", (house,)
        ).fetchone()
        check(
            not target["walls"] and not target["openings"] and not existing_item,
            "houseId",
            "请在空白目标屋导入布局",
            409,
        )
        write_layout(db, house, {"rooms": data.get("rooms", [])})
        import_file(db, house, payload.get("ledger"))
        return write_layout(db, house, data, replace_reference_slots=True)
