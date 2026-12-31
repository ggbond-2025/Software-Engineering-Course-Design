CREATE TABLE delayed_actions (
 event INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
 due REAL NOT NULL, generation INTEGER NOT NULL, spec TEXT NOT NULL,
 uid TEXT, hardware TEXT NOT NULL, room TEXT NOT NULL
);
CREATE INDEX delayed_due ON delayed_actions(due);
