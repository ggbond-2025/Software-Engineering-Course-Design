from backend.models.control_store import DEVICE, ROUTE


def reset_gateways(db):
    db.execute("UPDATE gateways SET seen=0,codeHash=NULL,inventory=NULL")


def connect(db, gateway, connection, now):
    db.execute(
        """INSERT INTO gateways(id,connection,seen) VALUES (?,?,?)
        ON CONFLICT(id) DO UPDATE SET connection=excluded.connection,seen=excluded.seen,
        codeHash=NULL,expires=NULL,inventory=NULL""",
        (gateway, connection, now),
    )


def disconnect(db, gateway):
    db.execute(
        "UPDATE gateways SET seen=0,inventory=NULL,codeHash=NULL WHERE id=?", (gateway,)
    )


def save_inventory(db, data, gateway):
    db.execute("UPDATE gateways SET inventory=? WHERE id=?", (data, gateway))


def active_binding(db, gateway):
    return db.execute(
        "SELECT id,houseId FROM bindings WHERE gatewayId=? AND active=1", (gateway,)
    ).fetchone()


def mappings(db, binding):
    return db.execute("SELECT id,childId FROM mappings WHERE binding=?", (binding,))


def clear_verification(db, mapping):
    db.execute("UPDATE mappings SET verified=NULL WHERE id=?", (mapping,))


def is_bound(db, gateway):
    return db.execute(
        "SELECT 1 FROM bindings WHERE gatewayId=? AND active=1", (gateway,)
    ).fetchone()


def code_exists(db, code_hash):
    return db.execute(
        "SELECT 1 FROM gateways WHERE codeHash=?", (code_hash,)
    ).fetchone()


def set_code(db, code_hash, expires, gateway):
    db.execute(
        "UPDATE gateways SET codeHash=?,expires=? WHERE id=?",
        (code_hash, expires, gateway),
    )


def find_pairing(db, code_hash, now, cutoff):
    return db.execute(
        """SELECT * FROM gateways WHERE codeHash=? AND expires>? AND seen>?
        AND NOT EXISTS(SELECT 1 FROM bindings WHERE gatewayId=gateways.id AND active=1)""",
        (code_hash, now, cutoff),
    ).fetchone()


def consume_code(db, gateway):
    db.execute("UPDATE gateways SET codeHash=NULL,expires=NULL WHERE id=?", (gateway,))


def bind(db, binding, house, gateway):
    db.execute("INSERT INTO bindings VALUES (?,?,?,1)", (binding, house, gateway))


def claim(db, user, request_id):
    return db.execute(
        "SELECT houseId FROM claims WHERE username=? AND requestId=?",
        (user, request_id),
    ).fetchone()


def create_house(db, house, name):
    db.execute("INSERT INTO houses VALUES (?,?)", (house, name))


def make_admin(db, user, house):
    db.execute("INSERT INTO memberships VALUES (?,?,'admin')", (user, house))


def save_claim(db, user, request_id, house):
    db.execute("INSERT INTO claims VALUES (?,?,?)", (user, request_id, house))


def begin_inventory(db):
    db.execute("SAVEPOINT first_inventory")


def rollback_inventory(db):
    db.execute("ROLLBACK TO first_inventory")


def clear_inventory(db, gateway):
    db.execute("UPDATE gateways SET inventory=NULL WHERE id=?", (gateway,))


def release_inventory(db):
    db.execute("RELEASE first_inventory")


def house_gateway(db, house):
    return db.execute(
        """SELECT b.id,g.id AS gatewayId,g.seen,g.inventory FROM bindings b JOIN gateways g
        ON g.id=b.gatewayId WHERE b.houseId=? AND b.active=1""",
        (house,),
    ).fetchone()


def binding(db, house):
    return db.execute(
        """SELECT b.*,g.inventory,g.seen FROM bindings b JOIN gateways g ON g.id=b.gatewayId
        WHERE b.houseId=? AND b.active=1""",
        (house,),
    ).fetchone()


def templates(db, house, icon):
    return db.execute(
        "SELECT typeId FROM furniture_types WHERE houseId=? AND kind='device' AND icon=? AND typeId NOT IN (SELECT typeId FROM retired_types WHERE houseId=?)",
        (house, icon, house),
    )


def available_devices(db, house, icon, binding):
    return db.execute(
        DEVICE
        + """ WHERE d.houseId=? AND f.removedAt IS NULL AND t.icon=? AND NOT EXISTS
        (SELECT 1 FROM mappings m WHERE m.binding=? AND m.deviceId=d.deviceId)""",
        (house, icon, binding),
    )


