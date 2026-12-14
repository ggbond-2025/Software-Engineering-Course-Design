"""用隔离的应用、网关和数据库检查授权审计及设备历史。"""

import json
import time
import unittest

from backend.core.database import initialize, transaction
from backend.services import guardian
from tests import test_control_paths


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.live = test_control_paths.ControlPaths()
        self.addCleanup(self.live.doCleanups)
        self.live.setUp()
        self.api = self.live.api
        self.member = self.live.member
        self.room = {"username": "member", "kind": "room", "target": "kids"}

    def history(self):
        return self.api("GET", "house/grant-history")

    def test_recreating_outline_with_same_name_does_not_transfer_access(self):
        path = "houses/home/layout"
        layout = self.api("GET", path)
        name = next(room["name"] for room in layout["rooms"] if room["roomId"] == "kids")
        corners = [(0, 0), (20, 0), (20, 20), (0, 20), (0, 0)]
        walls = []
        for index in range(4):
            x1, y1 = corners[index]
            x2, y2 = corners[index + 1]
            walls.append(dict(id=f"w{index}", x1=x1, y1=y1, x2=x2, y2=y2))
        outline = {"roomId": "kids", "wallIds": [wall["id"] for wall in walls]}
        layout.update(walls=walls, roomOutlines=[outline])
        self.api("PUT", path, layout)
        self.api("POST", "grants", self.room)
        _, original = self.live.add("lamp", "kids")
        layout = self.api("GET", path)
        layout.update(walls=[], roomOutlines=[])
        self.api("PUT", path, layout)
        removed = self.api("GET", path)
        self.assertEqual(removed["placements"], layout["placements"])
        self.assertEqual(removed["rooms"], layout["rooms"])
        removed["rooms"].append({"roomId": "other", "name": name})
        outline["roomId"] = "other"
        removed.update(walls=walls, roomOutlines=[outline])
        self.api("PUT", path, removed)
        child, new = self.live.add("lamp", "other")
        self.live.command(original, "original", {"power": True}, client=self.member)
        self.live.command(new, "other", {"power": True}, client=self.member, expected=403)
        self.live.station.tick()
        self.assertEqual(child["deliveries"], 0)
        self.assertEqual(self.api("GET", "house/grants")[0]["target"], "kids")

    def test_revoke_keeps_original_details_and_restore_keeps_current_access(self):
        start = time.time()
        grant = self.api("POST", "grants", self.room)
        self.assertEqual(self.api("POST", "grants", self.room), grant)
        backup = self.api("POST", "house/backups", {})["id"]
        self.api("DELETE", "grants/" + grant["id"], expected=204)
        self.api("POST", "house/backups/" + backup + "/restore", {})
        self.assertEqual(self.api("GET", "house/grants"), [])
        self.assertEqual(self.api("GET", "me/permissions", client=self.member)["grants"], [])
        revoke, add = self.history()
        self.assertLessEqual(start, add["createdAt"])
        self.assertLessEqual(add["createdAt"], revoke["createdAt"])
        self.assertLessEqual(revoke["createdAt"], time.time())
        for row, action in [(revoke, "revoke"), (add, "grant")]:
            self.assertEqual(row, dict(self.room, action=action, operator="admin",
                                       targetName="儿童房", result="success", createdAt=row["createdAt"]))
        self.api("GET", "house/grant-history", client=self.member, expected=403)
        self.api("PUT", "session/house", {"houseId": "copy"})
        self.assertEqual(self.history(), [])

    def test_denial_and_invalid_targets_are_logged_without_changing_permissions(self):
        self.api("PUT", "session/house", {"houseId": "copy"})
        foreign = self.api("POST", "grants", dict(self.room, username="admin"))["id"]
        self.api("PUT", "session/house", {"houseId": "home"})
        grant = self.api("POST", "grants", self.room)
        self.api("POST", "grants", self.room, client=self.member, expected=403)
        self.api("DELETE", "grants/" + grant["id"], client=self.member, expected=403)
        self.api("POST", "grants", dict(self.room, kind=[]), expected=422)
        self.api("POST", "grants", dict(self.room, username="other"), expected=422)
        self.api("POST", "grants", dict(self.room, target="foreign-room"), expected=422)
        self.api("DELETE", "grants/" + foreign, expected=404)
        self.assertEqual([r["id"] for r in self.api("GET", "house/grants")], [grant["id"]])
        changes = self.history()
        self.assertEqual([(r["operator"], r["action"], r["result"]) for r in changes], [
            ("admin", "revoke", "failed"), ("admin", "grant", "failed"),
            ("admin", "grant", "failed"), ("admin", "grant", "failed"),
            ("member", "revoke", "denied"), ("member", "grant", "denied"),
            ("admin", "grant", "success"),
        ])
        self.assertIsNone(changes[0]["username"])
        self.assertIsNone(changes[1]["target"])
        self.assertIsNone(changes[2]["username"])
        self.assertEqual(changes[4]["targetName"], "儿童房")
        self.assertNotIn("foreign", json.dumps(changes))
        self.api("PUT", "session/house", {"houseId": "copy"})
        self.assertEqual([r["id"] for r in self.api("GET", "house/grants")], [foreign])
        self.assertEqual(len(self.history()), 1)

    def test_invalid_body_and_audit_storage_failure_never_create_authorizations(self):
        self.api("POST", "grants", [], expected=422)
        self.assertEqual(self.history()[0]["result"], "failed")
        with transaction(True) as db:
            db.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON access_changes
                WHEN NEW.kind='grant' BEGIN SELECT RAISE(ABORT,'storage failure'); END""")
        self.api("POST", "grants", self.room, expected=503)
        self.assertEqual(self.api("GET", "house/grants"), [])
        self.assertEqual(len(self.history()), 1)

    def test_removal_clears_grants_and_rejoining_does_not_restore_presence(self):
        self.api("POST", "grants", self.room)
        with transaction(True) as db:
            guardian.mark(db, "home", "member", "home")
        self.api("DELETE", "houses/home/members/member", expected=204)
        clear = self.history()[0]
        self.assertEqual((clear["action"], clear["operator"], clear["username"], clear["result"]),
                         ("clear", "admin", "member", "success"))
        inv = self.api("POST", "houses/home/invitations", {"username": "member"})
        self.api("POST", "invitations/" + inv["id"] + "/accept", {}, client=self.member)
        self.assertEqual(self.api("GET", "house/grants"), [])
        with transaction() as db:
            self.assertEqual(guardian.roster(db, "home")["member"][1], "unknown")

    def test_restore_keeps_device_removal_and_prevents_new_grants_to_retired_scenes(self):
        _, lamp = self.live.add("lamp")
        device = lamp["deviceId"]
        action = {"deviceId": device, "values": {"power": True}}
        scene = self.live.scene([action], {"deviceId": device, "metric": "humidity", "above": 70})
        permission = {"username": "member", "kind": "device", "target": device}
        grant = self.api("POST", "grants", permission)
        backup = self.api("POST", "house/backups", {})["id"]
        later = self.live.scene([action])
        self.api("DELETE", "scenes/" + scene + "/trigger", expected=204)
        self.api("DELETE", "furniture/" + lamp["itemId"], expected=204)
        self.api("DELETE", "grants/" + grant["id"], expected=204)
        self.api("POST", "house/backups/" + backup + "/restore", {})
        self.assertEqual(self.api("GET", "devices"), [])
        self.assertEqual(self.api("GET", "scenes/" + scene)["trigger"]["above"], 70)
        self.api("POST", "grants", dict(permission, kind="scene", target=later), expected=422)
        self.assertEqual(self.api("GET", "house/grants"), [])
        invalid, revoke, add = self.history()
        self.assertEqual(invalid["result"], "failed")
        self.assertEqual((add["targetName"], revoke["target"]), (lamp["name"], device))

    def test_legacy_entries_keep_known_facts_without_inventing_dates_or_operators(self):
        self.live.stop_server(self.live.server)
        with transaction(True) as db:
            db.execute("DROP TABLE access_changes")
            db.execute("""CREATE TABLE access_changes (seq INTEGER PRIMARY KEY,
                houseId TEXT NOT NULL REFERENCES houses, kind TEXT NOT NULL,
                target TEXT NOT NULL, value TEXT NOT NULL)""")
            for value in (["member", "room", "kids"], None):
                db.execute("INSERT INTO access_changes(houseId,kind,target,value) VALUES ('home','grant','g',?)",
                           (json.dumps(value),))
        initialize()
        self.live.start_server()
        revoke, grant = self.history()
        for row, action in [(revoke, "revoke"), (grant, "grant")]:
            self.assertEqual(row, dict(self.room, operator=None, createdAt=None, targetName=None,
                                       result="success", action=action))

    def test_device_logs_preserve_sequence_and_restrict_actor_and_values(self):
        child, lamp = self.live.add("lamp", "living")
        path = "devices/" + lamp["deviceId"] + "/state-logs"
        self.live.command(lamp, "a", {"brightness": 60})
        self.live.station.tick()
        self.live.command(lamp, "m", {"brightness": 40}, client=self.member)
        self.live.station.tick()
        admin = self.api("GET", path)
        member = self.api("GET", path, client=self.member)
        self.assertEqual(admin[-1]["seq"], child["seq"])
        self.assertEqual([row["source"] for row in admin[-3:]], ["snapshot", "receipt", "receipt"])
        self.assertEqual([(r["username"], r["commandSource"]) for r in admin[-3:]],
                         [(None, None), ("admin", "manual"), ("member", "manual")])
        self.assertEqual([(r["username"], r["commandSource"]) for r in member[-2:]],
                         [(None, None), ("member", "manual")])
        self.assertGreater(len(admin[-1]["values"]), 2)
        for row in member:
            self.assertEqual(set(row["values"]), {"power", "brightness"})
        self.live.move(lamp, "kids")
        self.api("GET", path, client=self.member, expected=403)
