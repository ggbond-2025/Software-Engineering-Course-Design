import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.requests import Request

from backend.api.auth import digest
from backend.core.database import initialize, save_type, transaction, types_by_id
from backend.api.devices import remap, scan, view
from backend.api.gateways import claim
from backend.api.houses import accept, invite, remove_member, revoke
from backend.models.validation import Problem
from backend.services.ledger import export_file, items
from gateway.simulator import Station


class StationTests(unittest.TestCase):
    def test_delete_while_offline_preserves_other_devices_after_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "station.json"
            station = Station(path, "http://127.0.0.1:1")
            station.act({"action": "disconnect"})
            station.act({"action": "add", "type": "lamp"})
            station.act({"action": "add", "type": "lamp"})
            first, second = station.data["children"]
            station.act({"action": "delete", "childId": first["childId"]})

            restarted = Station(path, "http://127.0.0.1:1")
            self.assertEqual(restarted.data["children"], [second])
            with self.assertRaisesRegex(ValueError, "找不到子设备"):
                restarted.act({"action": "delete", "childId": first["childId"]})

            restarted.act({"action": "disconnect"})
            restarted.act({"action": "add", "type": "lamp"})
            added = restarted.data["children"][1]
            self.assertNotIn(added["childId"], {first["childId"], second["childId"]})
            self.assertNotEqual(added["name"], second["name"])


class ClaimTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, SMART_HOME_DB=str(Path(temp.name) / "test.db"))
        env.start()
        self.addCleanup(env.stop)
        initialize()
        self.request = Request(
            {
                "type": "http",
                "scheme": "http",
                "server": ("localhost", 8000),
                "path": "/",
                "query_string": b"",
                "headers": [(b"cookie", b"house_session_8000=test")],
            }
        )
        self.payload = {"pairingCode": "123456", "requestId": "first", "name": "空网关"}
        with transaction(True) as db:
            db.execute(
                "INSERT INTO sessions VALUES (?, 'admin',NULL,9999999999)",
                (digest("test"),),
            )
            db.execute(
                "INSERT INTO gateways VALUES ('unit','conn',9999999999,?,9999999999,'[]')",
                (digest("123456"),),
            )

    def test_failed_claim_is_atomic(self):
        with transaction(True) as db:
            db.execute("""CREATE TRIGGER fail_claim BEFORE INSERT ON claims BEGIN
                SELECT RAISE(ABORT,'injected storage failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            claim(self.payload, self.request)
        with transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM houses").fetchone()[0], 3)
            self.assertEqual(
                db.execute("SELECT count(*) FROM memberships").fetchone()[0], 4
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM bindings").fetchone()[0], 0
            )
            self.assertEqual(
                db.execute("SELECT codeHash FROM gateways").fetchone()[0],
                digest("123456"),
            )
        with transaction(True) as db:
            db.execute("DROP TRIGGER fail_claim")
        house = claim(self.payload, self.request)["houseId"]
        self.assertEqual(claim(self.payload, self.request)["houseId"], house)
        with self.assertRaises(Problem):
            claim(dict(self.payload, requestId="second"), self.request)

    def test_expired_wrong_and_offline(self):
        with self.assertRaises(Problem):
            claim(dict(self.payload, pairingCode="other"), self.request)
        for column in ["expires", "seen"]:
            with self.subTest(column):
                with transaction(True) as db:
                    db.execute("UPDATE gateways SET expires=9999999999,seen=9999999999")
                    db.execute("UPDATE gateways SET " + column + "=0")
                with self.assertRaises(Problem):
                    claim(self.payload, self.request)
        with transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM houses").fetchone()[0], 3)

    def test_invitation_lifecycle(self):
        house = claim(self.payload, self.request)["houseId"]
        target = Request(
            {
                "type": "http",
                "scheme": "http",
                "server": ("localhost", 8000),
                "path": "/",
                "query_string": b"",
                "headers": [(b"cookie", b"house_session_8000=member-session")],
            }
        )
        with transaction(True) as db:
            db.execute(
                "INSERT INTO sessions VALUES (?, 'member',NULL,9999999999)",
                (digest("member-session"),),
            )

        def invitation():
            return invite(house, {"username": "member"}, self.request)["id"]

        inv = invitation()
        with self.assertRaises(Problem):
            accept(inv, self.request)
        revoke(house, inv, self.request)
        with self.assertRaises(Problem):
            accept(inv, target)
        expired = invitation()
        with transaction(True) as db:
            db.execute("UPDATE invitations SET expires=0 WHERE id=?", (expired,))
        with self.assertRaises(Problem):
            accept(expired, target)
        valid = invitation()
        self.assertEqual(accept(valid, target)["role"], "member")
        remove_member(house, "member", self.request)
        with self.assertRaises(Problem):
            accept(valid, target)
        self.assertEqual(accept(invitation(), target)["role"], "member")

    def test_discovery_waits_for_missing_or_ambiguous_template(self):
        house = claim(self.payload, self.request)["houseId"]
        with transaction(True) as db:
            spec = types_by_id(db, house)["floorLamp"]
            db.execute(
                "DELETE FROM capabilities WHERE houseId=? AND typeId='floorLamp'",
                (house,),
            )
            db.execute(
                "DELETE FROM furniture_types WHERE houseId=? AND typeId='floorLamp'",
                (house,),
            )
            db.execute(
                """UPDATE gateways SET inventory='[{"childId":"light","name":"落地灯","type":"floorLamp"}]' WHERE id='unit'"""
            )
            self.assertEqual(scan(db, house)["pending"][0]["types"], [])
            save_type(db, house, "custom-floor", spec)
            save_type(db, house, "another-floor", spec)
            pending = scan(db, house)["pending"][0]
            self.assertEqual(set(pending["types"]), {"custom-floor", "another-floor"})
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM devices WHERE houseId=?", (house,)
                ).fetchone()[0],
                0,
            )
            db.execute(
                "DELETE FROM capabilities WHERE houseId=? AND typeId='another-floor'",
                (house,),
            )
            db.execute(
                "DELETE FROM furniture_types WHERE houseId=? AND typeId='another-floor'",
                (house,),
            )
            self.assertEqual(scan(db, house)["pending"], [])
            self.assertEqual(scan(db, house)["pending"], [])
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM devices WHERE houseId=?", (house,)
                ).fetchone()[0],
                1,
            )

    def test_pending_read_and_ledger_project_active_binding(self):
        house = claim(self.payload, self.request)["houseId"]
        with transaction(True) as db:
            db.execute("""UPDATE gateways SET inventory=
                '[{"childId":"light","name":"现场灯","type":"lamp"}]' WHERE id='unit'""")
            pending = scan(db, house, register=False)
            self.assertEqual(items(db, house), [])
            self.assertEqual(pending["pending"][0]["childId"], "light")
            self.assertEqual(scan(db, house)["pending"], [])
            item = items(db, house)[0]
            self.assertTrue(item["connected"])
            self.assertTrue(item["enabled"])
            self.assertFalse(item["placed"])
            self.assertFalse(view(db, house, "admin")[0]["placed"])
            self.assertNotIn("connected", export_file(db, house)["items"][0])
            db.execute("UPDATE gateways SET seen=0 WHERE id='unit'")
            self.assertTrue(items(db, house)[0]["connected"])
            db.execute("UPDATE bindings SET active=0 WHERE houseId=?", (house,))
            self.assertFalse(items(db, house)[0]["connected"])

    def test_remap_from_missing_child_checks_expected_target_mapping(self):
        house = claim(self.payload, self.request)["houseId"]
        with transaction(True) as db:
            db.execute("""UPDATE gateways SET inventory='[
                {"childId":"original","name":"原灯","type":"lamp"},
                {"childId":"replacement","name":"新灯","type":"lamp"}]' WHERE id='unit'""")
            original, target = scan(db, house)["children"]
            db.execute("""UPDATE gateways SET inventory=
                '[{"childId":"replacement","name":"新灯","type":"lamp"}]' WHERE id='unit'""")
            db.execute("DELETE FROM mappings WHERE id=?", (target["mapping"],))
        request = dict(deviceId=original["deviceId"], previousMapping=original["mapping"],
                       childId=target["childId"], targetMapping=target["mapping"])
        with self.assertRaisesRegex(Problem, "目标映射已变更"):
            remap(request, self.request)
        request["targetMapping"] = None
        self.assertEqual(remap(request, self.request)["deviceId"], original["deviceId"])
        with transaction() as db:
            self.assertEqual(scan(db, house, register=False)["children"][0]["deviceId"], original["deviceId"])
