import copy
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from backend.core.database import initialize, save_type, transaction, types_by_id
from backend.services.ledger import export_file, import_file
from backend.models.validation import CATALOG, Problem, template


class LedgerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, SMART_HOME_DB=str(Path(temp.name) / "ledger.db"))
        env.start()
        self.addCleanup(env.stop)
        initialize()
        with transaction() as db:
            self.templates = types_by_id(db, "home")
        self.data = {
            "format": "furniture-ledger",
            "version": 1,
            "coordinateSystem": "top-left-grid",
            "roomRefs": {"kids": "儿童房"},
            "typeRefs": {"lamp": self.templates["lamp"]},
            "items": [
                {
                    "itemId": "i-a",
                    "deviceId": "d-a",
                    "name": "测试",
                    "roomId": "kids",
                    "typeId": "lamp",
                    "x": 12,
                    "y": 8,
                    "angle": 90,
                    "placed": True,
                    "enabled": False,
                }
            ],
        }
        self.data["items"].append(
            dict(self.data["items"][0], itemId="i-b", deviceId="d-b", name="对照")
        )

    def load(self, source):
        with transaction(True) as db:
            return import_file(db, "home", source)

    def snapshot(self):
        with transaction() as db:
            return export_file(db, "home")

    def test_appendix_c_imports_the_exported_desk(self):
        root = Path(__file__).resolve().parents[1]
        guide = root / "docs/开发设计/03-详细设计说明书（第一轮）.docx"
        with ZipFile(guide) as archive:
            body = ElementTree.fromstring(archive.read("word/document.xml"))
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        for paragraph in body.iter(w + "p"):
            paragraphs.append("".join(node.text or "" for node in paragraph.iter(w + "t")))
        text = "\n".join(paragraphs)
        start = re.search(r'\{\s*"format"\s*:\s*"furniture-ledger"', text)
        self.assertIsNotNone(start, "附录 C 应包含可复制的台账 JSON")
        example, _ = json.JSONDecoder().raw_decode(text[start.start():])
        sample = json.loads((root / "docs/验收/第一轮/四件物品.json").read_text(encoding="utf-8"))
        desk = next(item for item in sample["items"] if item["typeId"] == "desk")
        self.assertEqual(example["typeRefs"]["desk"], sample["typeRefs"]["desk"])
        self.assertEqual(example["items"], [desk])
        self.assertEqual(self.load(example), {"count": 1})
        self.assertEqual(self.snapshot()["items"], [desk])

    def rejected(self, source, status, row):
        before = self.snapshot()
        with self.assertRaises(Problem) as err:
            self.load(source)
        self.assertEqual(err.exception.status, status)
        self.assertEqual(err.exception.detail["row"], row)
        self.assertEqual(before, self.snapshot())

    def test_catalog_and_capability_rules(self):
        self.assertEqual(len(CATALOG), len(self.templates))
        for spec in self.templates.values():
            self.assertEqual(template(spec), spec)
        cap = self.templates["lamp"]["capabilities"][0]
        enum = self.templates["airConditioner"]["capabilities"][2]
        readonly = self.templates["fridge"]["capabilities"][-1]
        for bad in [
            [dict(cap, key="missing")],
            [cap, cap],
            [dict(enum, options=[])],
            [dict(enum, options=[enum["options"][0]] * 2)],
            [dict(readonly, access="readWrite")],
            [dict(readonly, min=5, max=-5)],
            [dict(readonly, unit="米")],
        ]:
            with self.subTest(bad=bad), self.assertRaises(Problem):
                template(dict(self.templates["lamp"], capabilities=bad))

    def test_missing_refs_and_duplicate_ids_roll_back(self):
        self.load(self.data)
        for changes, status in [
            ({"roomId": "absent"}, 422),
            ({"typeId": "absent"}, 422),
            ({"itemId": "i-a"}, 409),
            ({"deviceId": "d-a"}, 409),
            ({"deviceId": "another"}, 409),
            ({"itemId": "new"}, 409),
            ({"confirmedValue": 75}, 422),
        ]:
            data = copy.deepcopy(self.data)
            data["items"][0]["name"] = "回滚检查"
            data["items"][1].update(changes)
            self.rejected(data, status, 2)

    def test_unique_equivalent_refs_and_ambiguity(self):
        data = copy.deepcopy(self.data)
        data["roomRefs"] = {"source-room": "儿童房"}
        data["typeRefs"] = {"source-type": self.templates["lamp"]}
        for row in data["items"]:
            row.update(roomId="source-room", typeId="source-type")
        self.load(data)
        row = self.snapshot()["items"][0]
        self.assertEqual(
            (row["roomId"], row["typeId"], row["itemId"], row["deviceId"]),
            ("kids", "lamp", "i-a", "d-a"),
        )
        with transaction(True) as db:
            save_type(db, "home", "same-definition", self.templates["lamp"])
        self.rejected(data, 422, 1)
        self.load(self.data)  # 同编号且定义相同者优先
        with transaction(True) as db:
            db.execute("INSERT INTO rooms VALUES ('home','kids-2','儿童房')")
        data["typeRefs"] = self.data["typeRefs"]
        for row in data["items"]:
            row["typeId"] = "lamp"
        self.rejected(data, 422, 1)

    def test_placement_soft_delete_and_unrelated_rows(self):
        self.load(self.data)
        self.assertFalse(self.snapshot()["items"][0]["placed"])
        with transaction(True) as db:
            db.execute("UPDATE furniture SET placed=1 WHERE itemId='i-a'")
        partial = copy.deepcopy(self.data)
        partial["items"] = partial["items"][:1]
        partial["items"][0].update(name="新名称", placed=False)
        self.load(partial)
        rows = self.snapshot()["items"]
        self.assertTrue(rows[0]["placed"])
        self.assertFalse(rows[0]["enabled"])
        self.assertEqual(rows[1]["name"], "对照")
        partial["items"][0]["x"] += 1
        self.rejected(partial, 409, 1)
        with transaction(True) as db:
            db.execute(
                "UPDATE furniture SET removedAt=CURRENT_TIMESTAMP WHERE itemId='i-b'"
            )
        self.rejected(self.data, 409, 2)
        partial["items"] = [dict(self.data["items"][1], itemId="new-item")]
        self.rejected(partial, 409, 1)

    def test_database_write_failure_is_atomic(self):
        with transaction(True) as db:
            db.execute("""CREATE TRIGGER simulated_failure BEFORE INSERT ON devices
                          WHEN NEW.deviceId='d-b' BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaises(Problem) as err:
            self.load(self.data)
        self.assertEqual((err.exception.status, err.exception.detail["row"]), (503, 2))
        self.assertEqual(self.snapshot()["items"], [])
        with transaction() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM devices").fetchone()[0], 0
            )


if __name__ == "__main__":
    unittest.main()
