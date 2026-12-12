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
    roomRevision INTEGER NOT NULL DEFAULT 0,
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
CREATE TABLE IF NOT EXISTS access_changes (
    seq INTEGER PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, kind TEXT NOT NULL,
    target TEXT NOT NULL, value TEXT NOT NULL, operator TEXT, createdAt REAL, result TEXT
);
CREATE TABLE IF NOT EXISTS layouts (houseId TEXT PRIMARY KEY REFERENCES houses, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, username TEXT NOT NULL REFERENCES accounts, kind TEXT NOT NULL, target TEXT NOT NULL, UNIQUE(houseId,username,kind,target));

CREATE TABLE IF NOT EXISTS mappings (id TEXT PRIMARY KEY, binding TEXT NOT NULL REFERENCES bindings, childId TEXT NOT NULL, deviceId TEXT NOT NULL, verified TEXT, lastSeq INTEGER NOT NULL DEFAULT -1, snapshotSeq INTEGER NOT NULL DEFAULT -1, UNIQUE(binding,childId), UNIQUE(binding,deviceId));
CREATE TABLE IF NOT EXISTS deleted_children (houseId TEXT NOT NULL, gatewayId TEXT NOT NULL, childId TEXT NOT NULL, PRIMARY KEY(houseId,gatewayId,childId));
CREATE TABLE IF NOT EXISTS state_logs (id INTEGER PRIMARY KEY, houseId TEXT NOT NULL, deviceId TEXT NOT NULL, mapping TEXT NOT NULL, connection TEXT NOT NULL, seq INTEGER NOT NULL, at REAL NOT NULL, source TEXT NOT NULL, state TEXT NOT NULL, commandId TEXT, UNIQUE(mapping,connection,seq));
CREATE INDEX IF NOT EXISTS state_logs_by_device ON state_logs(houseId,deviceId,id);
CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, houseId TEXT NOT NULL, username TEXT NOT NULL, deviceId TEXT NOT NULL, requestId TEXT NOT NULL, binding TEXT NOT NULL, mapping TEXT NOT NULL, connection TEXT NOT NULL, data TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, source TEXT, confirmedAt REAL, confirmedValues TEXT,timedOutAt REAL, UNIQUE(houseId,username,requestId));
CREATE INDEX IF NOT EXISTS commands_by_device ON commands(houseId,deviceId,created);
CREATE TABLE IF NOT EXISTS scenes (id TEXT PRIMARY KEY, houseId TEXT NOT NULL, name TEXT NOT NULL, actions TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS scene_runs (id TEXT PRIMARY KEY, sceneId TEXT NOT NULL REFERENCES scenes, houseId TEXT NOT NULL, username TEXT NOT NULL, source TEXT, created REAL, definition TEXT, rejection TEXT, firstStatus TEXT, firstFinishedAt REAL);
CREATE INDEX IF NOT EXISTS scene_runs_history ON scene_runs(houseId,sceneId);
CREATE TABLE IF NOT EXISTS scene_actions (id TEXT PRIMARY KEY, runId TEXT NOT NULL REFERENCES scene_runs, deviceId TEXT NOT NULL, data TEXT NOT NULL, binding TEXT, mapping TEXT, due REAL NOT NULL, commandId TEXT, status TEXT NOT NULL, reason TEXT, failure TEXT, timeoutAt REAL, onlyIfVacant INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS backups (id TEXT PRIMARY KEY, houseId TEXT NOT NULL REFERENCES houses, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, houseId TEXT NOT NULL, roomId TEXT, deviceId TEXT, mapping TEXT NOT NULL, connection TEXT NOT NULL, seq INTEGER NOT NULL, data TEXT NOT NULL, at REAL, roomRevision INTEGER NOT NULL DEFAULT 0, UNIQUE(mapping,connection,seq));
CREATE TABLE IF NOT EXISTS living_rooms (houseId TEXT PRIMARY KEY REFERENCES houses,roomId TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS triggers (sceneId TEXT PRIMARY KEY REFERENCES scenes,username TEXT NOT NULL,deviceId TEXT NOT NULL,metric TEXT NOT NULL,threshold REAL NOT NULL,direction TEXT NOT NULL DEFAULT 'above',roomId TEXT);
CREATE TABLE IF NOT EXISTS scene_timers (sceneId TEXT PRIMARY KEY REFERENCES scenes,username TEXT NOT NULL,scheduledAt REAL NOT NULL);
CREATE TABLE IF NOT EXISTS scene_timer_fires (sceneId TEXT NOT NULL REFERENCES scenes,scheduledAt REAL NOT NULL,PRIMARY KEY(sceneId,scheduledAt));
CREATE TABLE IF NOT EXISTS retired_scenes (id TEXT PRIMARY KEY REFERENCES scenes);
CREATE TABLE IF NOT EXISTS retired_types (houseId TEXT,typeId TEXT,PRIMARY KEY(houseId,typeId));
CREATE TABLE IF NOT EXISTS room_rules (houseId TEXT NOT NULL,roomId TEXT NOT NULL,username TEXT NOT NULL,data TEXT NOT NULL,PRIMARY KEY(houseId,roomId),FOREIGN KEY(houseId,roomId) REFERENCES rooms ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS environment_decisions (id INTEGER PRIMARY KEY,houseId TEXT NOT NULL,roomId TEXT NOT NULL,deviceId TEXT NOT NULL,at REAL NOT NULL,context TEXT NOT NULL,reason TEXT NOT NULL,commandId TEXT REFERENCES commands);
CREATE INDEX IF NOT EXISTS environment_by_target ON environment_decisions(houseId,roomId,deviceId,id);
CREATE TABLE IF NOT EXISTS light_preferences (houseId TEXT NOT NULL,username TEXT NOT NULL,deviceId TEXT NOT NULL,brightness REAL NOT NULL,updated REAL NOT NULL,PRIMARY KEY(houseId,username,deviceId));
CREATE TABLE IF NOT EXISTS preference_reviews (houseId TEXT NOT NULL,username TEXT NOT NULL,deviceId TEXT NOT NULL,evidence TEXT NOT NULL,commandId TEXT REFERENCES commands,PRIMARY KEY(houseId,username,deviceId,evidence));
CREATE TABLE IF NOT EXISTS guard_config (houseId TEXT PRIMARY KEY REFERENCES houses,data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS member_presence (houseId TEXT NOT NULL,username TEXT NOT NULL,incarnation INTEGER NOT NULL,status TEXT NOT NULL,PRIMARY KEY(houseId,username));
CREATE TABLE IF NOT EXISTS departure_confirmations (houseId TEXT PRIMARY KEY REFERENCES houses,id TEXT NOT NULL,username TEXT NOT NULL,roster TEXT NOT NULL,status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS guard_inspections (id TEXT PRIMARY KEY,houseId TEXT NOT NULL,username TEXT NOT NULL,at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS guard_events (id TEXT PRIMARY KEY,houseId TEXT NOT NULL,deviceId TEXT NOT NULL,kind TEXT NOT NULL,reason TEXT NOT NULL,at REAL NOT NULL,confirmedAt REAL,inspectionId TEXT,commandId TEXT REFERENCES commands,solvedAt REAL);
CREATE INDEX IF NOT EXISTS guard_events_house ON guard_events(houseId,deviceId,kind,at);
CREATE TABLE IF NOT EXISTS guard_reminders (houseId TEXT NOT NULL,username TEXT NOT NULL,eventId TEXT NOT NULL,snoozedUntil REAL,ignored INTEGER NOT NULL,PRIMARY KEY(houseId,username,eventId));
CREATE TABLE IF NOT EXISTS guard_reminder_settings (houseId TEXT NOT NULL,username TEXT NOT NULL,data TEXT NOT NULL,PRIMARY KEY(houseId,username));
CREATE TABLE IF NOT EXISTS guard_observed (sourceId TEXT NOT NULL,status TEXT NOT NULL,PRIMARY KEY(sourceId,status));
CREATE TABLE IF NOT EXISTS scene_advice_reviews (houseId TEXT NOT NULL,sceneId TEXT NOT NULL,evidence TEXT NOT NULL,decision TEXT NOT NULL,until REAL,PRIMARY KEY(houseId,sceneId,evidence));
