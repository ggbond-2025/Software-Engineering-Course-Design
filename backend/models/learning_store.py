def confirmed_commands(db, house, since):
    return db.execute(
        """SELECT * FROM commands WHERE houseId=? AND created>=? AND status='ok'
        AND confirmedAt IS NOT NULL AND timedOutAt IS NULL AND source IN ('manual','assistant')
        ORDER BY username,created,rowid""",
        (house, since),
    )


def scene_actions(db, house):
    return db.execute(
        'SELECT actions FROM scenes WHERE houseId=? AND id NOT IN (SELECT id FROM retired_scenes)',
        (house,),
    )


def reviews(db, house):
    return db.execute(
        'SELECT * FROM learned_reviews WHERE houseId=?',
        (house,),
    )


def save_review(db, house, key, action, now, scene):
    return db.execute(
        'INSERT OR REPLACE INTO learned_reviews VALUES (?,?,?,?,?)',
        (house, key, action, now, scene),
    )
