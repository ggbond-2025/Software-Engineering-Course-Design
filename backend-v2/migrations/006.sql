-- Version 5 was shipped separately with either the floor or the keeper tables.
CREATE TABLE IF NOT EXISTS floor_plans (
    home TEXT PRIMARY KEY REFERENCES homes ON DELETE CASCADE,
    revision TEXT NOT NULL,
    document TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS keeper_members (
 home TEXT NOT NULL, uid TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0,
 presence TEXT NOT NULL DEFAULT '未知', changed INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(home,uid), FOREIGN KEY(home,uid) REFERENCES members(home,uid) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS keeper_watch (
 home TEXT PRIMARY KEY REFERENCES homes ON DELETE CASCADE,
 started REAL NOT NULL, started_by TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keeper_allowed (
 rule TEXT PRIMARY KEY REFERENCES rules ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS keeper_keep (
 home TEXT NOT NULL REFERENCES keeper_watch ON DELETE CASCADE,
 device TEXT NOT NULL REFERENCES devices ON DELETE CASCADE, event INTEGER NOT NULL,
 PRIMARY KEY(home,device)
);
CREATE TABLE IF NOT EXISTS keeper_preferences (
 home TEXT NOT NULL, uid TEXT NOT NULL, device TEXT NOT NULL REFERENCES devices ON DELETE CASCADE,
 brightness INTEGER NOT NULL CHECK(brightness BETWEEN 0 AND 100),
 PRIMARY KEY(home,uid,device), FOREIGN KEY(home,uid) REFERENCES members(home,uid) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS keeper_choices (
 home TEXT NOT NULL, uid TEXT NOT NULL, suggestion TEXT NOT NULL, until_day TEXT NOT NULL,
 PRIMARY KEY(home,uid,suggestion), FOREIGN KEY(home,uid) REFERENCES members(home,uid) ON DELETE CASCADE
);
CREATE TRIGGER IF NOT EXISTS keeper_join AFTER INSERT ON members BEGIN
 DELETE FROM keeper_watch WHERE home=NEW.home;
END;
CREATE TRIGGER IF NOT EXISTS keeper_leave AFTER DELETE ON members BEGIN
 DELETE FROM keeper_watch WHERE home=OLD.home;
END;
CREATE INDEX IF NOT EXISTS keeper_confirmed ON events(home,actor,stamp) WHERE payload IS NOT NULL AND run IS NULL AND result='成功';
