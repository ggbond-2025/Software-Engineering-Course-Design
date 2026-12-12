def active_session(db, token, now):
    return db.execute(
        """
            SELECT s.username,s.houseId,m.role FROM sessions s LEFT JOIN memberships m USING(username,houseId)
            WHERE token=? AND expires>?
        """,
        (token, now),
    ).fetchone()


def houses(db, user):
    return db.execute(
        """
        SELECT h.houseId,h.name FROM memberships m JOIN houses h USING(houseId)
        WHERE m.username=? ORDER BY h.rowid""",
        (user,),
    )


def rooms(db, house):
    return db.execute(
        "SELECT roomId,name FROM rooms WHERE houseId=? ORDER BY rowid", (house,)
    )


def account(db, user):
    return db.execute("SELECT * FROM accounts WHERE username=?", (user,)).fetchone()


def account_exists(db, user):
    return db.execute("SELECT 1 FROM accounts WHERE username=?", (user,)).fetchone()


def create_account(db, user, salt, password_hash):
    db.execute("INSERT INTO accounts VALUES (?,?,?)", (user, salt, password_hash))


def recent_house(db, user):
    return db.execute(
        """SELECT m.houseId,m.role FROM memberships m JOIN houses h USING(houseId)
        LEFT JOIN recent_houses r ON r.username=m.username AND r.houseId=m.houseId
        WHERE m.username=? ORDER BY r.houseId IS NULL,h.rowid LIMIT 1""",
        (user,),
    ).fetchone()


def clear_sessions(db, now, token):
    db.execute("DELETE FROM sessions WHERE expires<=? OR token=?", (now, token))


def create_session(db, token, user, house, expires):
    db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (token, user, house, expires))


def role(db, house, user):
    return db.execute(
        "SELECT role FROM memberships WHERE houseId=? AND username=?", (house, user)
    ).fetchone()


def switch_house(db, house, token):
    db.execute("UPDATE sessions SET houseId=? WHERE token=?", (house, token))


def remember_house(db, user, house):
    db.execute("INSERT OR REPLACE INTO recent_houses VALUES (?,?)", (user, house))


def logout(db, token):
    db.execute("DELETE FROM sessions WHERE token=?", (token,))
