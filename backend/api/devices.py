import json
import time

from fastapi import APIRouter, Request, Response

from backend.services import assistant, control, strategy, journal
from backend.models import control_store as store
from backend.api.auth import session
from backend.services.control import allowed, device_row, listed, ready
from backend.models.control_store import DEVICE, ROUTE, route
from backend.core.database import new_id, transaction
from backend.api.gateways import LEASE, bind, connected, consume, new_station, simulation_host
from backend.api.houses import audit
from backend.services.ledger import insert_item
from backend.models.validation import CATALOG, check, identifier

router = APIRouter(prefix="/api")


def binding(db, house):
    return db.execute(
        """SELECT b.*,g.inventory,g.seen FROM bindings b JOIN gateways g ON g.id=b.gatewayId
        WHERE b.houseId=? AND b.active=1""",
        (house,),
    ).fetchone()


def view(db, house, user):
    result = []
    for row in store.visible_device_rows(db, house):
        caps = allowed(db, row, user)
        if not caps:
            continue
        r = route(db, house, row["deviceId"])
        last = store.last_state(db, house, row["deviceId"])
        result.append(
            dict(
                deviceId=row["deviceId"],
                itemId=row["itemId"],
                name=row["name"],
                note=row["note"],
                icon=row["icon"],
                roomId=row["roomId"],
                placed=bool(row["placed"]),
                enabled=bool(row["enabled"]),
                mapping=r["id"] if r else None,
                childId=r["childId"] if r else None,
                ready=ready(r),
                online=bool(listed(r)),
                capabilities=caps,
                confirmedAt=last["at"] if last else None,
                values={k: v for k, v in json.loads(last["state"]).items() if k in caps}
                if last
                else None,
            )
        )
    return result


@router.get("/devices")
def devices(request: Request):
    with transaction() as db:
        info = session(db, request)
        return view(db, info["houseId"], info["username"])


