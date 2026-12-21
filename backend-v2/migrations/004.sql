CREATE TABLE rules (
 id TEXT PRIMARY KEY, home TEXT NOT NULL REFERENCES homes ON DELETE CASCADE,
 spec TEXT NOT NULL, enabled INTEGER NOT NULL, runtime TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX household_rules ON rules(home);
CREATE TABLE runs (
 id INTEGER PRIMARY KEY AUTOINCREMENT, home TEXT REFERENCES homes ON DELETE CASCADE,
 rule TEXT, name TEXT, actor TEXT, stamp REAL, summary TEXT, detail TEXT
);
CREATE INDEX household_runs ON runs(home,stamp DESC);
ALTER TABLE events ADD COLUMN run INTEGER;
CREATE INDEX receipts ON events(run);
CREATE INDEX day_events ON events(home,stamp DESC);
