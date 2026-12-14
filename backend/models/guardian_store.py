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


def pending_event(db, house, device, kind, inspection):
    return db.execute(
        """SELECT id FROM guard_events WHERE houseId=? AND deviceId=? AND kind=? AND solvedAt IS NULL
        AND (? IS NULL OR inspectionId IS NULL OR inspectionId=?)
        ORDER BY at DESC LIMIT 1""", (house, device, kind, inspection, inspection),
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


def end_trip(db, now, trip):
    return db.execute(
        'UPDATE guard_trips SET ended=? WHERE id=?',
        (now, trip),
    )


def resolve_unlinked(db, now, house, device, kind):
    return db.execute(
        """UPDATE guard_events SET solvedAt=? WHERE houseId=? AND deviceId=? AND kind=?
        AND commandId IS NULL AND solvedAt IS NULL""",
        (now, house, device, kind),
    )


def start_trip(db, token, expected):
    return db.execute(
        'INSERT INTO guard_trips VALUES (?,?,NULL)',
        (token, expected),
    )


def departures(db, house, user, since):
    return db.execute(
        """SELECT at FROM household_events WHERE houseId=? AND username=? AND category='guard'
        AND detail='标记离家' AND at>=? ORDER BY at DESC LIMIT 100""",
        (house, user, since),
    )


def kept_devices(db, trip):
    return db.execute(
        "SELECT target FROM guard_choices WHERE inspectionId=? AND kind='device'",
        (trip,),
    )


def running_event(db, token, target):
    return db.execute(
        """SELECT * FROM guard_events WHERE inspectionId=? AND deviceId=? AND kind='running'
        AND solvedAt IS NULL""",
        (token, target),
    ).fetchone()


def keep(db, token, kind, target, user):
    return db.execute(
        'INSERT OR IGNORE INTO guard_choices VALUES (?,?,?,?)',
        (token, kind, target, user),
    )


def unkeep(db, token, kind, target):
    return db.execute(
        'DELETE FROM guard_choices WHERE inspectionId=? AND kind=? AND target=?',
        (token, kind, target),
    )


def trip_command(db, trip, command):
    return db.execute(
        'SELECT 1 FROM guard_events WHERE inspectionId=? AND commandId=?',
        (trip, command),
    ).fetchone()


def active_trip(db, house):
    return db.execute(
        '''SELECT t.*,i.at FROM guard_trips t JOIN guard_inspections i USING(id)
        WHERE i.houseId=? AND t.ended IS NULL ORDER BY i.at DESC LIMIT 1''',
        (house,),
    ).fetchone()


def retained(db, trip, kind, target):
    return db.execute(
        '''SELECT 1 FROM guard_choices WHERE inspectionId=? AND kind=? AND target=?''',
        (trip, kind, target),
    ).fetchone()


def reservation(db, house, device, now):
    return db.execute(
        '''SELECT * FROM household_plans WHERE houseId=? AND kind='reserve' AND target=?
        AND start<=? AND end>? AND due IS NOT NULL''',
        (house, device, now, now),
    ).fetchone()