@router.get("/devices/{device}/state-logs")
def history(device: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        house = info["houseId"]
        caps = allowed(db, device_row(db, house, device), info["username"])
        check(caps, "role", "无权查看设备历史", 403)
        return [
            dict(
                at=r["at"],
                source=r["source"],
                values={k: v for k, v in json.loads(r["state"]).items() if k in caps},
            )
            for r in store.state_history(db, house, device)
        ]


@router.post("/devices/{device}/commands")
def command(device: str, payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request)
        return strategy.single(
            db, info["houseId"], info["username"], device, payload.get("values"),
            request_id=identifier(payload.get("requestId"), "requestId"),
            retry=payload.get("retry") is True,
        )


@router.get("/devices/{device}/commands/{rid}")
def receipt(device: str, rid: str, request: Request):
    with transaction() as db:
        info = session(db, request)
        cmd = store.request_command(db, info["houseId"], info["username"], rid)
        check(cmd and cmd["deviceId"] == device, "requestId", "找不到原请求", 404)
        caps = allowed(db, device_row(db, info["houseId"], device), info["username"])
        check(
            set(json.loads(cmd["data"])) <= caps.keys(), "role", "操作权限已撤回", 403
        )
        return {"status": cmd["status"], "id": cmd["id"]}


@router.post("/gateway/{gid}/report")
def report(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        result = control.accept_report(db, gid, payload)
        if payload.get("source") == "receipt":
            assistant.settle(db, payload.get("commandId"))
        return result


def candidates(db, b, child):
    types = [
        r[0]
        for r in db.execute(
            "SELECT typeId FROM furniture_types WHERE houseId=? AND kind='device' AND icon=? AND typeId NOT IN (SELECT typeId FROM retired_types WHERE houseId=?)",
            (b["houseId"], child["type"], b["houseId"]),
        )
    ]
    rows = db.execute(
        DEVICE
        + """ WHERE d.houseId=? AND f.removedAt IS NULL AND t.icon=? AND NOT EXISTS
        (SELECT 1 FROM mappings m WHERE m.binding=? AND m.deviceId=d.deviceId)""",
        (b["houseId"], child["type"], b["id"]),
    )
    return types, [
        dict(deviceId=r["deviceId"], name=r["name"], note=r["note"], roomId=r["roomId"]) for r in rows
    ]


def attach(db, b, child, device, type_id):
    if not device:
        device = new_id("d")
        insert_item(
            db,
            b["houseId"],
            type_id,
            new_id("i"),
            device,
            dict(
                name=child["name"],
                roomId=None,
                x=0,
                y=0,
                angle=0,
                placed=False,
                enabled=True,
            ),
        )
    key = new_id("map")
    db.execute(
        "INSERT INTO mappings(id,binding,childId,deviceId) VALUES (?,?,?,?)",
        (key, b["id"], child["childId"], device),
    )
    audit(db, b["houseId"], "mapping", key, device)
    return device


def scan(db, house, *, register=True):
    b = binding(db, house)
    if not b or b["inventory"] is None or b["seen"] <= time.time() - LEASE:
        return {"pending": [], "children": [], "binding": b["id"] if b else None, "synced": False}
    pending = []
    children = []
    for c in json.loads(b["inventory"]):
        args = (b["id"], c["childId"])
        linked = db.execute(
            """SELECT m.id AS mapping,m.deviceId,f.name AS itemName
               FROM mappings m JOIN devices d ON d.houseId=? AND d.deviceId=m.deviceId
               JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
               WHERE m.binding=? AND m.childId=?""",
            (house, *args),
        ).fetchone()
        if linked:
            children.append(dict(c, **dict(linked)))
            continue
        removed = db.execute(
            "SELECT 1 FROM deleted_children WHERE houseId=? AND gatewayId=? AND childId=?",
            (house, b["gatewayId"], c["childId"]),
        ).fetchone()
        types, items = candidates(db, b, c)
        if register and not removed and len(types) == 1 and not items:
            device = attach(db, b, c, None, types[0])
            linked = route(db, house, device)
            children.append(dict(c, mapping=linked["id"], deviceId=device, itemName=c["name"]))
            continue
        entry = dict(
            c,
            removed=bool(removed),
            types=types,
            candidates=items,
            reassign=[
                dict(deviceId=r["deviceId"], mapping=r["id"])
                for r in db.execute(ROUTE + " AND b.id=?", (b["id"],))
                if device_row(db, house, r["deviceId"])["icon"] == c["type"]
            ],
        )
        pending.append(entry)
        children.append(entry)
    return {"pending": pending, "children": children, "binding": b["id"], "synced": True}


@router.get("/house/gateway/pending")
def pending_devices(request: Request):
    with transaction() as db:
        return scan(db, session(db, request, True)["houseId"], register=False)


@router.post("/house/gateway/sync")
def sync(request: Request):
    with transaction(True) as db:
        return scan(db, session(db, request, True)["houseId"])


@router.post("/house/gateway/simulate")
def simulate(payload: dict, request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        house = info["houseId"]
        replace = payload.get("replaceOffline", [])
        check(isinstance(replace, list) and all(isinstance(key, str) for key in replace), "mapping", "请选择要替换的离线设备")
        host = simulation_host(db, house)
        check(host, "gateway", "本屋没有可用的模拟网关，请用 start.cmd 启动后重试", 409)
        b = binding(db, house)
        if not b:
            bind(db, house, new_station(db, host[0]))
            b = binding(db, house)
        else:
            check(b["seen"] > time.time() - LEASE and b["inventory"] is not None,
                  "gateway", "网关正在连接，请稍后再试", 409)
        available = {item["id"]: set(item["keys"]) for item in CATALOG if item["keys"]}
        online = {child["childId"] for child in json.loads(b["inventory"] or "[]")}
        added = replaced = skipped = 0
        for row in store.visible_device_rows(db, house).fetchall():
            if not row["placed"] or not row["enabled"]:
                continue
            device = row["deviceId"]
            if row["icon"] not in available or not set(store.capabilities(db, row)) <= available[row["icon"]]:
                skipped += 1
                continue
            mapped = route(db, house, device)
            if mapped and mapped["childId"] not in online:
                if db.execute("SELECT 1 FROM simulator_targets WHERE mapping=? AND pending=1", (mapped["id"],)).fetchone():
                    continue
                if mapped["id"] not in replace:
                    skipped += 1
                    continue
                # 仅替换本屋已明确离线的映射。旧指令不能转发到新设备。
                db.execute("DELETE FROM mappings WHERE id=?", (mapped["id"],))
                audit(db, house, "mapping", mapped["id"], None)
                replaced += 1
                mapped = None
            if not mapped:
                attach(db, b, {"childId": new_id("sim-device")}, device, None)
                added += 1
            key = mapped["id"] if mapped else route(db, house, device)["id"]
            db.execute("INSERT OR IGNORE INTO simulator_targets VALUES (?,?)", (key, int(not mapped)))
        message = f"接入模拟电器：新增 {added} 台，其中替换离线关联 {replaced} 台，跳过 {skipped} 台"
        journal.record(db, house, info["username"], "management", message)
        return {"added": added, "skipped": skipped, "replaced": replaced, "gatewayId": b["gatewayId"]}


@router.post("/house/gateway/map")
def identify(payload: dict, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        b = binding(db, house)
        check(b and b["seen"] > time.time() - LEASE, "gateway", "网关离线或已解绑", 409)
        check(payload.get("binding", b["id"]) == b["id"], "gateway", "网关已变更，请重新选择", 409)
        child = next(
            (
                c
                for c in json.loads(b["inventory"] or "[]")
                if c["childId"] == payload.get("childId")
            ),
            None,
        )
        check(child, "childId", "当前清单找不到此电器", 409)
        key = (house, b["gatewayId"], child["childId"])
        removed = db.execute(
            "SELECT 1 FROM deleted_children WHERE houseId=? AND gatewayId=? AND childId=?",
            key,
        ).fetchone()
        types, items = candidates(db, b, child)
        dev = payload.get("deviceId")
        type_id = payload.get("typeId") or (types[0] if len(types) == 1 else None)
        check(
            not removed or payload.get("rejoin") is True and not dev,
            "childId",
            "须明确重接并分配新编号",
            409,
        )
        check(
            dev in [i["deviceId"] for i in items] if dev else type_id in types,
            "deviceId",
            "请指认可用台账或模板",
            409,
        )
        check(
            not db.execute(
                "SELECT 1 FROM mappings WHERE binding=? AND childId=?",
                (b["id"], child["childId"]),
            ).fetchone(),
            "childId",
            "已指认",
            409,
        )
        db.execute(
            "DELETE FROM deleted_children WHERE houseId=? AND gatewayId=? AND childId=?",
            key,
        )
        device = attach(db, b, child, dev, type_id)
        journal.record(db, house, session(db, request)['username'], 'management', '指认设备', device=device)
        return {'deviceId': device}


@router.post("/house/gateway/remap")
def remap(payload: dict, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        dev = identifier(payload.get("deviceId"), "deviceId")
        old = route(db, house, dev)
        b = binding(db, house)
        check(
            b and old and old["id"] == payload.get("previousMapping")
            and payload.get("binding", b["id"]) == b["id"],
            "mapping",
            "原映射已变更",
            409,
        )
        child = next(
            (
                c
                for c in json.loads(b["inventory"] or "[]")
                if c["childId"] == payload.get("childId")
            ),
            None,
        )
        check(
            b["seen"] > time.time() - LEASE
            and child
            and child["childId"] != old["childId"],
            "childId",
            "请选择清单中的另一台电器",
            409,
        )
        check(
            device_row(db, house, dev)["icon"] == child["type"],
            "type",
            "设备类型不匹配",
        )
        check(
            not db.execute(
                "SELECT 1 FROM deleted_children WHERE houseId=? AND gatewayId=? AND childId=?",
                (house, b["gatewayId"], child["childId"]),
            ).fetchone(),
            "childId",
            "该目标已被明确删除",
            409,
        )
        target = db.execute(
            "SELECT id FROM mappings WHERE binding=? AND childId=?",
            (b["id"], child["childId"]),
        ).fetchone()
        if target or "targetMapping" in payload:
            check(
                payload.get("targetMapping") == (target[0] if target else None),
                "mapping",
                "目标映射已变更，请重新选择",
                409,
            )
        if target:
            db.execute("DELETE FROM mappings WHERE id=?", (target[0],))
            audit(db, house, "mapping", target[0], None)
        db.execute("DELETE FROM mappings WHERE id=?", (old["id"],))
        audit(db, house, "mapping", old["id"], None)
        attach(db, b, child, dev, None)
        journal.record(db, house, session(db, request)['username'], 'management', '重新指认设备', device=dev)
        return {"deviceId": dev}


def forget(db, house, item):
    row = db.execute(
        "SELECT deviceId FROM devices WHERE houseId=? AND itemId=?", (house, item)
    ).fetchone()
    if row:
        audit(db, house, "removed-device", item, row[0])
        r = route(db, house, row[0])
        if r:
            db.execute(
                "INSERT OR IGNORE INTO deleted_children VALUES (?,?,?)",
                (house, r["gatewayId"], r["childId"]),
            )
            db.execute("DELETE FROM mappings WHERE id=?", (r["id"],))
            audit(db, house, "mapping", r["id"], None)


def detach(db, house):
    b = binding(db, house)
    if b:
        db.execute("UPDATE bindings SET active=0 WHERE id=?", (b["id"],))
        db.execute(
            "UPDATE commands SET status='denied' WHERE binding=? AND status='pending'",
            (b["id"],),
        )
        audit(db, house, "binding", b["id"], None)


@router.delete("/house/gateway")
def unbind(request: Request):
    with transaction(True) as db:
        info = session(db, request, True)
        detach(db, info['houseId'])
        journal.record(db, info['houseId'], info['username'], 'management', '解绑网关')
    return Response(status_code=204)


@router.post("/house/gateway/replace")
def replace(payload: dict, request: Request):
    with transaction(True) as db:
        house = session(db, request, True)["houseId"]
        gid = consume(db, payload)
        detach(db, house)
        bind(db, house, gid)
        journal.record(db, house, session(db, request)['username'], 'management', '绑定替换网关')
        return scan(db, house)
