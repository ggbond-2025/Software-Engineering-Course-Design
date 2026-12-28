import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from fastapi import Request, Response

from backend.api.auth import digest
from backend.api.automation import add_scene_examples
from backend.api.houses import export_layout, import_layout, import_reference_layout, layout
from backend.api.houses import preview_reference_layout, save_layout
from backend.core.database import initialize, transaction
from backend.models.validation import Problem
from backend.services.ledger import insert_item, items


class ReferenceLayoutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, SMART_HOME_DB=str(Path(temp.name) / "layout.db"))
        env.start()
        self.addCleanup(env.stop)
        initialize()
        with transaction(True) as db:
            db.execute(
                "INSERT INTO sessions VALUES (?, 'admin', 'home', 9999999999)",
                (digest("test"),),
            )

    def request(self, tag=None):
        headers = [(b"cookie", b"house_session_8000=test")]
        if tag:
            headers.append((b"if-match", tag.encode()))
        return Request({
            "type": "http", "scheme": "http", "server": ("localhost", 8000),
            "path": "/", "query_string": b"", "headers": headers,
        })

    def preview(self):
        response = Response()
        value = preview_reference_layout("home", self.request(), response)
        return value, response.headers["etag"]

    def submit(self, preview=None, selections=None):
        if preview is None:
            preview = self.preview()
        value, tag = preview
        body = {"validationToken": value["validationToken"], "selections": selections or {}}
        return import_reference_layout("home", self.request(tag), Response(), body)

    def test_scene_examples_use_current_slots_preserve_edits_and_never_run(self):
        with self.assertRaises(Problem) as missing:
            add_scene_examples(self.request())
        self.assertEqual(missing.exception.status, 409)
        self.submit()
        self.assertEqual(len(add_scene_examples(self.request())["unavailable"]), 5)
        with transaction(True) as db:
            db.execute("INSERT INTO gateways VALUES ('g','conn',9999999999,NULL,NULL,'[]')")
            db.execute("INSERT INTO bindings VALUES ('bind','home','g',1)")
            db.execute("""INSERT INTO mappings(id,binding,childId,deviceId)
                          SELECT deviceId,'bind',itemId,deviceId FROM devices WHERE houseId='home'""")
            db.execute("UPDATE furniture SET enabled=0 WHERE itemId='reference-living-curtain'")
            db.execute("UPDATE furniture SET name='改名后的客厅灯' WHERE itemId='reference-living-light'")
        result = add_scene_examples(self.request())
        self.assertEqual(result["unavailable"], ["客厅观影"])
        self.assertEqual(len(result["added"]), 4)
        with transaction(True) as db:
            db.execute("UPDATE furniture SET enabled=1 WHERE itemId='reference-living-curtain'")
            scene = db.execute("SELECT * FROM scenes WHERE name='家长回家'").fetchone()
            actions = json.loads(scene["actions"])
            lamp = db.execute("SELECT deviceId FROM devices WHERE itemId='reference-living-light'").fetchone()[0]
            self.assertEqual(actions[0], {"deviceId": lamp, "values": {"power": True, "brightness": 80}})
            self.assertEqual(actions[1]["climate"], {"season": "summer"})
            actions[0]["values"]["brightness"] = 45
            db.execute("UPDATE scenes SET actions=? WHERE id=?", (json.dumps(actions), scene["id"]))
        self.assertEqual(add_scene_examples(self.request())["added"], ["客厅观影"])
        self.assertEqual(add_scene_examples(self.request())["added"], [])
        with transaction(True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM scenes WHERE houseId='home'").fetchone()[0], 5)
            updated = db.execute("SELECT actions FROM scenes WHERE id=?", (scene["id"],)).fetchone()
            self.assertEqual(json.loads(updated[0]), actions)
            for table in ("scene_runs", "commands", "triggers", "scene_timers", "household_plans"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
            db.execute("UPDATE sessions SET username='member'")
        with self.assertRaises(Problem) as denied:
            add_scene_examples(self.request())
        self.assertEqual(denied.exception.status, 403)

    def test_full_reference_layout_roundtrip_without_gateway_state(self):
        preview = self.preview()
        self.assertEqual(preview[0]["counts"], dict(rooms=6, openings=11, items=28, reused=0, created=28, returned=0))
        result = self.submit(preview)
        self.assertEqual(len(result["roomOutlines"]), 6)
        self.assertEqual(len(result["openings"]), 11)
        self.assertEqual(len(result["placements"]), 28)
        self.assertFalse(result.get("referenceItems"))
        self.assertEqual(len(set(result["referenceSlots"].values())), 28)
        by_id = {row["id"]: row for row in result["openings"]}
        self.assertEqual(by_id["entry-door"]["lockItemId"], result["referenceSlots"]["entry-lock"])
        self.assertEqual(by_id["study-door"]["lockItemId"], result["referenceSlots"]["study-lock"])
        curtain = next(row for row in result["placements"] if row["itemId"] == result["referenceSlots"]["child-curtain"])
        self.assertEqual((curtain["x"], curtain["y"], curtain["openingId"]), (33, 3, "child-window"))
        with transaction() as db:
            records = items(db, "home")
            self.assertEqual(sum(bool(row["deviceId"]) for row in records), 17)
            self.assertEqual(db.execute("SELECT count(*) FROM commands").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM mappings").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM state_logs").fetchone()[0], 0)
        self.assertEqual(self.submit()["referenceSlots"], result["referenceSlots"])
        data = export_layout("home", self.request())
        with transaction(True) as db:
            db.execute("UPDATE sessions SET houseId='copy'")
        loaded = import_layout("copy", data, self.request())
        self.assertEqual(loaded["referenceSlots"], result["referenceSlots"])
        self.assertEqual(loaded["placements"], result["placements"])
        with transaction() as db:
            self.assertEqual(len(items(db, "copy")), 28)
            self.assertEqual(db.execute("SELECT count(*) FROM mappings").fetchone()[0], 0)

    def test_layout_exchange_identifies_bad_references_and_rolls_back(self):
        self.submit()
        source = export_layout("home", self.request())
        with transaction(True) as db:
            db.execute("UPDATE sessions SET houseId='copy'")
        before = export_layout("copy", self.request())
        doors = [index for index, entry in enumerate(source["layout"]["openings"])
                 if entry.get("lockItemId")]
        checks = (
            ("openings", doors[1], "wallId", "missing-wall"),
            ("openings", doors[1], "lockItemId", "missing-lock"),
            ("openings", doors[1], "lockItemId",
             source["layout"]["openings"][doors[0]]["lockItemId"]),
            ("placements", 1, "itemId", "missing-item"),
        )
        for section, index, field, value in checks:
            with self.subTest(section=section, index=index, field=field, value=value):
                data = deepcopy(source)
                data["layout"][section][index][field] = value
                with self.assertRaises(Problem) as caught:
                    import_layout("copy", data, self.request())
                self.assertEqual(caught.exception.status, 422)
                self.assertEqual(caught.exception.detail["field"], field)
                self.assertIn(f"第 {index + 1} 条", caught.exception.detail["message"])
                self.assertEqual(export_layout("copy", self.request()), before)

    def test_clear_undo_and_deleted_sample_do_not_duplicate_objects(self):
        first = self.submit()
        old_item_id = first["referenceSlots"]["living-sofa"]
        clear = dict(first, walls=[], openings=[], roomOutlines=[], placements=[])
        self.assertEqual(save_layout("home", clear, self.request(), Response())["referenceSlots"], first["referenceSlots"])
        self.assertEqual(self.submit()["referenceSlots"], first["referenceSlots"])
        with transaction(True) as db:
            db.execute("UPDATE furniture SET removedAt=CURRENT_TIMESTAMP WHERE itemId=?", (old_item_id,))
        second = self.submit()
        self.assertNotEqual(second["referenceSlots"]["living-sofa"], old_item_id)
        self.assertEqual(self.submit()["referenceSlots"], second["referenceSlots"])
        with transaction() as db:
            self.assertEqual(len(items(db, "home")), 28)
        saved = save_layout("home", clear, self.request(), Response())
        self.assertEqual(saved["placements"], [])
        self.assertEqual(saved["referenceSlots"], second["referenceSlots"])

    def test_connected_reuse_requires_current_explicit_unique_choice(self):
        with transaction(True) as db:
            db.execute("INSERT INTO gateways VALUES ('g','conn',9999999999,NULL,NULL,'[]')")
            db.execute("INSERT INTO bindings VALUES ('bind','home','g',1)")
            insert_item(db, "home", "lamp", "physical-lamp", "lamp-device",
                        dict(name="实际灯", roomId=None, x=0, y=0, angle=0, placed=False, enabled=False))
            db.execute("INSERT INTO mappings(id,binding,childId,deviceId) VALUES ('m1','bind','child','lamp-device')")
        preview = self.preview()
        slot = next(row for row in preview[0]["items"] if row["sampleId"] == "living-light")
        self.assertIsNone(slot["itemId"])
        candidate = slot["candidates"][0]
        self.assertEqual(candidate["itemId"], "physical-lamp")
        choice = {key: candidate[key] for key in ("itemId", "mapping")}
        with self.assertRaises(Problem):
            self.submit(preview, {"living-light": choice, "master-light": choice})
        with transaction(True) as db:
            db.execute("UPDATE mappings SET id='m2' WHERE id='m1'")
        with self.assertRaises(Problem):
            self.submit(preview, {"living-light": choice})
        self.assertEqual(layout("home", self.request(), Response())["placements"], [])
        choice["mapping"] = "m2"
        result = self.submit(selections={"living-light": choice})
        self.assertEqual(result["referenceSlots"]["living-light"], "physical-lamp")
        self.assertEqual(self.submit()["referenceSlots"], result["referenceSlots"])
        with transaction() as db:
            row = items(db, "home", item_id="physical-lamp")[0]
            self.assertEqual((row["name"], row["deviceId"], row["enabled"]), ("实际灯", "lamp-device", False))
            self.assertEqual(row["roomId"], next(room["roomId"] for room in result["rooms"] if room["name"] == "客厅"))
            self.assertEqual(db.execute("SELECT id FROM mappings").fetchone()[0], "m2")

    def test_deleted_reused_slot_does_not_reactivate_previous_placeholder(self):
        original = self.submit()["referenceSlots"]["living-light"]
        with transaction(True) as db:
            db.execute("INSERT INTO gateways VALUES ('g','conn',9999999999,NULL,NULL,'[]')")
            db.execute("INSERT INTO bindings VALUES ('bind','home','g',1)")
            insert_item(db, "home", "lamp", "physical-lamp", "lamp-device",
                        dict(name="实际灯", roomId=None, x=0, y=0, angle=0, placed=False, enabled=True))
            db.execute("INSERT INTO mappings(id,binding,childId,deviceId) VALUES ('m1','bind','child','lamp-device')")
        self.submit(selections={"living-light": {"itemId": "physical-lamp", "mapping": "m1"}})
        with transaction(True) as db:
            self.assertFalse(items(db, "home", item_id=original)[0]["placed"])
            db.execute("UPDATE furniture SET removedAt=CURRENT_TIMESTAMP WHERE itemId='physical-lamp'")
        result = self.submit()
        self.assertNotIn(result["referenceSlots"]["living-light"], (original, "physical-lamp"))
        with transaction() as db:
            self.assertFalse(items(db, "home", item_id=original)[0]["placed"])

    def test_missing_template_and_storage_failure_roll_back(self):
        with transaction(True) as db:
            db.execute("INSERT INTO retired_types VALUES ('home','fridge')")
        with self.assertRaises(Problem) as missing:
            self.submit()
        self.assertIn("厨房冰箱", json.dumps(missing.exception.detail, ensure_ascii=False))
        with transaction(True) as db:
            self.assertEqual(items(db, "home"), [])
            self.assertEqual(db.execute("SELECT count(*) FROM layouts").fetchone()[0], 0)
            db.execute("DELETE FROM retired_types")
            db.execute("""CREATE TRIGGER fail_reference BEFORE INSERT ON furniture
                        WHEN NEW.typeId='fridge' BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaises(Problem):
            self.submit()
        with transaction() as db:
            self.assertEqual(items(db, "home"), [])
            self.assertEqual(db.execute("SELECT count(*) FROM layouts").fetchone()[0], 0)
