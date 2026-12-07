PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS houses (
    houseId TEXT PRIMARY KEY, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (
    username TEXT PRIMARY KEY, salt TEXT NOT NULL, passwordHash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memberships (
    username TEXT REFERENCES accounts, houseId TEXT REFERENCES houses,
    role TEXT NOT NULL CHECK(role IN ('admin','member')), PRIMARY KEY(username,houseId)
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES accounts, houseId TEXT REFERENCES houses, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS rooms (
    houseId TEXT REFERENCES houses, roomId TEXT, name TEXT NOT NULL, PRIMARY KEY(houseId,roomId)
);
CREATE TABLE IF NOT EXISTS furniture_types (
    houseId TEXT REFERENCES houses, typeId TEXT, name TEXT NOT NULL, category TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('device','furniture')),
    size TEXT NOT NULL, icon TEXT NOT NULL, images TEXT NOT NULL, PRIMARY KEY(houseId,typeId)
);
CREATE TABLE IF NOT EXISTS capabilities (
    houseId TEXT, typeId TEXT, key TEXT, definition TEXT NOT NULL,
    PRIMARY KEY(houseId,typeId,key), FOREIGN KEY(houseId,typeId) REFERENCES furniture_types
);
CREATE TABLE IF NOT EXISTS furniture (
    houseId TEXT NOT NULL, itemId TEXT, typeId TEXT NOT NULL, name TEXT NOT NULL, roomId TEXT,
    x INTEGER NOT NULL CHECK(x>=0), y INTEGER NOT NULL CHECK(y>=0), angle REAL NOT NULL,
    placed INTEGER NOT NULL CHECK(placed IN (0,1)), enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    removedAt TEXT, iconScale INTEGER NOT NULL DEFAULT 100 CHECK(iconScale BETWEEN 50 AND 200),
    PRIMARY KEY(houseId,itemId),
    FOREIGN KEY(houseId,typeId) REFERENCES furniture_types, FOREIGN KEY(houseId,roomId) REFERENCES rooms
);
CREATE TABLE IF NOT EXISTS devices (
    houseId TEXT, deviceId TEXT, itemId TEXT NOT NULL,
    PRIMARY KEY(houseId,deviceId), UNIQUE(houseId,itemId),
    FOREIGN KEY(houseId,itemId) REFERENCES furniture
);

CREATE TABLE IF NOT EXISTS recent_houses (username TEXT PRIMARY KEY REFERENCES accounts, houseId TEXT REFERENCES houses);
CREATE TABLE IF NOT EXISTS invitations (id TEXT PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, target TEXT NOT NULL REFERENCES accounts, expires INTEGER NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gateways (id TEXT PRIMARY KEY, connection TEXT NOT NULL, seen REAL NOT NULL, codeHash TEXT UNIQUE, expires REAL, inventory TEXT);
CREATE TABLE IF NOT EXISTS bindings (id TEXT PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, gatewayId TEXT NOT NULL REFERENCES gateways, active INTEGER NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS active_house ON bindings(houseId) WHERE active=1;
CREATE UNIQUE INDEX IF NOT EXISTS active_gateway ON bindings(gatewayId) WHERE active=1;
CREATE TABLE IF NOT EXISTS claims (username TEXT REFERENCES accounts, requestId TEXT, houseId TEXT NOT NULL REFERENCES houses, PRIMARY KEY(username,requestId));
CREATE TABLE IF NOT EXISTS access_changes (seq INTEGER PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, kind TEXT NOT NULL, target TEXT NOT NULL, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS layouts (houseId TEXT PRIMARY KEY REFERENCES houses, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, username TEXT NOT NULL REFERENCES accounts, kind TEXT NOT NULL, target TEXT NOT NULL, UNIQUE(houseId,username,kind,target));

CREATE TABLE IF NOT EXISTS mappings (id TEXT PRIMARY KEY, binding TEXT NOT NULL REFERENCES bindings, childId TEXT NOT NULL, deviceId TEXT NOT NULL, verified TEXT, lastSeq INTEGER NOT NULL DEFAULT -1, snapshotSeq INTEGER NOT NULL DEFAULT -1, UNIQUE(binding,childId), UNIQUE(binding,deviceId));
CREATE TABLE IF NOT EXISTS deleted_children (houseId TEXT NOT NULL, gatewayId TEXT NOT NULL, childId TEXT NOT NULL, PRIMARY KEY(houseId,gatewayId,childId));
CREATE TABLE IF NOT EXISTS state_logs (id INTEGER PRIMARY KEY, houseId TEXT NOT NULL, deviceId TEXT NOT NULL, mapping TEXT NOT NULL, connection TEXT NOT NULL, seq INTEGER NOT NULL, at REAL NOT NULL, source TEXT NOT NULL, state TEXT NOT NULL, UNIQUE(mapping,connection,seq));
CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, houseId TEXT NOT NULL, username TEXT NOT NULL, deviceId TEXT NOT NULL, requestId TEXT NOT NULL, binding TEXT NOT NULL, mapping TEXT NOT NULL, connection TEXT NOT NULL, data TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, UNIQUE(houseId,username,requestId));
CREATE TABLE IF NOT EXISTS scenes (id TEXT PRIMARY KEY, houseId TEXT NOT NULL, name TEXT NOT NULL, actions TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scene_runs (id TEXT PRIMARY KEY, sceneId TEXT NOT NULL REFERENCES scenes, houseId TEXT NOT NULL, username TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scene_actions (id TEXT PRIMARY KEY, runId TEXT NOT NULL REFERENCES scene_runs, deviceId TEXT NOT NULL, data TEXT NOT NULL, binding TEXT, mapping TEXT, due REAL NOT NULL, commandId TEXT, status TEXT NOT NULL, reason TEXT);
CREATE TABLE IF NOT EXISTS backups (id TEXT PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, houseId TEXT NOT NULL, roomId TEXT, deviceId TEXT, mapping TEXT NOT NULL, connection TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL, UNIQUE(mapping,connection,seq));
CREATE TABLE IF NOT EXISTS living_rooms (houseId TEXT PRIMARY KEY REFERENCES houses,roomId TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS triggers (sceneId TEXT PRIMARY KEY REFERENCES scenes,username TEXT NOT NULL,deviceId TEXT NOT NULL,metric TEXT NOT NULL,threshold REAL NOT NULL);
CREATE TABLE IF NOT EXISTS retired_scenes (id TEXT PRIMARY KEY REFERENCES scenes);
CREATE TABLE IF NOT EXISTS retired_types (houseId TEXT,typeId TEXT,PRIMARY KEY(houseId,typeId));
