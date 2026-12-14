def rename(db, name, house):
    db.execute("UPDATE houses SET name=? WHERE houseId=?", (name, house))


def invitations(db, user, now):
    return db.execute(
        """SELECT i.id,i.houseId,h.name FROM invitations i JOIN houses h USING(houseId)
        WHERE target=? AND status='pending' AND expires>?""",
        (user, now),
    )


def members(db, house):
    return db.execute("SELECT username,role FROM memberships WHERE houseId=?", (house,))


def pending(db, house, now):
    return db.execute(
        """SELECT id,target,expires FROM invitations
        WHERE houseId=? AND status='pending' AND expires>?""",
        (house, now),
    )


def account_exists(db, user):
    return db.execute("SELECT 1 FROM accounts WHERE username=?", (user,)).fetchone()


def member_exists(db, user, house):
    return db.execute(
        "SELECT 1 FROM memberships WHERE username=? AND houseId=?", (user, house)
    ).fetchone()


def revoke_pending(db, house, user):
    db.execute(
        "UPDATE invitations SET status='revoked' WHERE houseId=? AND target=? AND status='pending'",
        (house, user),
    )


def invite(db, invitation, house, user, expires):
    db.execute(
        "INSERT INTO invitations VALUES (?,?,?,?,'pending')",
        (invitation, house, user, expires),
    )


def cancel(db, house, invitation):
    db.execute(
        "UPDATE invitations SET status='revoked' WHERE houseId=? AND id=? AND status='pending'",
        (house, invitation),
    )


def invitation(db, invitation, user):
    return db.execute(
        "SELECT * FROM invitations WHERE id=? AND target=?", (invitation, user)
    ).fetchone()


def join_house(db, user, house):
    return db.execute(
        "INSERT OR IGNORE INTO memberships VALUES (?,?,'member')", (user, house)
    )


def mark_accepted(db, invitation):
    db.execute("UPDATE invitations SET status='accepted' WHERE id=?", (invitation,))


def role(db, house, user):
    return db.execute(
        "SELECT role FROM memberships WHERE houseId=? AND username=?", (house, user)
    ).fetchone()


def admin_count(db, house):
    return db.execute(
        "SELECT count(*) FROM memberships WHERE houseId=? AND role='admin'", (house,)
    ).fetchone()


def change_role(db, role, house, user):
    db.execute(
        "UPDATE memberships SET role=? WHERE houseId=? AND username=?",
        (role, house, user),
    )


def remove_member(db, house, user):
    db.execute("DELETE FROM memberships WHERE houseId=? AND username=?", (house, user))


def clear_sessions(db, house, user):
    db.execute(
        "UPDATE sessions SET houseId=NULL WHERE houseId=? AND username=?", (house, user)
    )


def revoke_all(db, house, user):
    db.execute(
        "UPDATE invitations SET status='revoked' WHERE houseId=? AND target=?",
        (house, user),
    )


def layout(db, house):
    return db.execute("SELECT data FROM layouts WHERE houseId=?", (house,)).fetchone()


def rooms(db, house):
    return db.execute(
        "SELECT roomId,name FROM rooms WHERE houseId=? ORDER BY rowid", (house,)
    )


def placements(db, house):
    return db.execute(
        """SELECT itemId,x,y,angle,roomId,iconScale FROM furniture
        WHERE houseId=? AND placed=1 AND removedAt IS NULL ORDER BY rowid""",
        (house,),
    )


def active_items(db, house):
    return db.execute(
        "SELECT itemId FROM furniture WHERE houseId=? AND removedAt IS NULL", (house,)
    )


def active_item(db, house, item):
    return db.execute(
        "SELECT 1 FROM furniture WHERE houseId=? AND itemId=? AND removedAt IS NULL",
        (house, item),
    ).fetchone()


def save_room(db, house, room, name):
    db.execute(
        "INSERT INTO rooms VALUES (?,?,?) ON CONFLICT(houseId,roomId) DO UPDATE SET name=excluded.name",
        (house, room, name),
    )


def set_living_room(db, house, room):
    db.execute("INSERT OR IGNORE INTO living_rooms VALUES (?,?)", (house, room))


def save_layout(db, house, data):
    db.execute("INSERT OR REPLACE INTO layouts VALUES (?,?)", (house, data))


def has_items(db, house):
    return db.execute(
        "SELECT 1 FROM furniture WHERE houseId=? AND removedAt IS NULL", (house,)
    ).fetchone()


def cancel_plans(db, house, target):
    db.execute('UPDATE household_plans SET due=NULL,revision=revision+1 WHERE houseId=? AND username=?', (house, target))
