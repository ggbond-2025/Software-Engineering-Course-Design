import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from backend.models.validation import CATALOG, REGISTRY, template

ROOT = Path(__file__).resolve().parents[2]


def new_id(prefix):
    return prefix + "-" + uuid4().hex


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 260000
    ).hex()


@contextmanager
def transaction(write=False):
    path = Path(os.environ.get("SMART_HOME_DB", ROOT / "data" / "home.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def save_type(db, house, type_id, spec):
    db.execute(
        "INSERT INTO furniture_types VALUES (?,?,?,?,?,?,?,?)",
        (
            house,
            type_id,
            spec["name"],
            spec["category"],
            spec["kind"],
            json.dumps(spec["size"]),
            spec["icon"],
            json.dumps(spec["images"]),
        ),
    )
    for cap in spec["capabilities"]:
        db.execute(
            "INSERT INTO capabilities VALUES (?,?,?,?)",
            (house, type_id, cap["key"], json.dumps(cap, ensure_ascii=False)),
        )


def types_by_id(db, house):
    result = {}
    for row in db.execute(
        "SELECT * FROM furniture_types WHERE houseId=? AND typeId NOT IN (SELECT typeId FROM retired_types WHERE houseId=?) ORDER BY rowid",
        (house, house),
    ):
        spec = dict(row)
        del spec["houseId"]
        type_id = spec.pop("typeId")
        spec["images"] = json.loads(spec["images"])
        spec["size"] = json.loads(spec["size"])
        spec["capabilities"] = []
        result[type_id] = spec
    for row in db.execute(
        "SELECT * FROM capabilities WHERE houseId=? ORDER BY rowid", (house,)
    ):
        if row["typeId"] not in result:
            continue
        result[row["typeId"]]["capabilities"].append(json.loads(row["definition"]))
    return result


def seed_types(db, house):
    for entry in CATALOG:
        art = entry["id"]
        caps = []
        for key in entry["keys"]:
            info = dict(REGISTRY[key])
            del info["label"]
            caps.append(dict(key=key, **info))
        spec = template(
            {
                "name": entry["name"],
                "category": entry["category"],
                "size": entry["size"],
                "kind": "device" if caps else "furniture",
                "icon": art,
                "images": ["builtin/" + art],
                "capabilities": caps,
            }
        )
        save_type(db, house, art, spec)


def apply_sql(db, filename):
    # executescript 在旧版 sqlite3 下会先提交，逐条执行以保留初始化事务。
    for statement in (ROOT / "sql" / filename).read_text(encoding="utf-8").split(";"):
        if statement.strip():
            db.execute(statement)


def initialize():
    with transaction(True) as db:
        apply_sql(db, "schema.sql")
        if not any(row["name"] == "iconScale" for row in db.execute("PRAGMA table_info(furniture)")):
            db.execute("ALTER TABLE furniture ADD COLUMN iconScale INTEGER NOT NULL DEFAULT 100 CHECK(iconScale BETWEEN 50 AND 200)")
        if not any(row["name"] == "snapshotSeq" for row in db.execute("PRAGMA table_info(mappings)")):
            db.execute("ALTER TABLE mappings ADD COLUMN snapshotSeq INTEGER NOT NULL DEFAULT -1")
        sample_columns = {row["name"] for row in db.execute("PRAGMA table_info(samples)")}
        if "roomId" not in sample_columns:
            # 老采样没有保存当时的房间；搬动后的台账不能作为历史归属。
            db.execute("ALTER TABLE samples ADD COLUMN roomId TEXT")
        if "deviceId" not in sample_columns:
            db.execute("ALTER TABLE samples ADD COLUMN deviceId TEXT")
        if "at" not in sample_columns:
            db.execute("ALTER TABLE samples ADD COLUMN at REAL")
        for table, additions in {
            "access_changes": {"operator": "TEXT", "createdAt": "REAL", "result": "TEXT"},
            "scene_runs": {
                "source": "TEXT", "created": "REAL", "definition": "TEXT",
                "rejection": "TEXT", "firstStatus": "TEXT", "firstFinishedAt": "REAL",
            },
            "household_plans": {"requestParams": "TEXT"},
            "scene_actions": {"reason": "TEXT", "failure": "TEXT", "timeoutAt": "REAL", "resultAt": "REAL",
                              "onlyIfVacant": "INTEGER NOT NULL DEFAULT 0"},
            "triggers": {"direction": "TEXT NOT NULL DEFAULT 'above'", "roomId": "TEXT"},
            "state_logs": {"commandId": "TEXT"},
            "commands": {"source": "TEXT", "confirmedAt": "REAL", "confirmedValues": "TEXT", "timedOutAt": "REAL"},
            "scenes": {"version": "INTEGER NOT NULL DEFAULT 1"},
            "furniture": {"roomRevision": "INTEGER NOT NULL DEFAULT 0", "note": "TEXT NOT NULL DEFAULT ''"},
            "samples": {"roomRevision": "INTEGER NOT NULL DEFAULT 0"},
        }.items():
            columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
            for name, kind in additions.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        db.execute("""CREATE TRIGGER IF NOT EXISTS furniture_room_changed
            AFTER UPDATE OF roomId ON furniture WHEN OLD.roomId IS NOT NEW.roomId
            BEGIN
                UPDATE furniture SET roomRevision=OLD.roomRevision+1
                WHERE houseId=NEW.houseId AND itemId=NEW.itemId;
            END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS furniture_placement_changed
            AFTER UPDATE OF placed ON furniture WHEN OLD.placed IS NOT NEW.placed AND OLD.roomId IS NEW.roomId
            BEGIN
                UPDATE furniture SET roomRevision=OLD.roomRevision+1
                WHERE houseId=NEW.houseId AND itemId=NEW.itemId;
            END""")
        if any(
            r["name"] == "houseId" and r["notnull"]
            for r in db.execute("PRAGMA table_info(sessions)")
        ):
            db.execute("ALTER TABLE sessions RENAME TO pre_gateway_sessions")
            db.execute("""CREATE TABLE sessions (token TEXT PRIMARY KEY,username TEXT NOT NULL REFERENCES accounts,
                       houseId TEXT REFERENCES houses,expires INTEGER NOT NULL)""")
            db.execute("INSERT INTO sessions SELECT * FROM pre_gateway_sessions")
            db.execute("DROP TABLE pre_gateway_sessions")
            db.execute("""INSERT OR IGNORE INTO recent_houses(username,houseId)
                SELECT s.username,s.houseId FROM sessions s JOIN memberships m USING(username,houseId)
                WHERE s.expires>unixepoch() ORDER BY s.expires DESC,s.rowid DESC""")
        if db.execute("PRAGMA user_version").fetchone()[0] < 2:
            db.execute("PRAGMA user_version=2")
        db.execute("""INSERT OR IGNORE INTO living_rooms SELECT houseId,roomId FROM rooms
                      WHERE name='客厅' ORDER BY rowid""")
        if db.execute("SELECT 1 FROM houses LIMIT 1").fetchone():
            return
        for user, password in [
            ("admin", "HomeAdmin123"),
            ("member", "HomeMember123"),
            ("other", "OtherAdmin123"),
        ]:
            salt = secrets.token_hex(16)
            db.execute(
                "INSERT INTO accounts VALUES (?,?,?)",
                (user, salt, password_hash(password, salt)),
            )
        apply_sql(db, "seed.sql")
        for house in db.execute("SELECT houseId FROM houses ORDER BY rowid"):
            seed_types(db, house["houseId"])
