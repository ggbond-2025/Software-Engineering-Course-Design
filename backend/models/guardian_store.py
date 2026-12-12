def configuration(db, house):
    return db.execute(
        "SELECT data FROM guard_config WHERE houseId=?", (house,)
    ).fetchone()


def save_configuration(db, house, data):
    db.execute("INSERT OR REPLACE INTO guard_config VALUES (?,?)", (house, data))


def members(db, house):
    return db.execute(
        """SELECT m.username,COALESCE((
            SELECT MAX(a.seq) FROM access_changes a WHERE a.houseId=m.houseId
            AND a.kind='membership' AND a.target=m.username AND a.value='null'
        ),0) AS incarnation,p.status, p.incarnation AS observed
        FROM memberships m LEFT JOIN member_presence p USING(houseId,username)
        WHERE m.houseId=? ORDER BY m.username""",
        (house,),
    )


def membership_version(db, house):
    return db.execute(
        "SELECT MAX(seq) FROM access_changes WHERE houseId=? AND kind='membership'",
        (house,),
    ).fetchone()


def confirmation(db, house):
    return db.execute(
        "SELECT * FROM departure_confirmations WHERE houseId=?", (house,)
    ).fetchone()


def save_presence(db, house, user, version, status):
    db.execute(
        "INSERT OR REPLACE INTO member_presence VALUES (?,?,?,?)",
        (house, user, version, status),
    )


def clear_confirmation(db, house):
    db.execute("DELETE FROM departure_confirmations WHERE houseId=?", (house,))


def start_confirmation(db, house, token, user, version):
    db.execute(
        "INSERT OR REPLACE INTO departure_confirmations VALUES (?,?,?,?,'pending')",
        (house, token, user, version),
    )


def pending_event(db, house, device, kind):
    return db.execute(
        """SELECT id FROM guard_events WHERE houseId=? AND deviceId=? AND kind=? AND solvedAt IS NULL
        ORDER BY at DESC LIMIT 1""",
        (house, device, kind),
    ).fetchone()


def update_event(db, reason, confirmed, inspection, event):
    db.execute(
        """UPDATE guard_events SET reason=?,confirmedAt=?,inspectionId=COALESCE(?,inspectionId)
        WHERE id=?""",
        (reason, confirmed, inspection, event),
    )


def create_event(db, event, house, device, kind, reason, now, confirmed, inspection):
    db.execute(
        """INSERT INTO guard_events(id,houseId,deviceId,kind,reason,at,confirmedAt,inspectionId)
        VALUES (?,?,?,?,?,?,?,?)""",
        (event, house, device, kind, reason, now, confirmed, inspection),
    )


def update_confirmation(db, status, house):
    db.execute(
        "UPDATE departure_confirmations SET status=? WHERE houseId=?", (status, house)
    )


def inspect(db, inspection, house, user, now):
    db.execute(
        "INSERT INTO guard_inspections VALUES (?,?,?,?)", (inspection, house, user, now)
    )


def event(db, event, house):
    return db.execute(
        "SELECT * FROM guard_events WHERE id=? AND houseId=?", (event, house)
    ).fetchone()


def link_command(db, command, event):
    db.execute("UPDATE guard_events SET commandId=? WHERE id=?", (command, event))


def unresolved(db, house):
    return db.execute(
        """SELECT * FROM guard_events WHERE houseId=? AND solvedAt IS NULL
        AND commandId IS NOT NULL""",
        (house,),
    ).fetchall()


def solve(db, now, event):
    db.execute("UPDATE guard_events SET solvedAt=? WHERE id=?", (now, event))


def save_settings(db, house, user, data):
    db.execute(
        "INSERT OR REPLACE INTO guard_reminder_settings VALUES (?,?,?)",
        (house, user, data),
    )


def save_reminder(db, house, user, event, until_time, ignored):
    db.execute(
        "INSERT OR REPLACE INTO guard_reminders VALUES (?,?,?,?,?)",
        (house, user, event, until_time, ignored),
    )


def settings(db, house, user):
    return db.execute(
        "SELECT data FROM guard_reminder_settings WHERE houseId=? AND username=?",
        (house, user),
    ).fetchone()


def events(db, user, house):
    return db.execute(
        """SELECT e.*,c.status AS commandStatus,p.ignored,p.snoozedUntil,r.name AS room
        FROM guard_events e LEFT JOIN commands c ON c.id=e.commandId
        LEFT JOIN guard_reminders p ON p.houseId=e.houseId AND p.eventId=e.id AND p.username=?
        LEFT JOIN devices d ON d.houseId=e.houseId AND d.deviceId=e.deviceId
        LEFT JOIN furniture f ON f.houseId=d.houseId AND f.itemId=d.itemId
        LEFT JOIN rooms r ON r.houseId=f.houseId AND r.roomId=f.roomId
        WHERE e.houseId=? ORDER BY e.at DESC LIMIT 100""",
        (user, house),
    )


def last_inspection(db, house):
    return db.execute(
        "SELECT id,at,username FROM guard_inspections WHERE houseId=? ORDER BY at DESC LIMIT 1",
        (house,),
    ).fetchone()


def configured_houses(db):
    return db.execute("SELECT houseId FROM guard_config").fetchall()


def recent_faults(db, since, now):
    return db.execute(
        """SELECT id,houseId,deviceId,status,'command' AS kind FROM commands
        WHERE created>? AND status IN ('failed','mismatch','timeout')
        UNION ALL
        SELECT a.id,r.houseId,a.deviceId,a.status,'scene' AS kind FROM scene_actions a JOIN scene_runs r ON r.id=a.runId
        WHERE a.due<=? AND a.due>? AND a.status IN ('failed','mismatch','denied','timeout')""",
        (since, now, since),
    ).fetchall()


def observe(db, event, status):
    return db.execute(
        "INSERT OR IGNORE INTO guard_observed VALUES (?,?)", (event, status)
    )