def map_device(db, mapping, binding, child, device):
    db.execute(
        "INSERT INTO mappings(id,binding,childId,deviceId) VALUES (?,?,?,?)",
        (mapping, binding, child, device),
    )


def linked_device(db, house, binding, child):
    return db.execute(
        """SELECT m.id AS mapping,m.deviceId,f.name AS itemName
        FROM mappings m JOIN devices d ON d.houseId=? AND d.deviceId=m.deviceId
        JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
        WHERE m.binding=? AND m.childId=?""",
        (house, binding, child),
    ).fetchone()


def deleted(db, house, gateway, child):
    return db.execute(
        "SELECT 1 FROM deleted_children WHERE houseId=? AND gatewayId=? AND childId=?",
        (house, gateway, child),
    ).fetchone()


def routes(db, binding):
    return db.execute(ROUTE + " AND b.id=?", (binding,))


def mapped(db, binding, child):
    return db.execute(
        "SELECT 1 FROM mappings WHERE binding=? AND childId=?", (binding, child)
    ).fetchone()


def restore_child(db, house, gateway, child):
    db.execute(
        "DELETE FROM deleted_children WHERE houseId=? AND gatewayId=? AND childId=?",
        (house, gateway, child),
    )


def mapping(db, binding, child):
    return db.execute(
        "SELECT id FROM mappings WHERE binding=? AND childId=?", (binding, child)
    ).fetchone()


def unmap(db, mapping):
    db.execute("DELETE FROM mappings WHERE id=?", (mapping,))


def device(db, house, item):
    return db.execute(
        "SELECT deviceId FROM devices WHERE houseId=? AND itemId=?", (house, item)
    ).fetchone()


def remember_deleted(db, house, gateway, child):
    db.execute(
        "INSERT OR IGNORE INTO deleted_children VALUES (?,?,?)", (house, gateway, child)
    )


def deactivate(db, binding):
    db.execute("UPDATE bindings SET active=0 WHERE id=?", (binding,))


def deny_pending(db, binding):
    db.execute(
        "UPDATE commands SET status='denied' WHERE binding=? AND status='pending'",
        (binding,),
    )


def pending_target(db, mapping):
    return db.execute(
        "SELECT 1 FROM simulator_targets WHERE mapping=? AND pending=1",
        (mapping,),
    ).fetchone()


def track_target(db, mapping, pending):
    return db.execute(
        "INSERT OR IGNORE INTO simulator_targets VALUES (?,?)",
        (mapping, pending),
    )


def register_host(db, gid):
    return db.execute(
        "INSERT OR IGNORE INTO simulator_stations VALUES (?,?)",
        (gid, gid),
    )


def bound_house(db, gid):
    return db.execute(
        """SELECT h.name FROM bindings b JOIN houses h USING(houseId)
        WHERE b.gatewayId=? AND b.active=1""",
        (gid,),
    ).fetchone()


def stations(db, gid):
    return db.execute(
        "SELECT gatewayId FROM simulator_stations WHERE hostId=? AND gatewayId<>?",
        (gid, gid),
    )


def simulated_targets(db, gid):
    return db.execute(
        """SELECT st.*,f.name,t.icon FROM simulator_targets st
        JOIN mappings m ON st.mapping=m.id JOIN bindings b ON m.binding=b.id
        JOIN devices d ON d.houseId=b.houseId AND d.deviceId=m.deviceId
        JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId JOIN furniture_types t ON t.houseId=f.houseId AND t.typeId=f.typeId
        WHERE b.gatewayId=? AND b.active=1 AND f.removedAt IS NULL""",
        (gid,),
    )


def confirm_target(db, mapping):
    return db.execute(
        "UPDATE simulator_targets SET pending=0 WHERE mapping=? AND pending=1",
        (mapping,),
    )


def simulation_host(db, house, since):
    return db.execute(
        """SELECT s.hostId FROM simulator_stations s JOIN gateways g ON g.id=s.hostId
        LEFT JOIN bindings b ON b.houseId=? AND b.active=1
        WHERE s.gatewayId=COALESCE(b.gatewayId,s.hostId) AND g.seen>? ORDER BY g.seen DESC LIMIT 1""",
        (house, since),
    ).fetchone()


def create_station(db, gid):
    return db.execute(
        "INSERT INTO gateways(id,connection,seen) VALUES (?, 'pending', 0)",
        (gid,),
    )


def link_station(db, gid, host):
    return db.execute(
        "INSERT INTO simulator_stations VALUES (?,?)",
        (gid, host),
    )


def is_host(db, gid):
    return db.execute(
        "SELECT 1 FROM simulator_stations WHERE gatewayId=? AND hostId=?",
        (gid, gid),
    ).fetchone()
