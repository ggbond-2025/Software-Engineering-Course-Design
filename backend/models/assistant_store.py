def history(db, house, user, device):
    return db.execute(
        """SELECT * FROM commands WHERE houseId=? AND username=? AND deviceId=?
        AND source IN ('manual','assistant') AND status='ok' AND timedOutAt IS NULL AND confirmedAt IS NOT NULL
        AND json_type(data,'$.brightness') IN ('real','integer')
        ORDER BY confirmedAt DESC LIMIT 12""",
        (house, user, device),
    )


def brightness(db, house, user, device):
    return db.execute(
        "SELECT brightness FROM light_preferences WHERE houseId=? AND username=? AND deviceId=?",
        (house, user, device),
    ).fetchone()


def review(db, house, user, device, proposal):
    return db.execute(
        """SELECT c.status,c.timedOutAt FROM preference_reviews p LEFT JOIN commands c ON c.id=p.commandId
        WHERE p.houseId=? AND p.username=? AND p.deviceId=? AND p.evidence=?""",
        (house, user, device, proposal),
    ).fetchone()


def save_preference(db, house, user, device, brightness, at, previous):
    db.execute(
        """INSERT INTO light_preferences VALUES (?,?,?,?,?)
        ON CONFLICT(houseId,username,deviceId) DO UPDATE SET brightness=excluded.brightness,updated=excluded.updated
        WHERE light_preferences.updated<=?""",
        (house, user, device, brightness, at, previous),
    )


def review_command(db, house, user, device, proposal):
    return db.execute(
        "SELECT commandId FROM preference_reviews WHERE houseId=? AND username=? AND deviceId=? AND evidence=?",
        (house, user, device, proposal),
    ).fetchone()


def save_review(db, house, user, device, proposal, command):
    db.execute(
        "INSERT INTO preference_reviews VALUES (?,?,?,?,?)",
        (house, user, device, proposal, command),
    )


def reviewed(db, command):
    return db.execute(
        "SELECT 1 FROM preference_reviews WHERE commandId=?", (command,)
    ).fetchone()


def scene_next_run(db, house, created):
    return db.execute(
        "SELECT MIN(created) FROM scene_runs WHERE houseId=? AND created>? AND rejection IS NULL",
        (house, created),
    ).fetchone()


def scene_confirmed_commands(db, house, start, until_time):
    return db.execute(
        """SELECT * FROM commands WHERE houseId=? AND created>=? AND confirmedAt<? AND status='ok'
        AND source IN ('manual','assistant') AND timedOutAt IS NULL ORDER BY confirmedAt,id""",
        (house, start, until_time),
    )


def scene_finished_runs(db, house, scene, version):
    return db.execute(
        """SELECT id,created,firstFinishedAt FROM scene_runs WHERE houseId=? AND sceneId=? AND firstFinishedAt IS NOT NULL
        AND json_extract(definition,'$.version')=? ORDER BY rowid DESC LIMIT 30""",
        (house, scene, version),
    )


def scene_review(db, house, scene, evidence):
    return db.execute(
        "SELECT decision,until FROM scene_advice_reviews WHERE houseId=? AND sceneId=? AND evidence=?",
        (house, scene, evidence),
    ).fetchone()


def scene_save_review(db, house, scene, evidence, decision, until_time):
    db.execute(
        "INSERT OR REPLACE INTO scene_advice_reviews VALUES (?,?,?,?,?)",
        (house, scene, evidence, decision, until_time),
    )
