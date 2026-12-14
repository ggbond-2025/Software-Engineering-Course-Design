import json
import time

from fastapi import APIRouter, Request, Response

from backend.api.auth import session
from backend.api.gateways import LEASE, bind, connected, consume, new_station, simulation_host
from backend.core.database import new_id, transaction
from backend.models import control_store as store
from backend.models import gateway_store
from backend.models.access_store import audit
from backend.models.control_store import route
from backend.models.ledger_store import insert_item
from backend.models.validation import CATALOG, check, identifier
from backend.services import access, assistant, control, strategy, journal
from backend.services.control import allowed, device_row, listed, ready

router = APIRouter(prefix="/api")


def binding(db, house):
    return gateway_store.binding(db, house)


def view(db, house, user):
    result = []
    for row in store.visible_device_rows(db, house):
        caps = allowed(db, row, user)
        if not caps:
            continue
        r = route(db, house, row["deviceId"])
        last = store.last_state(db, house, row["deviceId"])
        verified = ready(r)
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
                ready=verified,
                processing=bool(verified and store.pending_command(db, house, row["deviceId"], r)),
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
        return access.state_history(db, session(db, request), device)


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
        return control.command_result(cmd)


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
        for r in gateway_store.templates(db, b["houseId"], child["type"])
    ]
    rows = gateway_store.available_devices(db, b["houseId"], child["type"], b["id"])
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
    gateway_store.map_device(db, key, b["id"], child["childId"], device)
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
        linked = gateway_store.linked_device(db, house, *args)
        if linked:
            children.append(dict(c, **dict(linked)))
            continue
        removed = gateway_store.deleted(db, house, b["gatewayId"], c["childId"])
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
                for r in gateway_store.routes(db, b["id"])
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
                if gateway_store.pending_target(db, mapped['id']):
                    continue
                if mapped["id"] not in replace:
                    skipped += 1
                    continue
                # 仅替换本屋已明确离线的映射。旧指令不能转发到新设备。
                gateway_store.unmap(db, mapped["id"])
                audit(db, house, "mapping", mapped["id"], None)
                replaced += 1
                mapped = None
            if not mapped:
                attach(db, b, {"childId": new_id("sim-device")}, device, None)
                added += 1
            key = mapped["id"] if mapped else route(db, house, device)["id"]
            gateway_store.track_target(db, key, int(not mapped))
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
        removed = gateway_store.deleted(db, *key)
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
            not gateway_store.mapped(db, b["id"], child["childId"]),
            "childId",
            "已指认",
            409,
        )
        gateway_store.restore_child(db, *key)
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
            not gateway_store.deleted(db, house, b["gatewayId"], child["childId"]),
            "childId",
            "该目标已被明确删除",
            409,
        )
        target = gateway_store.mapping(db, b["id"], child["childId"])
        if target or "targetMapping" in payload:
            check(
                payload.get("targetMapping") == (target[0] if target else None),
                "mapping",
                "目标映射已变更，请重新选择",
                409,
            )
        if target:
            gateway_store.unmap(db, target[0])
            audit(db, house, "mapping", target[0], None)
        gateway_store.unmap(db, old["id"])
        audit(db, house, "mapping", old["id"], None)
        attach(db, b, child, dev, None)
        journal.record(db, house, session(db, request)['username'], 'management', '重新指认设备', device=dev)
        return {"deviceId": dev}


def forget(db, house, item):
    row = gateway_store.device(db, house, item)
    if row:
        audit(db, house, "removed-device", item, row[0])
        r = route(db, house, row[0])
        if r:
            gateway_store.remember_deleted(db, house, r["gatewayId"], r["childId"])
            gateway_store.unmap(db, r["id"])
            audit(db, house, "mapping", r["id"], None)


def detach(db, house):
    b = binding(db, house)
    if b:
        gateway_store.deactivate(db, b["id"])
        gateway_store.deny_pending(db, b["id"])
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
