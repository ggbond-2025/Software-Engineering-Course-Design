def cancel_retired(db, house):
    return db.execute(
        """UPDATE household_plans SET due=NULL,revision=revision+1 WHERE houseId=? AND kind='scene'
        AND target IN (SELECT id FROM retired_scenes) AND due IS NOT NULL""",
        (house,),
    )


def cancel_scenes(db, house):
    return db.execute(
        """UPDATE household_plans SET due=NULL,revision=revision+1 WHERE houseId=?
        AND kind='scene' AND due IS NOT NULL""",
        (house,),
    )


def last_occurrence(db, key):
    return db.execute(
        'SELECT MAX(scheduled) FROM plan_occurrences WHERE planId=?',
        (key,),
    ).fetchone()


def restore_scene(db, due, original, pause, once, house, key):
    return db.execute(
        """UPDATE household_plans SET due=?,original=?,pausedUntil=?,onceActions=?,revision=revision+1
        WHERE houseId=? AND id=? AND kind='scene'""",
        (due, original, pause, once, house, key),
    )


def overlap(db, house, target, key, end, start):
    return db.execute(
        """SELECT 1 FROM household_plans WHERE houseId=? AND target=? AND kind='reserve'
        AND id<>? AND due IS NOT NULL AND start<? AND end>?""",
        (house, target, key, end, start),
    ).fetchone()


def find(db, key):
    return db.execute(
        'SELECT * FROM household_plans WHERE id=?',
        (key,),
    ).fetchone()


def has_countdown(db, house, target):
    return db.execute(
        """SELECT 1 FROM household_plans WHERE houseId=? AND target=?
        AND kind='countdown' AND due IS NOT NULL""",
        (house, target),
    ).fetchone()


def create(db, key, house, user, kind, target, start, end, days, due, mapping, params):
    return db.execute(
        '''INSERT INTO household_plans(id,houseId,username,kind,target,start,end,weekdays,due,original,mapping,requestParams)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
        (key, house, user, kind, target, start, end, days, due, due, mapping, params),
    )


def record_occurrence(db, key, original, now, status, detail, link):
    return db.execute(
        'INSERT INTO plan_occurrences VALUES (?,?,?,?,?,?)',
        (key, original, now, status, detail, link),
    )


def advance(db, following, key):
    return db.execute(
        '''UPDATE household_plans SET due=?,original=?,revision=revision+1,onceActions=NULL WHERE id=?''',
        (following, following, key),
    )


def due_plans(db, now):
    return db.execute(
        'SELECT * FROM household_plans WHERE due<=? ORDER BY due,id',
        (now,),
    ).fetchall()


def house_plan(db, house, key):
    return db.execute(
        'SELECT * FROM household_plans WHERE houseId=? AND id=?',
        (house, key),
    ).fetchone()


def change(db, due, end, pause, once, key):
    return db.execute(
        '''UPDATE household_plans SET due=?,end=?,pausedUntil=?,onceActions=?,revision=revision+1 WHERE id=?''',
        (due, end, pause, once, key),
    )


def agenda(db, house):
    return db.execute(
        'SELECT * FROM household_plans WHERE houseId=? AND due IS NOT NULL ORDER BY due',
        (house,),
    )
