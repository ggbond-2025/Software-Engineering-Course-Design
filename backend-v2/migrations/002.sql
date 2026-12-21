CREATE TABLE pending_members (
 home TEXT REFERENCES homes ON DELETE CASCADE,
 username TEXT COLLATE NOCASE, role TEXT, grants TEXT,
 PRIMARY KEY(home,username)
);
CREATE TABLE initialized (name TEXT PRIMARY KEY);
