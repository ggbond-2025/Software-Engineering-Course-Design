import json
import secrets
import sqlite3
import time

from fastapi import APIRouter, Request

from backend.api.auth import account, digest, select_house, session
from backend.core.database import new_id, seed_types, transaction
from backend.models import control_store as store
from backend.models import gateway_store
from backend.models.access_store import audit
from backend.models.control_store import GATEWAY_LEASE as LEASE
from backend.models.validation import Problem, check, identifier, string
from gateway.identity import gateway_key

router = APIRouter(prefix="/api")


def authenticate(gid, request):
    check(
        secrets.compare_digest(
            request.headers.get("X-Gateway-Key", ""), gateway_key(gid)
        ),
        "gateway",
        "网关身份无效",
        403,
    )


def connected(db, gid, payload, request):
    authenticate(gid, request)
    row = store.registered_gateway(db, gid)
    check(
        row
        and row["connection"] == payload.get("connection")
        and row["seen"] > time.time() - LEASE,
        "connection",
        "连接已失效，请重新上线",
        409,
    )
    return row


@router.post("/gateway/{gid}/connect")
def connect(gid: str, request: Request, payload: dict | None = None):
    authenticate(gid, request)
    with transaction(True) as db:
        epoch = new_id("connection")
        gateway_store.connect(db, gid, epoch, time.time())
        if payload and payload.get("simulationHost") is True:
            gateway_store.register_host(db, gid)
        return {"connection": epoch}


@router.post("/gateway/{gid}/poll")
def poll(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        gateway = connected(db, gid, payload, request)
        store.record_heartbeat(db, gid, time.time())
        from backend.services.control import deliver, sample_token

        mapped = store.gateway_routes(db, gid)
        routes = [
            dict(childId=r["childId"], mapping=r["id"], binding=r["binding"], sampleToken=sample_token(r))
            for r in mapped
        ]
        home = gateway_store.bound_house(db, gid)
        result = {
            "houseName": home[0] if home else None,
            "codeActive": bool(gateway["codeHash"] and gateway["expires"]>time.time()),
            "wantInventory": gateway["inventory"] is None,
            "routes": routes,
            "rooms": {r["childId"]: r["roomName"] for r in mapped if r["roomName"] and not r["removedAt"]},
            "commands": deliver(db, gid, payload["connection"]),
        }
        if payload.get("simulationHost") is True:
            result["stations"] = [r[0] for r in gateway_store.stations(db, gid)]
        targets = {r["mapping"]: r for r in gateway_store.simulated_targets(db, gid)}
        result["provision"] = [dict(childId=r["childId"], name=targets[r["id"]]["name"], type=targets[r["id"]]["icon"])
                               for r in mapped if r["id"] in targets and targets[r["id"]]["pending"]]
        result["snapshots"] = [r["childId"] for r in mapped if r["id"] in targets and r["verified"] != r["connection"]
                               and not r["removedAt"]]
        return result


@router.post("/gateway/{gid}/disconnect")
def disconnect(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        gateway_store.disconnect(db, gid)
        return {"online": False}


@router.post("/gateway/{gid}/inventory")
def inventory(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        children = payload.get("children")
        check(isinstance(children, list), "children", "清单无效")
        seen = set()
        for child in children:
            key = identifier(child.get("childId"), "childId")
            check(key not in seen, "childId", "重复子设备")
            seen.add(key)
            for field in ("type", "name"):
                string(child.get(field), field)
        gateway_store.save_inventory(db, json.dumps(children), gid)
        from backend.api.devices import scan

        b = gateway_store.active_binding(db, gid)
        if b:
            for m in gateway_store.mappings(db, b["id"]):
                if m["childId"] not in seen:
                    gateway_store.clear_verification(db, m["id"])
                else:
                    gateway_store.confirm_target(db, m['id'])
            scan(db, b["houseId"])
        return {"count": len(children)}


@router.post("/gateway/{gid}/code")
def code(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        check(
            not gateway_store.is_bound(db, gid),
            "gateway",
            "网关已绑定。请为其他房屋新建独立网关，或在应用中接入模拟电器。",
            409,
        )
        while True:
            value = f"{secrets.randbelow(1000000):06d}"
            if not gateway_store.code_exists(db, digest(value)):
                break
        gateway_store.set_code(db, digest(value), time.time() + 300, gid)
        return {"pairingCode": value}


def consume(db, payload):
    hashed = digest(string(payload.get("pairingCode"), "pairingCode"))
    gateway = gateway_store.find_pairing(db, hashed, time.time(), time.time() - LEASE)
    check(gateway, "pairingCode", "现场码无效、过期或网关已占用", 409)
    gateway_store.consume_code(db, gateway["id"])
    return gateway["id"]


def bind(db, house, gid):
    binding = new_id("binding")
    gateway_store.bind(db, binding, house, gid)
    audit(db, house, "binding", binding, gid)
    return binding


@router.post("/houses/claim")
def claim(payload: dict, request: Request):
    with transaction(True) as db:
        user = account(db, request)["username"]
        rid = identifier(payload.get("requestId"), "requestId")
        old = gateway_store.claim(db, user, rid)
        if old:
            return select_house(db, request, user, old[0])
        name = string(payload.get("name"), "name")
        gid = consume(db, payload)
        house = new_id("house")
        gateway_store.create_house(db, house, name)
        gateway_store.make_admin(db, user, house)
        bind(db, house, gid)
        audit(db, house, "membership", user, "admin", user)
        gateway_store.save_claim(db, user, rid, house)
        seed_types(db, house)
        from backend.api.devices import scan

        gateway_store.begin_inventory(db)
        try:
            scan(db, house)
        except (sqlite3.DatabaseError, Problem):
            gateway_store.rollback_inventory(db)
            gateway_store.clear_inventory(db, gid)
        finally:
            gateway_store.release_inventory(db)
        return select_house(db, request, user, house)


def simulation_host(db, house):
    # 已绑定的住宅只允许使用自己的模拟器，不能改动其他网关。
    return gateway_store.simulation_host(db, house, time.time() - LEASE)


def new_station(db, host):
    gid = new_id("sim")
    gateway_store.create_station(db, gid)
    gateway_store.link_station(db, gid, host)
    return gid


@router.post("/gateway/{gid}/spare")
def spare(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        check(gateway_store.is_host(db, gid),
              "gateway", "请使用本机模拟网关", 409)
        return {"id": new_station(db, gid)}


@router.get("/house/gateway")
def status(request: Request):
    with transaction() as db:
        house = session(db, request)["houseId"]
        row = gateway_store.house_gateway(db, house)
        simulator = bool(simulation_host(db, house))
        if not row:
            return {"binding": None, "simulator": simulator}
        online = row["seen"] > time.time() - LEASE
        return {
            "binding": row["id"],
            "simulator": simulator,
            "gatewayId": row["gatewayId"],
            "online": online,
            "count": len(json.loads(row["inventory"]))
            if online and row["inventory"] is not None
            else None,
        }
