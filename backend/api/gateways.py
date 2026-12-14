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
def connect(gid: str, request: Request, payload: dict | None = None):
    authenticate(gid, request)
    with transaction(True) as db:
        epoch = new_id("connection")
        db.execute(
            """INSERT INTO gateways(id,connection,seen) VALUES (?,?,?)
            ON CONFLICT(id) DO UPDATE SET connection=excluded.connection,seen=excluded.seen,
            codeHash=NULL,expires=NULL,inventory=NULL""",
            (gid, epoch, time.time()),
        )
        if payload and payload.get("simulationHost") is True:
            db.execute("INSERT OR IGNORE INTO simulator_stations VALUES (?,?)", (gid, gid))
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
        home = db.execute("""SELECT h.name FROM bindings b JOIN houses h USING(houseId)
                             WHERE b.gatewayId=? AND b.active=1""", (gid,)).fetchone()
        result = {
            "houseName": home[0] if home else None,
            "codeActive": bool(gateway["codeHash"] and gateway["expires"]>time.time()),
            "wantInventory": gateway["inventory"] is None,
            "routes": routes,
            "rooms": {r["childId"]: r["roomName"] for r in mapped if r["roomName"] and not r["removedAt"]},
            "commands": deliver(db, gid, payload["connection"]),
        }
        if payload.get("simulationHost") is True:
            result["stations"] = [r[0] for r in db.execute(
                "SELECT gatewayId FROM simulator_stations WHERE hostId=? AND gatewayId<>?", (gid, gid))]
        targets = {r["mapping"]: r for r in db.execute("""SELECT st.*,f.name,t.icon FROM simulator_targets st
            JOIN mappings m ON st.mapping=m.id JOIN bindings b ON m.binding=b.id
            JOIN devices d ON d.houseId=b.houseId AND d.deviceId=m.deviceId
            JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId JOIN furniture_types t ON t.houseId=f.houseId AND t.typeId=f.typeId
            WHERE b.gatewayId=? AND b.active=1 AND f.removedAt IS NULL""", (gid,))}
        result["provision"] = [dict(childId=r["childId"], name=targets[r["id"]]["name"], type=targets[r["id"]]["icon"])
                               for r in mapped if r["id"] in targets and targets[r["id"]]["pending"]]
        result["snapshots"] = [r["childId"] for r in mapped if r["id"] in targets and r["verified"] != r["connection"]
                               and not r["removedAt"]]
        return result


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
                else:
                    db.execute("UPDATE simulator_targets SET pending=0 WHERE mapping=? AND pending=1", (m["id"],))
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
            "网关已绑定。请为其他房屋新建独立网关，或在应用中接入模拟电器。",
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


def simulation_host(db, house):
    # 已绑定的住宅只允许使用自己的模拟器，不能改动其他网关。
    return db.execute("""SELECT s.hostId FROM simulator_stations s JOIN gateways g ON g.id=s.hostId
        LEFT JOIN bindings b ON b.houseId=? AND b.active=1
        WHERE s.gatewayId=COALESCE(b.gatewayId,s.hostId) AND g.seen>? ORDER BY g.seen DESC LIMIT 1""",
        (house, time.time() - LEASE)).fetchone()


def new_station(db, host):
    gid = new_id("sim")
    db.execute("INSERT INTO gateways(id,connection,seen) VALUES (?, 'pending', 0)", (gid,))
    db.execute("INSERT INTO simulator_stations VALUES (?,?)", (gid, host))
    return gid


@router.post("/gateway/{gid}/spare")
def spare(gid: str, payload: dict, request: Request):
    with transaction(True) as db:
        connected(db, gid, payload, request)
        check(db.execute("SELECT 1 FROM simulator_stations WHERE gatewayId=? AND hostId=?", (gid, gid)).fetchone(),
              "gateway", "请使用本机模拟网关", 409)
        return {"id": new_station(db, gid)}


@router.get("/house/gateway")
def status(request: Request):
    with transaction() as db:
        house = session(db, request)["houseId"]
        row = db.execute(
            """SELECT b.id,g.id AS gatewayId,g.seen,g.inventory FROM bindings b JOIN gateways g
            ON g.id=b.gatewayId WHERE b.houseId=? AND b.active=1""",
            (house,),
        ).fetchone()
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
