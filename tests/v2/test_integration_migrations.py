"""Both the demo registry and keeper branches shipped schema versions 6–8."""
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[2] / "backend-v2"
sys.path.insert(0, str(BACKEND))
import db


class IntegrationUpgrade(unittest.TestCase):
    def test_upgrade_both_histories(self):
        for lineage in ("keeper", "demo"):
            for version in range(5, 9):
                with self.subTest(lineage=lineage, version=version), tempfile.TemporaryDirectory() as tmp:
                    with patch.object(db, "PATH", Path(tmp) / "test.sqlite"):
                        self.check_upgrade(lineage, version)

    def check_upgrade(self, lineage, version):
        with closing(sqlite3.connect(db.PATH)) as con, con:
            for number in range(1, (version if lineage == "keeper" else 5) + 1):
                con.executescript((BACKEND / "migrations" / f"{number:03}.sql").read_text())
            con.execute("INSERT INTO users VALUES ('u','test','test',NULL)")
            con.execute("INSERT INTO homes VALUES ('h','晴川里','u','','Asia/Shanghai','暖阳','日常',1,0,1)")
            con.execute("INSERT INTO members VALUES ('h','u',1)")
            con.execute("INSERT INTO floor_plans VALUES ('h','rev','{}')")
            if lineage == "demo" and version >= 6:
                con.execute("CREATE TABLE demo_homes(phase TEXT PRIMARY KEY, home TEXT UNIQUE NOT NULL REFERENCES homes ON DELETE CASCADE)")
                con.execute("INSERT INTO demo_homes VALUES ('phase4','h')")
                con.execute("UPDATE homes SET name=?", ({6:"晴川里",7:"晴川里11-402",8:"晴川里 11-402"}[version],))
            if lineage == "keeper" and version >= 6:
                con.execute("INSERT INTO keeper_members(home,uid,seen) VALUES ('h','u',33)")
            con.execute(f"PRAGMA user_version={version}")
        db.migrate()
        db.migrate()
        with db.transaction() as con:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 10)
            self.assertEqual(con.one("SELECT name FROM homes JOIN demo_homes ON id=home WHERE phase='phase4'")["name"], "晴川里 11-402")
            self.assertEqual(con.one("SELECT revision FROM floor_plans")["revision"], "rev")
            self.assertEqual(con.rows("PRAGMA foreign_key_check"), [])
            if lineage == "keeper" and version >= 6:
                self.assertEqual(con.one("SELECT seen FROM keeper_members")["seen"], 33)
            con.execute("INSERT INTO keeper_selections VALUES ('h','u','test','[]')")
            con.execute("DELETE FROM homes WHERE id='h'")
            for table in ("keeper_selections", "keeper_members", "floor_plans", "demo_homes"):
                self.assertFalse(con.rows(f"SELECT * FROM {table}"))
