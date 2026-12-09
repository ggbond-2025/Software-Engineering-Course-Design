import json
import secrets
import sqlite3
import time

from fastapi import APIRouter, Request

from gateway.identity import gateway_key

from backend.models import control_store as store
from backend.api.auth import account, digest, select_house, session
from backend.models.control_store import GATEWAY_LEASE as LEASE
from backend.core.database import new_id, seed_types, transaction
from backend.api.houses import audit
from backend.models.validation import Problem, check, identifier, string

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
def connect(gid: str, request: Request):
    authenticate(gid, request)
    with transaction(True) as db:
        epoch = new_id("connection")
        db.execute(
            """INSERT INTO gateways(id,connection,seen) VALUES (?,?,?)
            ON CONFLICT(id) DO UPDATE SET connection=excluded.connection,seen=excluded.seen,
            codeHash=NULL,expires=NULL,inventory=NULL""",
            (gid, epoch, time.time()),
        )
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
        return {
            "codeActive": bool(gateway["codeHash"] and gateway["expires"]>time.time()),
            "wantInventory": gateway["inventory"] is None,
            "routes": routes,
            "rooms": {r["childId"]: r["roomName"] for r in mapped if r["roomName"] and not r["removedAt"]},
            "commands": deliver(db, gid, payload["connection"]),
        }


@router.post("/gateway/{gid}/disconnect")
def disconnect(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        db.execute(
            "UPDATE gateways SET seen=0,inventory=NULL,codeHash=NULL WHERE id=?", (gid,)
        )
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
        db.execute(
            "UPDATE gateways SET inventory=? WHERE id=?", (json.dumps(children), gid)
        )
        from backend.api.devices import scan

        b = db.execute(
            "SELECT id,houseId FROM bindings WHERE gatewayId=? AND active=1", (gid,)
        ).fetchone()
        if b:
            for m in db.execute(
                "SELECT id,childId FROM mappings WHERE binding=?", (b["id"],)
            ):
                if m["childId"] not in seen:
                    db.execute(
                        "UPDATE mappings SET verified=NULL WHERE id=?", (m["id"],)
                    )
            scan(db, b["houseId"])
        return {"count": len(children)}


@router.post("/gateway/{gid}/code")
def code(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        check(
            not db.execute(
                "SELECT 1 FROM bindings WHERE gatewayId=? AND active=1", (gid,)
            ).fetchone(),
            "gateway",
            "网关已绑定",
            409,
        )
        while True:
            value = f"{secrets.randbelow(1000000):06d}"
            if not db.execute(
                "SELECT 1 FROM gateways WHERE codeHash=?", (digest(value),)
            ).fetchone():
                break
        db.execute(
            "UPDATE gateways SET codeHash=?,expires=? WHERE id=?",
            (digest(value), time.time() + 300, gid),
        )
        return {"pairingCode": value}


def consume(db, payload):
    hashed = digest(string(payload.get("pairingCode"), "pairingCode"))
    gateway = db.execute(
        """SELECT * FROM gateways WHERE codeHash=? AND expires>? AND seen>?
        AND NOT EXISTS(SELECT 1 FROM bindings WHERE gatewayId=gateways.id AND active=1)""",
        (hashed, time.time(), time.time() - LEASE),
    ).fetchone()
    check(gateway, "pairingCode", "现场码无效、过期或网关已占用", 409)
    db.execute(
        "UPDATE gateways SET codeHash=NULL,expires=NULL WHERE id=?", (gateway["id"],)
    )
    return gateway["id"]


def bind(db, house, gid):
    binding = new_id("binding")
    db.execute("INSERT INTO bindings VALUES (?,?,?,1)", (binding, house, gid))
    audit(db, house, "binding", binding, gid)
    return binding


@router.post("/houses/claim")
def claim(payload: dict, request: Request):
    with transaction(True) as db:
        user = account(db, request)["username"]
        rid = identifier(payload.get("requestId"), "requestId")
        old = db.execute(
            "SELECT houseId FROM claims WHERE username=? AND requestId=?", (user, rid)
        ).fetchone()
        if old:
            return select_house(db, request, user, old[0])
        name = string(payload.get("name"), "name")
        gid = consume(db, payload)
        house = new_id("house")
        db.execute("INSERT INTO houses VALUES (?,?)", (house, name))
        db.execute("INSERT INTO memberships VALUES (?,?,'admin')", (user, house))
        bind(db, house, gid)
        audit(db, house, "membership", user, "admin")
        db.execute("INSERT INTO claims VALUES (?,?,?)", (user, rid, house))
        seed_types(db, house)
        from backend.api.devices import scan

        db.execute("SAVEPOINT first_inventory")
        try:
            scan(db, house)
        except (sqlite3.DatabaseError, Problem):
            db.execute("ROLLBACK TO first_inventory")
            db.execute("UPDATE gateways SET inventory=NULL WHERE id=?", (gid,))
        finally:
            db.execute("RELEASE first_inventory")
        return select_house(db, request, user, house)


@router.get("/house/gateway")
def status(request: Request):
    with transaction() as db:
        house = session(db, request)["houseId"]
        row = db.execute(
            """SELECT b.id,g.id AS gatewayId,g.seen,g.inventory FROM bindings b JOIN gateways g
            ON g.id=b.gatewayId WHERE b.houseId=? AND b.active=1""",
            (house,),
        ).fetchone()
        if not row:
            return {"binding": None}
        online = row["seen"] > time.time() - LEASE
        return {
            "binding": row["id"],
            "gatewayId": row["gatewayId"],
            "online": online,
            "count": len(json.loads(row["inventory"]))
            if online and row["inventory"] is not None
            else None,
        }
