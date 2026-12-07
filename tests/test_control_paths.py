"""通过正式 HTTP 接口和独立网关的收发代码验收控制链。每项使用新的临时库。"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from http.cookiejar import CookieJar
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from backend.core.database import ROOT, initialize
from backend.services.policy import climate_decision
from gateway.simulator import Station


class ControlPaths(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        folder_path = Path(folder.name)
        self.database = folder_path / "acceptance.sqlite3"
        variables = patch.dict(
            os.environ,
            SMART_HOME_DB=str(self.database),
            SMART_HOME_GATEWAY_CONFIG=str(folder_path),
        )
        variables.start()
        self.addCleanup(variables.stop)

        server = subprocess.Popen(
            [sys.executable, "-m", "tests.live_server", "0"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(self.stop_server, server)
        self.base = "http://127.0.0.1:" + server.stdout.readline().strip()
        self.admin = build_opener(HTTPCookieProcessor(CookieJar()))
        self.member = build_opener(HTTPCookieProcessor(CookieJar()))
        for _ in range(100):
            try:
                self.api("GET", "session", expected=401)
                break
            except URLError:
                time.sleep(0.05)
        self.api("POST", "login", {"username": "admin", "password": "HomeAdmin123"})
        self.api(
            "POST",
            "login",
            {"username": "member", "password": "HomeMember123"},
            client=self.member,
        )
        self.station = Station(folder_path / "station.json", self.base)
        self.station.act({"action": "code"})
        self.api("POST", "house/gateway/replace", {"pairingCode": self.station.code})

    def stop_server(self, server):
        try:
            server.communicate(input="\n", timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.communicate()

    def api(self, method, path, payload=None, expected=200, client=None):
        request = Request(
            self.base + "/api/" + path,
            method=method,
            headers={"Content-Type": "application/json"},
            data=None if payload is None else json.dumps(payload).encode(),
        )
        try:
            response = (client or self.admin).open(request, timeout=4)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            self.assertEqual(response.status, expected, (path, body))
            return json.loads(body) if body else None

    def test_scene_definition_update_preserves_identity_and_checks_permissions(self):
        _, lamp = self.add("lamp")
        definition = {
            "name": "阅读",
            "actions": [{"deviceId": lamp["deviceId"], "values": {"brightness": 60}, "delay": 5}],
            "trigger": {"deviceId": lamp["deviceId"], "metric": "humidity", "above": 65},
        }
        scene = self.api("POST", "scenes", definition)["id"]
        route = "scenes/" + scene
        self.assertEqual(self.api("GET", route), dict(definition, id=scene))
        updated = dict(definition, name="晚间阅读", trigger=None)
        updated["actions"] = [{"deviceId": lamp["deviceId"], "values": {"brightness": 35}}]
        self.api("PUT", route, updated, expected=403, client=self.member)
        self.api("GET", route, expected=403, client=self.member)
        self.assertEqual(self.api("PUT", route, updated)["id"], scene)
        self.assertEqual(self.api("GET", route), dict(updated, id=scene))
        self.assertEqual(self.api("GET", "scenes"), [{"id": scene, "name": "晚间阅读"}])

    def query(self, sql):
        db = sqlite3.connect(self.database)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def add(self, kind, room="kids", snapshot=True):
        self.station.act({"action": "add", "type": kind})
        child = self.station.data["children"][-1]
        device = next(
            row
            for row in self.api("GET", "devices")
            if row["childId"] == child["childId"]
        )
        self.move(device, room)
        if snapshot:
            self.station.act({"action": "snapshot", "childId": child["childId"]})
        return child, device

    def move(self, device, room):
        self.api(
            "PUT",
            "furniture/" + device["itemId"],
            {
                "name": device["name"],
                "roomId": room,
                "x": 0,
                "y": 0,
                "angle": 0,
                "enabled": True,
                "placed": False,
            },
        )

    def command(self, device, rid, values, **options):
        return self.api(
            "POST",
            "devices/" + device["deviceId"] + "/commands",
            {"requestId": rid, "values": values},
            **options,
        )

    def scene(self, actions, trigger=None):
        payload = {"name": "验收场景", "actions": actions}
        if trigger:
            payload["trigger"] = trigger
        return self.api("POST", "scenes", payload)["id"]

    def run_scene(self, scene, **options):
        return self.api("POST", "scenes/" + scene + "/runs", {}, **options)

    def result(self, run, expected):
        for _ in range(30):
            rows = self.api("GET", "scene-runs/" + run)["actions"]
            if [row["status"] for row in rows] == expected:
                return rows
            time.sleep(0.05)
        self.fail(f"场景动作 {rows}，期望 {expected}")

    def test_block_reject_timeout_and_confirmed_state(self):
        fridge, dev = self.add("fridge", snapshot=False)
        self.command(dev, "before-snapshot", {"eco": True}, expected=409)
        self.station.act({"action": "snapshot", "childId": fridge["childId"]})
        self.command(dev, "read-only", {"fridgeReading": 3}, expected=403)
        self.command(dev, "ungranted", {"eco": True}, expected=403, client=self.member)
        self.command(dev, "out-of-range", {"temperature": 100}, expected=422)
        self.station.tick()
        self.assertEqual(fridge["deliveries"], 0)
        self.assertEqual(self.query("SELECT count(*) FROM commands"), [(0,)])

        scene = self.scene([{"deviceId": dev["deviceId"], "values": {"eco": True}}])
        self.station.act({"action": "reject-next", "childId": fridge["childId"]})
        run = self.run_scene(scene)["id"]
        self.station.tick()
        self.result(run, ["failed"])
        self.assertEqual((fridge["deliveries"], fridge["executions"]), (1, 0))
        self.station.act({"action": "silent-next", "childId": fridge["childId"]})
        accepted = self.command(dev, "missing-receipt", {"eco": True})
        self.assertEqual(accepted["status"], "pending")
        self.station.tick()
        receipt_path = "devices/" + dev["deviceId"] + "/commands/missing-receipt"
        self.assertEqual(self.api("GET", receipt_path)["status"], "sent")
        self.command(dev, "never-delivered", {"eco": True})
        for _ in range(100):
            if self.api("GET", receipt_path)["status"] == "timeout":
                break
            time.sleep(0.1)
        self.assertEqual(self.api("GET", receipt_path)["status"], "timeout")
        # 在下一个 poll 之前，两条请求分别过期；只有已经下发的一条可标为未确认。
        for _ in range(20):
            waiting = self.api(
                "GET", "devices/" + dev["deviceId"] + "/commands/never-delivered"
            )
            if waiting["status"] == "denied":
                break
            time.sleep(0.05)
        self.assertEqual(waiting["status"], "denied")
        self.assertEqual((fridge["deliveries"], fridge["executions"]), (2, 0))
        self.assertFalse(self.api("GET", "devices")[0]["values"]["eco"])
        self.assertEqual(
            self.command(dev, "confirmed", {"eco": True})["status"], "pending"
        )
        self.station.tick()
        replay = self.command(dev, "confirmed", {"eco": True})
        self.assertEqual(replay["status"], "ok")
        self.assertEqual((fridge["deliveries"], fridge["executions"]), (3, 1))

    def test_delayed_scene_rechecks_member_access(self):
        lamp, dev = self.add("lamp")
        scene = self.scene(
            [{"deviceId": dev["deviceId"], "values": {"power": True}, "delay": 0.7}]
        )
        self.api(
            "POST", "grants", {"username": "member", "kind": "scene", "target": scene}
        )
        self.run_scene(scene, client=self.member, expected=403)
        grant = self.api(
            "POST",
            "grants",
            {"username": "member", "kind": "device", "target": dev["deviceId"]},
        )
        run = self.run_scene(scene, client=self.member)["id"]
        self.result(run, ["waiting"])
        self.api("DELETE", "grants/" + grant["id"], expected=204)
        self.result(run, ["denied"])
        self.station.tick()
        self.assertEqual((lamp["deliveries"], lamp["executions"]), (0, 0))

    def test_sample_source_room_and_automatic_trigger(self):
        lamp, dev = self.add("lamp")
        self.scene(
            [{"deviceId": dev["deviceId"], "values": {"power": True}}],
            {"deviceId": dev["deviceId"], "metric": "temperature", "above": 28},
        )

        def reading(value):
            self.station.act(
                {
                    "action": "sample",
                    "childId": lamp["childId"],
                    "values": {"temperature": value},
                }
            )

        reading(27)
        self.assertEqual(self.query("SELECT count(*) FROM scene_runs"), [(0,)])
        self.station.act({"action": "hold-sample", "childId": lamp["childId"]})
        packet = self.station.held["sample"]
        self.assertEqual(
            set(packet), {"childId", "connection", "seq", "sampleToken", "values"}
        )
        self.move(dev, "living")
        with self.assertRaises(ValueError):
            self.station.act({"action": "release-sample"})
        reading(29)
        self.station.tick()
        self.assertEqual(lamp["executions"], 1)
        self.assertEqual(
            self.query("SELECT houseId,roomId,deviceId FROM samples ORDER BY id"),
            [("home", "kids", dev["deviceId"]), ("home", "living", dev["deviceId"])],
        )
        self.station.act({"action": "hold-sample", "childId": lamp["childId"]})
        self.station.act({"action": "release-sample"})
        self.assertEqual(
            self.station.send("sample", **self.station.held["sample"]),
            {"accepted": False},
        )
        self.assertEqual(self.query("SELECT count(*) FROM scene_runs"), [(2,)])
        self.station.act({"action": "disconnect"})
        self.station.act({"action": "reconnect"})
        current_connection = self.station.connection
        with self.assertRaises(ValueError):
            self.station.act({"action": "release-sample"})
        self.assertEqual(self.station.connection, current_connection)
        with self.assertRaises(ValueError):
            reading(40)
        self.assertEqual(self.query("SELECT count(*) FROM samples"), [(3,)])

    def test_old_sample_after_same_connection_remap(self):
        _first, dev = self.add("lamp")
        second, spare = self.add("lamp")
        self.station.act({"action": "hold-sample", "childId": second["childId"]})
        original = self.station.connection
        self.api(
            "POST",
            "house/gateway/remap",
            {
                "deviceId": dev["deviceId"],
                "previousMapping": dev["mapping"],
                "childId": second["childId"],
                "targetMapping": spare["mapping"],
            },
        )
        self.station.act({"action": "snapshot", "childId": second["childId"]})
        self.assertEqual(self.station.connection, original)
        with self.assertRaises(ValueError):
            self.station.act({"action": "release-sample"})
        self.assertEqual(self.query("SELECT count(*) FROM samples"), [(0,)])
        self.station.act({"action": "sample", "childId": second["childId"]})
        self.assertEqual(
            self.query("SELECT roomId,deviceId FROM samples"),
            [("kids", dev["deviceId"])],
        )

    def test_room_climate_uses_confirmed_sensor_and_keeps_independent_action(self):
        sensor, lamp = self.add("lamp")
        actuator, ac = self.add("airConditioner")
        scene = self.scene(
            [
                {"deviceId": lamp["deviceId"], "values": {"power": True}},
                {
                    "deviceId": ac["deviceId"],
                    "climate": {"season": "summer", "outdoor": 35},
                },
            ]
        )
        run = self.run_scene(scene)["id"]
        self.station.tick()
        rows = self.result(run, ["ok", "skipped"])
        self.assertIn("缺少室温、湿度", rows[1]["reason"])
        self.station.act(
            {
                "action": "sample",
                "childId": sensor["childId"],
                "values": {"temperature": 32, "humidity": 75},
            }
        )
        run = self.run_scene(scene)["id"]
        self.station.tick()
        rows = self.result(run, ["ok", "ok"])
        self.assertIn("目标 26 ℃", rows[1]["reason"])
        self.assertEqual(actuator["values"]["roomTemperature"], 26)
        self.assertEqual(actuator["values"]["acMode"], "制冷")
        self.assertTrue(actuator["values"]["power"])
        self.move(lamp, "living")
        run = self.run_scene(scene)["id"]
        self.station.tick()
        self.result(run, ["ok", "skipped"])
        self.assertEqual(actuator["executions"], 1)

    def test_room_climate_merges_latest_values_from_valid_sources(self):
        sensor, _lamp = self.add("lamp")
        second, fridge = self.add("fridge")
        _actuator, ac = self.add("airConditioner")
        scene = self.scene(
            [
                {
                    "deviceId": ac["deviceId"],
                    "climate": {"season": "summer", "outdoor": 30},
                }
            ]
        )

        def reading(child, values):
            self.station.act(
                {"action": "sample", "childId": child["childId"], "values": values}
            )

        def check_reason(expected_status, reason):
            run = self.run_scene(scene)["id"]
            self.station.tick()
            rows = self.result(run, [expected_status])
            self.assertIn(reason, rows[0]["reason"])

        reading(sensor, {"temperature": 28})
        reading(sensor, {"humidity": 50})
        check_reason("ok", "室内 28 ℃、室外 30 ℃、湿度 50%，制冷目标 27 ℃")
        reading(second, {"humidity": 80})
        reading(sensor, {"temperature": 32})
        check_reason("ok", "室内 32 ℃、室外 30 ℃、湿度 80%，制冷目标 25 ℃")
        self.move(fridge, "living")
        check_reason("ok", "室内 32 ℃、室外 30 ℃、湿度 50%，制冷目标 26 ℃")
        self.station.act({"action": "child-online", "childId": sensor["childId"]})
        self.station.act({"action": "child-online", "childId": sensor["childId"]})
        self.station.act({"action": "snapshot", "childId": sensor["childId"]})
        reading(sensor, {"temperature": 28})
        check_reason("skipped", "缺少湿度")


class PolicyAndMigration(unittest.TestCase):
    def test_climate_targets_stopping_band_and_missing_readings(self):
        for season, indoor, outdoor, humidity, target in [
            ("summer", 28, 30, 50, 27),
            ("summer", 32, 35, 75, 26),
            ("winter", 14, 0, 40, 21),
            ("winter", 17, 7, 55, 20),
        ]:
            decision, _ = climate_decision(
                {"season": season, "outdoor": outdoor},
                {"temperature": indoor, "humidity": humidity},
                False,
            )
            self.assertEqual(decision["roomTemperature"], target)
        for indoor, previous, expected in [
            (27, False, True),
            (26.5, True, True),
            (26.5, False, False),
            (26, True, False),
        ]:
            decision, _ = climate_decision(
                {"season": "summer", "fixedTarget": 26, "outdoor": 30},
                {"temperature": indoor, "humidity": 70},
                previous,
            )
            self.assertEqual(decision["power"], expected)
        for season in ["spring", "autumn"]:
            self.assertIsNone(climate_decision({"season": season}, {}, True)[0])
        self.assertIn("室外温度", climate_decision({"season": "summer"}, {}, True)[1])

    def test_old_database_preserves_unknown_room(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.sqlite3"
            db = sqlite3.connect(path)
            try:
                db.execute("""CREATE TABLE samples(id INTEGER PRIMARY KEY,houseId TEXT,mapping TEXT,
                           connection TEXT,seq INTEGER,data TEXT,UNIQUE(mapping,connection,seq))""")
                db.execute(
                    """INSERT INTO samples VALUES (1,'home','old','old-connection',12,'{"temperature":20}')"""
                )
                db.commit()
            finally:
                db.close()
            with patch.dict(os.environ, SMART_HOME_DB=str(path)):
                initialize()
                initialize()
            db = sqlite3.connect(path)
            try:
                self.assertEqual(
                    db.execute(
                        "SELECT houseId,roomId,deviceId,seq FROM samples"
                    ).fetchall(),
                    [("home", None, None, 12)],
                )
            finally:
                db.close()
