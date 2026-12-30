"""通过正式 HTTP 接口和独立网关的收发代码验收控制链。每项使用新的临时库。"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from http.cookiejar import CookieJar
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from backend.core.database import ROOT, initialize
from backend.services.policy import climate_decision
from gateway.simulator import Station, StationPool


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

        self.start_server()
        self.station = Station(folder_path / "station.json", self.base)
        self.station.act({"action": "code"})
        self.api("POST", "house/gateway/replace", {"pairingCode": self.station.code})

    def start_server(self):
        server = subprocess.Popen(
            [sys.executable, "-m", "tests.live_server", "0"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.server = server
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

    def stop_server(self, server):
        if server.poll() is not None:
            return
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

    def test_item_notes_are_searchable_and_only_change_the_selected_record(self):
        _, lamp = self.add('lamp')
        _, other = self.add('lamp')
        key = lamp['itemId']
        route = 'furniture/' + key
        old = next(r for r in self.api('GET', 'furniture')['items'] if r['itemId'] == key)
        change = {'previous': {'name': old['name'], 'note': ''}, 'name': '阅读灯', 'note': '  窗边 A1  '}
        self.api('PATCH', route, change, client=self.member, expected=403)
        self.api('PATCH', route, dict(change, note='a'*81), expected=422)
        self.api('PATCH', route, change)
        self.api('PATCH', route, dict(change, note='different'), expected=409)
        match, = self.api('GET', 'furniture?keyword=a1', client=self.member)['items']
        self.assertEqual(match, dict(old, name='阅读灯', note='窗边 A1'))
        self.assertEqual({d['deviceId']: d['note'] for d in self.api('GET', 'devices')},
                         {lamp['deviceId']: '窗边 A1', other['deviceId']: ''})
        fields = {k: match[k] for k in ('name', 'roomId', 'x', 'y', 'angle', 'placed', 'enabled')}
        self.assertEqual(self.api('PUT', route, fields)['note'], '窗边 A1')
        exported = self.api('GET', 'furniture/export')
        self.api('PATCH', route, {'previous': {'name': '阅读灯', 'note': '窗边 A1'}, 'name': '阅读灯', 'note': ''})
        self.assertFalse(self.api('GET', 'furniture?keyword=a1')['items'])
        self.api('POST', 'furniture/import', exported)
        self.assertEqual(self.api('GET', 'furniture?keyword=a1')['items'], [match])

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
        self.assertEqual(self.api('GET', route + '/targets')['actions'], definition['actions'])
        self.api('GET', route + '/targets', expected=403, client=self.member)
        self.assertEqual(self.api('GET', route + '/runs'), [])
        updated = dict(definition, name="晚间阅读", trigger=None)
        updated["actions"] = [{"deviceId": lamp["deviceId"], "values": {"brightness": 35}}]
        self.api("PUT", route, updated, expected=403, client=self.member)
        self.api("GET", route, expected=403, client=self.member)
        self.assertEqual(self.api("PUT", route, updated)["id"], scene)
        self.assertEqual(self.api("GET", route), dict(updated, id=scene))
        self.assertEqual(self.api("GET", "scenes"), [{"id": scene, "name": "晚间阅读"}])

    def test_new_configuration_requires_placed_and_mapped_devices(self):
        child, mapped = self.add("lamp", snapshot=False)
        unlinked = self.api("POST", "furniture", {
            "name": "仅在图上", "typeId": "lamp", "roomId": "kids", "x": 1, "y": 1, "placed": True,
        }, expected=201)
        room_url = "house/rooms/kids/environment"

        def config(device, expected):
            device_id = device["deviceId"]
            self.api("POST", "grants", {"username": "member", "kind": "device", "target": device_id}, expected=expected)
            self.api("PUT", room_url, {"lights": [device_id]}, expected=expected)
            return self.api("POST", "scenes", {"name": "设备资格", "actions": [
                {"deviceId": device_id, "values": {"power": True}},
            ]}, expected=expected)

        config(unlinked, 409)
        self.move(mapped, "kids", placed=False)
        config(mapped, 409)
        self.move(mapped, "kids")
        scene = config(mapped, 200)["id"]
        self.station.act({"action": "snapshot", "childId": child["childId"]})
        run = self.run_scene(scene)["id"]
        self.move(mapped, "kids", placed=False)
        self.station.tick()
        self.result(run, ["denied"])
        self.assertEqual(child["deliveries"], 0)
        self.assertEqual(self.api("GET", room_url)["rules"]["lights"], [mapped["deviceId"]])
        self.api("PUT", room_url, {"lights": []})

    def test_room_policy_does_not_follow_a_relocated_source_or_target(self):
        source, sensor = self.add("lamp")
        target, device = self.add("lamp", "living")
        actions = [{"deviceId": device["deviceId"], "values": {"power": True}, "delay": 0.7}]
        trigger = {"deviceId": sensor["deviceId"], "metric": "temperature", "above": 28, "roomId": "kids"}
        data = {"name": "儿童房策略", "actions": actions, "trigger": trigger}
        self.api("POST", "scenes", data, expected=409)
        self.move(device, "kids")
        scene = self.api("POST", "scenes", data)["id"]
        self.assertEqual(self.api("GET", "scenes/" + scene)["trigger"], trigger)
        self.station.act({"action": "sample", "childId": source["childId"], "values": {"temperature": 32}})
        run = self.query("SELECT id FROM scene_runs WHERE sceneId=?", (scene,))[0][0]
        self.move(device, "living")
        self.result(run, ["denied"])
        self.station.tick()
        self.assertEqual(target["deliveries"], 0)
        policies = self.api("GET", "house/rooms/kids/environment")["policies"]
        self.assertEqual(policies[0]["id"], scene)
        self.assertIn("执行目标", policies[0]["issue"])
        self.move(sensor, "living")
        self.assertIn("读数来源", self.api("GET", "house/rooms/kids/environment")["policies"][0]["issue"])
        self.assertEqual(self.api("GET", "house/rooms/living/environment")["policies"], [])
        self.api("DELETE", "scenes/" + scene + "/trigger", expected=204)

    def test_same_room_replacement_invalidates_old_samples_not_unchanged_geometry(self):
        sensor, device = self.add("lamp")
        room_url = "house/rooms/kids/environment"
        floor_url = "houses/home/layout"
        floor = self.api("GET", floor_url)

        def report(value):
            self.station.act({"action": "sample", "childId": sensor["childId"], "values": {"temperature": value}})

        def revision():
            return self.query("SELECT roomRevision FROM furniture WHERE houseId='home' AND itemId=?", (device["itemId"],))[0][0]

        report(30)
        original = revision()
        self.api("PUT", floor_url, floor)
        self.assertEqual(revision(), original)
        self.assertEqual(self.api("GET", room_url)["readings"]["temperature"], 30)
        self.station.act({"action": "hold-sample", "childId": sensor["childId"]})
        self.api("PUT", floor_url, dict(floor, placements=[]))
        self.api("PUT", floor_url, floor)
        self.assertEqual(revision(), original + 2)
        self.assertNotIn("temperature", self.api("GET", room_url)["readings"])
        with self.assertRaises(ValueError):
            self.station.act({"action": "release-sample"})
        report(32)
        self.assertEqual(self.api("GET", room_url)["readings"]["temperature"], 32)

    def query(self, sql, parameters=()):
        db = sqlite3.connect(self.database)
        try:
            return db.execute(sql, parameters).fetchall()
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

    def move(self, device, room, placed=True):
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
                "placed": placed,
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
        self.station.tick()
        self.assertEqual((fridge["deliveries"], fridge["executions"]), (2, 0))
        self.assertTrue(self.api("GET", "devices")[0]["processing"])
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
        self.assertFalse(self.api("GET", "devices")[0]["processing"])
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

    def test_delayed_scene_reports_binding_loss(self):
        lamp, device = self.add("lamp")
        scene = self.scene([
            {"deviceId": device["deviceId"], "values": {"power": True}, "delay": 0.7}
        ])
        run = self.run_scene(scene)["id"]
        self.api("DELETE", "house/gateway", expected=204)
        action = self.result(run, ["denied"])[0]
        self.assertEqual(action["reason"], "绑定、设备映射或快照已失效")
        self.assertEqual(lamp["deliveries"], 0)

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

    def test_manual_scene_requires_reading_from_its_current_sensor(self):
        sensor, source = self.add("lamp")
        other, _ = self.add("lamp")
        lamp, target = self.add("lamp")
        actions = [{"deviceId": target["deviceId"], "values": {"power": True}}]
        trigger = {"deviceId": source["deviceId"], "metric": "temperature", "above": 28}

        def sample(child, value):
            self.station.act(
                {"action": "sample", "childId": child["childId"], "values": {"temperature": value}}
            )

        sample(sensor, 22)
        scene = self.scene(actions, trigger)
        rejected = self.run_scene(scene, expected=409)
        self.assertEqual(rejected["code"], "condition_not_met")
        self.station.tick()
        self.assertEqual(lamp["deliveries"], 0)
        self.assertEqual(self.query("SELECT count(*) FROM commands"), [(0,)])
        self.assertEqual(self.api("GET", "scene-runs/" + rejected["runId"])["status"], "rejected")

        sample(sensor, 28)
        sample(other, 39)
        self.assertEqual(self.run_scene(scene, expected=409)["code"], "condition_not_met")
        self.station.tick()
        self.assertEqual(lamp["deliveries"], 0)

        self.api("DELETE", "scenes/" + scene + "/trigger", expected=204)
        sample(sensor, 29)
        self.api("PUT", "scenes/" + scene, {"name": "阈值", "actions": actions, "trigger": trigger})
        self.result_after_poll(self.run_scene(scene)["id"], ["ok"])
        self.assertEqual((lamp["deliveries"], lamp["executions"], other["executions"]), (1, 1, 0))

        self.station.act({"action": "hold-sample", "childId": sensor["childId"]})
        self.move(source, "living")
        self.move(source, "kids")
        with self.assertRaises(ValueError):
            self.station.act({"action": "release-sample"})
        self.assertEqual(self.run_scene(scene, expected=409)["code"], "sensor_reading_missing")

        self.station.act({"action": "disconnect"})
        self.station.act({"action": "reconnect"})
        self.assertEqual(self.run_scene(scene, expected=409)["code"], "sensor_unavailable")
        self.station.act({"action": "snapshot", "childId": sensor["childId"]})
        self.assertEqual(self.run_scene(scene, expected=409)["code"], "sensor_reading_missing")

    def result_after_poll(self, run, expected):
        self.station.tick()
        return self.result(run, expected)

    def expire(self, command):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE commands SET created=0 WHERE id=?", (command,))

    def report_receipt(self, child, command, **changes):
        child["seq"] += 1
        child["values"].update(changes)
        packet = dict(self.station.routes[child["childId"]], source="receipt", commandId=command,
                      seq=child["seq"], values=dict(child["values"]))
        self.station.send("report", **packet)
        return packet

    def test_mismatch_keeps_actual_state_without_retry_or_replaying_a_receipt(self):
        child, lamp = self.add("lamp")
        commands = "devices/" + lamp["deviceId"] + "/commands"
        self.station.act({"action": "silent-next", "childId": child["childId"]})
        requested = {"brightness": 60}
        command = self.command(lamp, "set-light", requested)["id"]
        self.station.tick()
        packet = self.report_receipt(child, command, brightness=58, power=True)
        result = self.api("GET", commands + "/set-light")
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual(result["values"], requested)
        self.assertEqual(result["confirmedValues"], {"brightness": 58})
        self.assertIn("不一致", result["reason"])
        self.assertEqual(self.api("GET", "devices")[0]["values"]["brightness"], 58)
        retry = self.api("POST", commands, {"requestId": "set-light", "values": requested, "retry": True})
        self.assertEqual(retry, result)
        self.station.tick()
        self.assertEqual(child["deliveries"], 1)
        self.station.act({"action": "physical", "childId": child["childId"], "values": {"brightness": 80}})
        self.station.send("report", **packet)
        self.station.send("report", **dict(packet, seq=child["seq"] + 1))
        with self.assertRaises(ValueError):
            self.station.send("report", **dict(packet, seq=child["seq"] + 2, values=dict(packet["values"], brightness=60)))
        self.assertEqual(self.api("GET", commands + "/set-light"), result)
        self.assertEqual(self.api("GET", "devices")[0]["values"]["brightness"], 80)
        self.assertEqual(self.query("SELECT count(*) FROM state_logs WHERE commandId=?", (command,)), [(1,)])

        self.station.act({"action": "silent-next", "childId": child["childId"]})
        command = self.command(lamp, "only-brightness", requested)["id"]
        self.station.tick()
        self.report_receipt(child, command, brightness=60, power=False)
        self.assertEqual(self.api("GET", commands + "/only-brightness")["status"], "ok")

    def test_two_lights_report_one_then_two_unmet_power_targets(self):
        first, lamp = self.add("lamp")
        second, other = self.add("lamp")
        scene = self.scene([
            {"deviceId": lamp["deviceId"], "values": {"power": True}},
            {"deviceId": other["deviceId"], "values": {"power": True}},
        ])
        for reached, status in [(True, "partial"), (False, "incomplete")]:
            for child in (first, second):
                self.station.act({"action": "silent-next", "childId": child["childId"]})
            run = self.run_scene(scene)["id"]
            actions = self.result_after_poll(run, ["sent", "sent"])
            self.report_receipt(first, actions[0]["commandId"], power=reached)
            self.report_receipt(second, actions[1]["commandId"], power=False)
            result = self.api("GET", "scene-runs/" + run)
            self.assertEqual(result["firstStatus"], status)
            self.assertEqual(result["status"], status)
            self.assertEqual(result["actions"][1]["status"], "mismatch")
            self.assertEqual(result["actions"][1]["confirmedValues"], {"power": False})
        self.assertEqual([first["deliveries"], second["deliveries"]], [2, 2])

    def test_mismatch_counts_only_confirmed_actions_including_late_receipts(self):
        first, lamp = self.add("lamp")
        _, other = self.add("lamp")
        action = {"deviceId": lamp["deviceId"], "values": {"power": True, "brightness": 60}}
        for partial in (False, True):
            actions = [action]
            if partial:
                actions.append({"deviceId": other["deviceId"], "values": {"power": True}})
            self.station.act({"action": "silent-next", "childId": first["childId"]})
            run = self.run_scene(self.scene(actions))["id"]
            rest = ["ok"] if partial else []
            pending = self.result_after_poll(run, ["sent"] + rest)[0]
            route = "scene-runs/" + run
            if partial:
                self.expire(pending["commandId"])
                self.result(run, ["timeout", "ok"])
                original = self.api("GET", route)
            packet = self.report_receipt(first, pending["commandId"], power=partial, brightness=58)
            self.station.send("report", **packet)
            actual = self.result(run, ["mismatch"] + rest)[0]
            self.assertEqual(actual["confirmedValues"], {"power": partial, "brightness": 58})
            self.assertIn("不一致", actual["reason"])
            final = self.api("GET", route)
            expected = "partial" if partial else "incomplete"
            self.assertEqual((final["status"], final["firstStatus"]), (expected, expected))
            if partial:
                self.assertEqual(final["firstFinishedAt"], original["firstFinishedAt"])
                self.assertEqual(actual["timeoutAt"], original["actions"][0]["timeoutAt"])
        self.assertEqual(first["deliveries"], 2)

    def test_scene_outcome_retains_first_timeout_and_definition(self):
        first, lamp = self.add("lamp")
        second, target = self.add("lamp")
        actions = [
            {"deviceId": lamp["deviceId"], "values": {"power": True}},
            {"deviceId": target["deviceId"], "values": {"brightness": 65}},
        ]
        scene = self.scene(actions)
        self.station.act({"action": "silent-next", "childId": second["childId"]})
        run = self.run_scene(scene)["id"]
        route = "scene-runs/" + run
        rows = self.result_after_poll(run, ["ok", "sent"])
        self.assertEqual(self.api("GET", route)["status"], "running")
        self.expire(rows[1]["commandId"])
        self.result(run, ["ok", "timeout"])
        original = self.api("GET", route)
        self.assertEqual((original["status"], original["firstStatus"]), ("partial", "partial"))
        self.station.act({"action": "snapshot", "childId": second["childId"]})
        self.assertEqual(self.api("GET", route)["status"], "partial")
        second["values"].update(actions[1]["values"])
        second["seq"] += 1
        second["executions"] += 1
        for _ in range(2):
            self.station.send("report", **self.station.routes[second["childId"]], source="receipt",
                              commandId=rows[1]["commandId"], seq=second["seq"], values=second["values"])
        final = self.api("GET", route)
        self.assertEqual((final["status"], final["firstStatus"]), ("success", "partial"))
        self.assertEqual(final["firstFinishedAt"], original["firstFinishedAt"])
        self.assertEqual(final["actions"][1]["timeoutAt"], original["actions"][1]["timeoutAt"])
        self.assertEqual((first["deliveries"], second["deliveries"], second["executions"]), (1, 1, 1))
        backup = self.api("POST", "house/backups", {})["id"]
        self.api("PUT", "scenes/" + scene, {"name": "已编辑", "actions": actions[:1], "trigger": None})
        history = self.api("GET", "scenes/" + scene + "/runs")
        self.assertEqual(history[0]["definition"]["actions"], actions)
        self.api("POST", "house/backups/" + backup + "/restore", {})
        self.assertEqual(self.api("GET", route), final)

    def test_scene_total_outcomes_skip_disabled_and_ignore_replaced_gateway(self):
        first, lamp = self.add("lamp")
        second, target = self.add("lamp")
        scene = self.scene([
            {"deviceId": lamp["deviceId"], "values": {"power": True}},
            {"deviceId": target["deviceId"], "values": {"power": True}},
        ])
        run = self.run_scene(scene)["id"]
        self.result_after_poll(run, ["ok", "ok"])
        self.assertEqual(self.api("GET", "scene-runs/" + run)["firstStatus"], "success")
        self.api("PUT", "furniture/" + lamp["itemId"], {
            "name": lamp["name"], "roomId": "kids", "x": 0, "y": 0, "angle": 0,
            "enabled": False, "placed": True,
        })
        self.station.act({"action": "reject-next", "childId": second["childId"]})
        run = self.run_scene(scene)["id"]
        self.result_after_poll(run, ["skipped", "failed"])
        self.assertEqual(self.api("GET", "scene-runs/" + run)["firstStatus"], "incomplete")
        self.assertEqual((first["deliveries"], second["executions"]), (1, 1))

        self.station.act({"action": "silent-next", "childId": second["childId"]})
        run = self.run_scene(scene)["id"]
        rows = self.result_after_poll(run, ["skipped", "sent"])
        receipt = dict(self.station.routes[second["childId"]], source="receipt",
                       commandId=rows[1]["commandId"], seq=second["seq"] + 1, values=second["values"])
        self.expire(rows[1]["commandId"])
        self.result(run, ["skipped", "timeout"])
        replacement = Station(self.database.with_name("replacement.json"), self.base)
        replacement.act({"action": "code"})
        self.api("POST", "house/gateway/replace", {"pairingCode": replacement.code})
        with self.assertRaises(ValueError):
            self.station.send("report", **receipt)
        self.assertEqual(self.api("GET", "scene-runs/" + run)["status"], "incomplete")

    def test_schedule_rejects_unmet_condition_without_dispatching_any_action(self):
        sensor, lamp = self.add("lamp")
        second, another = self.add("lamp")
        self.station.act({"action": "sample", "childId": sensor["childId"], "values": {"temperature": 28}})
        scene = self.api("POST", "scenes", {
            "name": "定时条件", "scheduledAt": time.time() + 0.8,
            "trigger": {"deviceId": lamp["deviceId"], "metric": "temperature", "above": 28},
            "actions": [{"deviceId": target["deviceId"], "values": {"power": True}} for target in (lamp, another)],
        })["id"]
        path = "scenes/" + scene + "/runs"
        self.wait_station(lambda: self.api("GET", path))
        run, = self.api("GET", path)
        self.assertEqual((run["source"], run["status"], run["rejection"]["code"]),
                         ("schedule", "rejected", "condition_not_met"))
        self.assertEqual(run["actions"], [])
        self.assertEqual(self.query("SELECT count(*) FROM commands"), [(0,)])
        self.assertEqual((sensor["deliveries"], second["deliveries"]), (0, 0))

    def test_schedule_uses_setter_and_only_runs_once(self):
        first, front = self.add("lamp", "living")
        second, child_room = self.add("lamp")
        due = time.time() + 1.5
        actions = [{"deviceId": d["deviceId"], "values": {"power": True}} for d in (front, child_room)]
        scene = self.api("POST", "scenes", {"name": "到点回家", "actions": actions, "scheduledAt": due})["id"]
        self.api("POST", "grants", {"username": "member", "kind": "scene", "target": scene})
        self.run_scene(scene, expected=403, client=self.member)
        self.station.tick()
        self.assertEqual((first["deliveries"], second["deliveries"]), (0, 0))
        self.assertEqual(self.query("SELECT count(*) FROM scene_timer_fires"), [(0,)])
        path = "scenes/" + scene + "/runs"
        for _ in range(45):
            self.station.tick()
            history = self.api("GET", path)
            if any(row["source"] == "schedule" and row["status"] == "success" for row in history):
                break
            time.sleep(0.09)
        automatic = [row for row in history if row["source"] == "schedule"]
        self.assertEqual([(row["username"], row["status"]) for row in automatic], [("admin", "success")])
        self.assertEqual((first["deliveries"], second["deliveries"]), (1, 1))
        self.assertEqual(self.query("SELECT count(*) FROM scene_timer_fires"), [(1,)])
        missed = self.api("POST", "scenes", {"name": "停机期间到点", "actions": actions,
                                                "scheduledAt": time.time() + 1.2})["id"]
        self.stop_server(self.server)
        time.sleep(1.3)
        self.start_server()
        self.station.backend = self.base
        self.station.act({"action": "reconnect"})
        for child in (first, second):
            self.station.act({"action": "snapshot", "childId": child["childId"]})
        self.assertEqual(len([row for row in self.api("GET", path) if row["source"] == "schedule"]), 1)
        self.assertEqual(self.api("GET", "scenes/" + missed + "/runs"), [])
        self.assertEqual((first["deliveries"], second["deliveries"]), (1, 1))

    def test_personal_leave_uses_room_occupation(self):
        first, main = self.add("lamp")
        second, living = self.add("lamp", "living")
        lock, door = self.add("smartLock")
        spare, _study_door = self.add("smartLock")
        fridge, _food = self.add("fridge")
        for child in (first, second):
            self.station.act({"action": "press", "childId": child["childId"]})
        scene = self.scene([
            {"deviceId": d["deviceId"], "values": {"power": False}, "onlyIfVacant": True}
            for d in (main, living)
        ])
        self.station.act({"action": "sample", "childId": first["childId"], "values": {"occupancy": "unknown"}})
        self.station.act({"action": "sample", "childId": second["childId"], "values": {"occupancy": "present"}})
        rows = self.result_after_poll(self.run_scene(scene)["id"], ["skipped", "skipped"])
        self.assertIn("未知", rows[0]["reason"])
        self.assertIn("有人", rows[1]["reason"])
        self.station.act({"action": "sample", "childId": first["childId"], "values": {"occupancy": "vacant"}})
        self.result_after_poll(self.run_scene(scene)["id"], ["ok", "skipped"])
        self.assertFalse(first["values"]["power"])
        self.assertTrue(second["values"]["power"])
        away = self.scene([{"deviceId": door["deviceId"], "values": {"locked": True}}])
        self.result_after_poll(self.run_scene(away)["id"], ["ok"])
        self.assertTrue(lock["values"]["locked"])
        self.assertFalse(spare["values"]["locked"])
        self.assertEqual((second["deliveries"], spare["deliveries"], fridge["deliveries"]), (0, 0, 0))

    def test_child_sleep_controls_only_authorized_targets(self):
        curtain, window = self.add("curtain")
        lamp, night = self.add("readingLamp")
        study, _ = self.add("lamp", "living")
        self.station.act({"action": "physical", "childId": curtain["childId"],
                          "values": {"curtain": 100, "sheer": 100}})
        self.station.act({"action": "press", "childId": study["childId"]})
        scene = self.scene([
            {"deviceId": window["deviceId"], "values": {"curtain": 0, "sheer": 0}},
            {"deviceId": night["deviceId"], "values": {"power": True, "brightness": 20}},
        ])
        self.api("POST", "grants", {"username": "member", "kind": "scene", "target": scene})
        room = self.api("POST", "grants", {"username": "member", "kind": "room", "target": "kids"})
        first_id = self.run_scene(scene, client=self.member)["id"]
        self.result_after_poll(first_id, ["ok", "ok"])
        self.assertEqual((curtain["values"]["curtain"], curtain["values"]["sheer"], lamp["values"]["brightness"]),
                         (0, 0, 20))
        self.assertTrue(study["values"]["power"])
        self.api("DELETE", "grants/" + room["id"], expected=204)
        self.run_scene(scene, expected=403, client=self.member)
        self.station.tick()
        self.assertEqual((curtain["deliveries"], lamp["deliveries"], study["deliveries"]), (1, 1, 0))

    def test_basic_devices_support_independent_site_operations_and_history(self):
        cases = {
            "lamp": {"power": True, "brightness": 66, "kelvin": 3900},
            "floorLamp": {"power": True, "brightness": 55, "kelvin": 3600},
            "readingLamp": {"power": True, "brightness": 70, "kelvin": 4600},
            "night": {"power": True, "brightness": 25, "kelvin": 3000},
            "airConditioner": {"power": True, "roomTemperature": 26, "fanSpeed": 3, "acMode": "除湿"},
            "curtain": {"curtain": 85, "sheer": 33},
            "smartLock": {"locked": True},
            "smartDoor": {"open": True, "locked": True},
            "fridge": {"temperature": 4, "freezer": -19, "eco": True},
            "riceCooker": {"riceMode": "煮饭"},
            "tv": {"power": True, "volume": 55},
            "exhaustFan": {"power": True},
            "feeder": {"portion": 35},
            "speaker": {"power": True, "playing": True, "volume": 45},
            "robotVacuum": {"cleaning": True, "suction": 2},
            "purifier": {"power": True, "fanSpeed": 2},
            "liftDesk": {"deskHeight": 105},
            "recliner": {"recline": 25, "footrest": True},
        }
        for model, values in cases.items():
            with self.subTest(model=model):
                child, device = self.add(model)
                # Once the first device is associated, the second can be added without a candidate.
                other, comparison = self.add(model)
                before = dict(other["values"])
                for key, value in values.items():
                    self.command(device, "matrix-" + model + "-" + key, {key: value})
                    self.station.tick()
                observed = next(d for d in self.api("GET", "devices") if d["deviceId"] == device["deviceId"])
                self.assertEqual({key: observed["values"][key] for key in values}, values)
                self.assertEqual(other["values"], before)

                self.assertEqual((child["executions"], other["deliveries"]), (len(values), 0))
                self.assertNotEqual(device["deviceId"], comparison["deviceId"])
                local = {"fridgeReading": 3, "freezerReading": -18} if model == "fridge" else before
                self.station.act({"action": "physical", "childId": child["childId"], "values": local})
                if model == "fridge":
                    self.command(device, "reject-readonly", {"fridgeReading": 5}, expected=403)
                    self.station.act({"action": "physical", "childId": child["childId"],
                                      "values": {"fridgeReading": 5, "freezerReading": -22}})
                history = self.api("GET", "devices/" + device["deviceId"] + "/state-logs")
                self.assertEqual(history[-1]["source"], "physical")
                if model == "fridge":
                    self.assertEqual([(r["values"]["fridgeReading"], r["values"]["freezerReading"]) for r in history[-2:]],
                                     [(3, -18), (5, -22)])
                self.assertEqual(other["values"], before)

    def wait_station(self, check):
        for _ in range(70):
            self.station.tick()
            if check():
                return
            time.sleep(0.08)
        self.fail("网关确认结果未达到预期")

    def test_room_mismatch_waits_for_fresh_evidence_before_a_new_decision(self):
        child, lamp = self.add("lamp")
        path = "house/rooms/kids/environment"
        self.api("PUT", path, {"lights": [lamp["deviceId"]], "brightness": 60})
        self.station.act({"action": "silent-next", "childId": child["childId"]})
        sample = {"action": "sample", "childId": child["childId"], "values": {"occupancy": "present", "lux": 25}}
        self.station.act(sample)
        self.wait_station(lambda: child["deliveries"] == 1)
        self.report_receipt(child, child["silentRequest"], power=True, brightness=58)
        time.sleep(0.8)
        self.station.tick()
        self.assertEqual(child["deliveries"], 1)
        self.assertEqual(self.api("GET", path)["decisions"][0]["status"], "mismatch")
        self.station.act(sample)
        self.wait_station(lambda: child["values"]["brightness"] == 60)
        self.assertEqual(child["deliveries"], 2)

    def test_room_adaptation_uses_device_takeover_and_contiguous_vacancy(self):
        first, primary = self.add("lamp")
        second, secondary = self.add("lamp")
        fan, exhaust = self.add("exhaustFan")
        room = "house/rooms/kids/environment"
        setup = {"lights": [primary["deviceId"], secondary["deviceId"]], "fans": [exhaust["deviceId"]],
                 "vacantSeconds": 2, "takeoverSeconds": 2}
        self.api("PUT", room, setup, expected=403, client=self.member)
        self.api("PUT", room, dict(setup, lights=[primary["deviceId"]]))

        def sample(**values):
            self.station.act({"action": "sample", "childId": first["childId"], "values": values})

        sample(occupancy="present", lux=30, humidity=70)
        self.wait_station(lambda: first["values"]["power"] and first["values"]["brightness"] == 80)
        self.command(primary, "user-70", {"brightness": 70})
        self.wait_station(lambda: first["values"]["brightness"] == 70)
        self.api("PUT", room, setup)
        sample(lux=25, humidity=80)
        self.wait_station(lambda: fan["values"]["power"] and second["values"]["brightness"] == 80)
        self.assertEqual(first["values"]["brightness"], 70)
        self.assertEqual(second["values"]["brightness"], 80)
        self.wait_station(lambda: first["values"]["brightness"] == 80)
        sample(occupancy="vacant")
        time.sleep(0.7)
        sample(occupancy="present")
        sample(occupancy="unknown")
        time.sleep(2.2)
        self.station.tick()
        self.assertTrue(first["values"]["power"])
        sample(occupancy="vacant")
        self.wait_station(lambda: not any(c["values"]["power"] for c in (first, second)))
        self.assertTrue(fan["values"]["power"])
        sample(humidity=75)
        self.wait_station(lambda: not fan["values"]["power"])
        saved = self.api("GET", room)
        self.assertEqual(saved["readings"]["occupancy"], "vacant")
        self.assertTrue(any("高" in entry["reason"] or "优先" in entry["reason"] for entry in saved["decisions"]))

    def test_low_light_sensor_condition_and_humidity_priority(self):
        sensor, lamp = self.add("lamp")
        ac, target = self.add("airConditioner")
        scene = self.scene([{"deviceId": lamp["deviceId"], "values": {"power": True}},
                            {"deviceId": target["deviceId"], "values": {"fanSpeed": 3}}],
                           {"deviceId": lamp["deviceId"], "metric": "lux", "below": 50})

        def sample(**values):
            self.station.act({"action": "sample", "childId": sensor["childId"], "values": values})

        sample(lux=70, occupancy="present", outdoor=30, humidity=70, temperature=27.1)
        self.assertEqual(self.api("GET", "scenes/" + scene + "/runs"), [])
        sample(lux=20)
        self.wait_station(lambda: sensor["values"]["power"] and ac["values"]["fanSpeed"] == 3)
        history = self.api("GET", "scenes/" + scene + "/runs")
        self.assertEqual([(r["source"], r["username"], r["status"]) for r in history], [("sensor", "admin", "success")])
        self.api("PUT", "house/rooms/kids/environment", {"climate": [target["deviceId"]]})
        self.wait_station(lambda: ac["values"]["power"] and ac["values"]["roomTemperature"] == 26)
        sample(temperature=26.5)
        self.station.tick()
        self.assertTrue(ac["values"]["power"])
        sample(temperature=25.9)
        self.wait_station(lambda: not ac["values"]["power"])
        sample(temperature=28, humidity=80)
        self.wait_station(lambda: ac["values"]["power"] and ac["values"]["acMode"] == "除湿")
        sample(humidity=70)
        self.wait_station(lambda: ac["values"]["power"] and ac["values"]["acMode"] == "制冷")
        self.api("PUT", "house/rooms/kids/environment", {"climate": [target["deviceId"]],
                                                        "fixedTarget": 28, "humidityAbove": 80})
        sample(temperature=32, outdoor=35, humidity=75)
        self.wait_station(lambda: ac["values"]["roomTemperature"] == 28)
        home = self.scene([{"deviceId": target["deviceId"], "climate": {"season": "summer"}}])
        rows = self.result_after_poll(self.run_scene(home)["id"], ["ok"])
        self.assertIn("目标 26 ℃", rows[0]["reason"])
        self.assertEqual(ac["values"]["roomTemperature"], 26)

    def test_preferences_use_only_personal_successful_receipts_and_keep_previous_on_failure(self):
        child, lamp = self.add("lamp")
        device = lamp["deviceId"]
        grant = self.api("POST", "grants", {"username": "member", "kind": "device", "target": device})["id"]
        preference = "assistant/preferences/" + device
        self.api("POST", preference, {"action": "edit", "brightness": 45}, client=self.member)

        def adjust(user, rid, value):
            self.command(lamp, rid, {"brightness": value}, client=user)
            self.station.tick()

        def entry(user):
            return next(row for row in self.api("GET", "assistant/preferences", client=user) if row["deviceId"] == device)

        for index in range(3):
            adjust(self.member, f"member-{index}", 60)
            adjust(self.admin, f"admin-{index}", 40)
        self.station.act({"action": "physical", "childId": child["childId"], "values": {"brightness": 55}})
        suggest = entry(self.member)["suggestion"]
        self.assertEqual([row["brightness"] for row in suggest["samples"]], [60, 60, 60])
        self.assertEqual(entry(self.admin)["suggestion"]["brightness"], 40)
        self.assertEqual(self.api("GET", "assistant/devices/" + device, client=self.member)["values"]["brightness"], 55)
        self.api("POST", preference, {"action": "reject", "evidence": suggest["id"]}, client=self.member)
        self.assertEqual((entry(self.member)["brightness"], child["values"]["brightness"]), (45, 55))
        adjust(self.member, "member-trial", 60)
        suggest = entry(self.member)["suggestion"]
        self.station.act({"action": "reject-next", "childId": child["childId"]})
        self.api("POST", preference, {"action": "accept", "evidence": suggest["id"]}, client=self.member)
        self.station.tick()
        self.assertEqual((entry(self.member)["brightness"], entry(self.member)["reviewStatus"]), (45, "failed"))
        adjust(self.member, "member-timeout", 60)
        suggest = entry(self.member)["suggestion"]
        self.station.act({"action": "silent-next", "childId": child["childId"]})
        pending = self.api("POST", preference, {"action": "accept", "evidence": suggest["id"]}, client=self.member)["id"]
        self.station.tick()
        self.expire(pending)
        self.wait_station(lambda: entry(self.member)["reviewStatus"] == "timeout")
        child["seq"] += 1
        self.station.send("report", **self.station.routes[child["childId"]], source="receipt",
                          commandId=pending, seq=child["seq"], values=child["values"])
        self.assertEqual((entry(self.member)["brightness"], entry(self.member)["reviewStatus"]), (45, "timeout"))
        adjust(self.member, "member-accept", 60)
        suggest = entry(self.member)["suggestion"]
        before = child["deliveries"]
        self.api("POST", preference, {"action": "accept", "evidence": suggest["id"]}, client=self.member)
        self.assertEqual(entry(self.member)["brightness"], 45)
        self.station.tick()
        self.assertEqual((entry(self.member)["brightness"], child["deliveries"] - before), (60, 1))
        self.assertIsNone(entry(self.admin)["brightness"])
        self.api("DELETE", "grants/" + grant, expected=204)
        self.api("GET", "assistant/devices/" + device, expected=403, client=self.member)
        self.api("POST", preference, {"action": "apply"}, expected=403, client=self.member)
        self.assertEqual(child["deliveries"], before + 1)

    def test_simulated_layout_and_independent_house(self):
        self.station = Station(self.station.path, self.base, host=True)
        pool = StationPool(self.station)
        pool.tick()
        path = 'house/gateway/simulate'
        self.api('POST', path, {}, expected=403, client=self.member)
        ref = self.base + '/api/houses/home/layout/reference'
        with self.admin.open(ref) as response:
            body = {'validationToken': json.load(response)['validationToken']}
            tag = response.headers['ETag']
        with self.admin.open(Request(ref, json.dumps(body).encode(), {'If-Match': tag, 'Content-Type': 'application/json'})) as response:
            self.assertEqual(response.status, 200)
        count = len(self.api('GET', 'devices'))
        self.assertGreater(count, 10)
        self.assertEqual(self.api('POST', path, {})['added'], count)
        self.assertEqual(self.api('POST', path, {})['added'], 0)
        pool.tick()
        devices = self.api('GET', 'devices')
        self.assertTrue(all(d['ready'] for d in devices), self.station.error)
        light = next(d for d in devices if d['icon'] == 'floorLamp')
        self.command(light, 'home-on', {'power': True})
        pool.tick()
        self.assertTrue(self.station.child(light['childId'])['values']['power'])
        self.api('PUT', 'session/house', {'houseId': 'copy'})
        self.api('POST', 'furniture', {'name': '副本灯', 'typeId': 'floorLamp', 'placed': True,
                                      'x': 5, 'y': 5, 'roomId': None}, expected=201)
        gid = self.api('POST', path, {})['gatewayId']
        self.assertNotEqual(gid, self.station.data['id'])
        pool.tick()
        pool.tick()
        copy, = self.api('GET', 'devices')
        self.assertTrue(copy['ready'], pool.stations[gid].error)
        self.assertNotEqual(copy['childId'], light['childId'])
        self.command(copy, 'copy-on', {'power': True})
        pool.tick()
        self.assertTrue(pool.stations[gid].child(copy['childId'])['values']['power'])
        self.station = Station(self.station.path, self.base, host=True)
        pool = StationPool(self.station)
        pool.tick()
        pool.tick()
        self.assertTrue(self.api('GET', 'devices')[0]['ready'])
        self.command(copy, 'copy-off', {'power': False})
        pool.tick()
        self.assertFalse(pool.stations[gid].child(copy['childId'])['values']['power'])
        self.assertTrue(self.station.child(light['childId'])['values']['power'])
        self.api('PUT', 'session/house', {'houseId': 'home'})
        self.station.act({'action': 'delete', 'childId': light['childId']})
        pool.tick()
        self.assertEqual(self.api('POST', path, {})['skipped'], 1)
        self.assertEqual(self.api('POST', path, {'replaceOffline': [light['mapping']]})['replaced'], 1)
        pool.tick()
        updated = next(d for d in self.api('GET', 'devices') if d['deviceId'] == light['deviceId'])
        self.assertTrue(updated['ready'])
        self.assertNotEqual(updated['mapping'], light['mapping'])
        self.assertEqual(len(self.station.data['children']), count)

    def test_local_gateway_ignores_unavailable_system_proxy(self):
        with patch('urllib.request.getproxies', return_value={'http': 'http://127.0.0.1:1'}), \
                patch('urllib.request.proxy_bypass', return_value=False):
            self.station = Station(self.station.path, self.base)
            spare = Station(self.station.path.with_name('proxy-test.json'), self.base)
            spare.act({'action': 'code'})
            self.assertTrue(spare.connection)
            self.assertTrue(spare.code)
            self.station.tick()
            self.assertTrue(self.station.connection)
            child, device = self.add('lamp')
            self.command(device, 'direct-with-proxy', {'power': True})
            self.wait_station(lambda: child['values']['power'])
            self.assertEqual(child['deliveries'], 1)

    def test_briefing_cutoff_is_per_member_and_never_moves_backwards(self):
        first = self.api('GET', 'house/briefing')
        _, lamp = self.add('lamp')
        self.command(lamp, 'reading', {'brightness': 43})
        mark = 'house/briefing/read'
        self.api('POST', mark, {'asOf': first['asOf']})
        second = self.api('GET', 'house/briefing')
        self.assertTrue(any(row['category'] == 'command' for row in second['items']))
        self.api('POST', mark, {'asOf': second['asOf']})
        self.api('POST', mark, {'asOf': first['asOf']})
        self.assertEqual(self.api('GET', 'house/briefing')['since'], second['asOf'])
        self.assertTrue(self.api('GET', 'house/briefing', client=self.member)['first'])
        self.assertEqual(self.api('GET', 'house/journal?source=environment')['items'], [])
        self.api('GET', 'house/environment-map', expected=403, client=self.member)
        self.assertIn('kids', self.api('GET', 'house/environment-map'))

    def test_housekeeper_summary_is_authenticated_and_has_a_local_fallback(self):
        admin = self.api("GET", "house/briefing/summary")
        member = self.api("GET", "house/briefing/summary", client=self.member)
        self.assertIn(admin["mode"], ("local-model", "pending", "fallback"))
        self.assertIn(member["mode"], ("local-model", "pending", "fallback"))
        self.assertTrue(admin["overview"])
        self.assertTrue(member["overview"])
        self.assertIn("metrics", admin)
        self.assertEqual(admin["metrics"]["visibleDevices"], len(self.api("GET", "devices")))
        self.assertNotIn("admin", admin["overview"])
        self.assertNotIn("member", member["overview"])

    def test_discovery_journal_and_review(self):
        _, lamp = self.add('lamp')
        _, tv = self.add('tv')
        for day in range(3):
            for name, device, values in [('tv', tv, {'power': True}), ('lamp', lamp, {'brightness': 30})]:
                command = self.command(device, name + str(day), values)['id']
                self.wait_station(lambda: self.query('SELECT status FROM commands WHERE id=?', (command,)) == [('ok',)])
                with closing(sqlite3.connect(self.database)) as db:
                    db.execute('UPDATE commands SET created=created-?,confirmedAt=confirmedAt-? WHERE id=?',
                               (day * 86400, day * 86400, command))
                    db.commit()
        self.api('GET', 'house/learning', expected=403, client=self.member)
        item, = self.api('GET', 'house/learning')
        self.assertEqual(item['count'], 3)
        self.assertEqual(item['actions'][0]['deviceId'], tv['deviceId'])
        route = 'house/learning/' + item['id']
        self.api('POST', route, {'decision': 'save', 'scene': {'name': '晚间观影', 'actions': item['actions']}})
        self.api('POST', route, {'decision': 'save'}, expected=409)
        self.assertEqual(self.api('GET', 'house/learning'), [])
        logs = self.api('GET', 'house/journal?category=command&actor=admin&room=kids&status=ok')['items']
        self.assertEqual(len(logs), 6)
        self.assertEqual(self.api('GET', 'house/journal', client=self.member)['items'], [])
        self.assertTrue(any(row['category'] == 'assistant' for row in self.api('GET', 'house/journal')['items']))

    def test_guard_removing_target_retires_reminder_and_rejects_stale_actions(self):
        child, lamp = self.add('lamp')
        _, lock = self.add('smartLock')
        _, offline = self.add('tv', snapshot=False)
        self.station.act({'action': 'press', 'childId': child['childId']})
        device = lamp['deviceId']
        self.api('PUT', 'guard/config', {'devices': [device, offline['deviceId']], 'entryId': lock['deviceId']})
        for client in (self.member, self.admin):
            self.api('POST', 'guard/presence', {'status': 'away'}, client=client)
        token = self.api('GET', 'guard')['confirmation']
        self.api('POST', 'guard/confirmation', {'approved': True, 'token': token})
        events = {e['kind']: e for e in self.api('GET', 'guard')['events']}
        self.assertEqual(set(events), {'running', 'unknown', 'unlocked'})
        self.assertTrue(events['running']['canHandle'])
        self.api('PUT', 'guard/config', {'devices': []})
        history = self.api('GET', 'guard')['events']
        self.assertEqual({e['id'] for e in history}, {e['id'] for e in events.values()})
        for event in history:
            self.assertTrue(event['archived'])
            self.assertFalse(event['current'] or event['reminded'] or event['canHandle'])
        for kind in ('running', 'unlocked'):
            self.api('POST', 'guard/events/' + events[kind]['id'] + '/handle', {}, expected=409)
        self.api('POST', 'guard/choices', {'token': token, 'target': device, 'kind': 'device', 'keep': True}, expected=409)
        self.assertEqual(self.query('SELECT COUNT(*) FROM commands'), [(0,)])

    def test_adjust_checks_other_plans_and_single_timer_both_ways(self):
        _, lamp = self.add('lamp')
        actions = [{'deviceId': lamp['deviceId'], 'values': {'power': True}}]
        scene = self.scene(actions)
        path = 'house/plans'
        start = int(time.time()) + 300
        first = self.api('POST', path, dict(kind='scene', target=scene, start=start))['id']
        other = dict(kind='scene', target=scene, start=start+60)
        self.api('POST', path, other)
        self.api('POST', path, other, expected=409)
        self.api('POST', path, dict(kind='scene', target=self.scene(actions), start=start))
        timer = dict(name='单次定时', actions=actions, scheduledAt=start)
        self.api('PUT', 'scenes/' + scene, timer, expected=409)
        self.api('PUT', 'scenes/' + scene, dict(timer, scheduledAt=start+120))
        plan = next(p for p in self.api('GET', path)['items'] if p['id'] == first)
        change = dict(action='adjust', revision=1, selected=[0], version=plan['version'])
        for due in (start+60, start+120):
            self.api('PATCH', path + '/' + first, dict(change, due=due), expected=409)
        self.assertEqual(self.query('SELECT due,revision FROM household_plans WHERE id=?', (first,)), [(start, 1)])
        self.api('PATCH', path + '/' + first, dict(change, due=start))

    def test_retried_plan_checks_original_request_even_after_extension(self):
        _, lamp = self.add('lamp')
        path = 'house/plans'
        body = dict(kind='countdown', target=lamp['deviceId'], requestId='same-request', seconds=60)
        original = self.api('POST', path, body)
        self.assertEqual(self.api('POST', path, body), original)
        self.api('POST', path, dict(body, seconds=600), expected=409)
        plan, = self.api('GET', path)['items']
        self.assertAlmostEqual(plan['due'] - plan['start'], 60)
        self.api('PATCH', path + '/' + original['id'], dict(action='extend', revision=1, seconds=540))
        self.assertEqual(self.api('POST', path, body), original)
        self.api('POST', path, dict(body, seconds=600), expected=409)
        updated, = self.api('GET', path)['items']
        self.assertAlmostEqual(updated['due'] - plan['start'], 600)

    def test_recurring_schedule_and_restore_do_not_replay(self):
        light, lamp = self.add('lamp')
        screen, tv = self.add('tv')
        scene = self.scene([{'deviceId': dev['deviceId'], 'values': {'power': True}} for dev in (lamp, tv)])
        path = 'house/plans'
        original = time.time() + 120
        key = self.api('POST', path, {'kind': 'scene', 'target': scene, 'start': original, 'weekdays': list(range(7))})['id']
        item = path + '/' + key
        self.api('PATCH', item, {'revision': 1, 'action': 'pause', 'until': original + 300})
        self.api('PATCH', item, {'revision': 2, 'action': 'resume'})
        version = self.api('GET', path)['items'][0]['version']
        self.api('PATCH', item, {'revision': 3, 'action': 'adjust', 'version': version,
                                 'due': time.time() + 1.5, 'selected': [0]})
        backup = self.api('POST', 'house/backups', {})['id']
        self.wait_station(lambda: light['values']['power'])
        self.assertEqual((light['deliveries'], screen['deliveries']), (1, 0))
        self.api('PATCH', item, {'revision': 5, 'action': 'early'})
        self.wait_station(lambda: screen['values']['power'])
        self.api('PATCH', item, {'revision': 6, 'action': 'cancel'})
        for _ in range(2):
            self.api('POST', 'house/backups/' + backup + '/restore', {})
            plan, = self.api('GET', path)['items']
            self.assertAlmostEqual(plan['due'], original + 2 * 86400, delta=.001)
            self.assertEqual(len(plan['selection']), 2)
            self.assertEqual(self.query('SELECT count(*) FROM plan_occurrences'), [(2,)])

    def test_plans_reservation_countdown_and_away(self):
        child, lamp = self.add('lamp')
        device = lamp['deviceId']
        scene = self.scene([{'deviceId': device, 'values': {'power': True}}])
        self.api('PUT', 'guard/config', {'devices': [device]})
        self.api('POST', 'guard/presence', {'status': 'away'}, client=self.member)
        self.api('POST', 'guard/presence', {'status': 'away'})
        token = self.api('GET', 'guard')['confirmation']
        self.api('POST', 'guard/confirmation', {'approved': True, 'token': token})
        plans = 'house/plans'
        payload = {'kind': 'scene', 'target': scene, 'weekdays': list(range(7)), 'start': time.time() + 60}
        self.api('POST', plans, payload, expected=403, client=self.member)
        key = self.api('POST', plans, payload)['id']
        path = plans + '/' + key
        self.api('PATCH', path, {'revision': 1, 'action': 'early'})
        self.api('PATCH', path, {'revision': 1, 'action': 'early'}, expected=409)
        self.assertIn('离家守护', self.query('SELECT reason FROM scene_actions')[0][0])
        self.assertAlmostEqual(self.api('GET', plans)['items'][0]['due'], payload['start'] + 86400, delta=.001)
        delayed = self.scene([{'deviceId': device, 'values': {'power': False}, 'delay': 120}])
        extra = self.api('POST', plans, {'kind': 'scene', 'target': delayed, 'start': time.time() + 60})['id']
        before = time.time()
        self.api('PATCH', plans + '/' + extra, {'revision': 1, 'action': 'early'})
        self.assertEqual(self.query('SELECT status FROM scene_actions ORDER BY rowid DESC LIMIT 1'), [('skipped',)])
        until = time.time()
        rows = self.api('GET', f'house/journal?category=scene&status=skipped&since={before}&until={until}')['items']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['sceneId'], delayed)
        self.assertEqual(self.api('GET', 'scene-runs/' + rows[0]['runId'])['id'], rows[0]['runId'])
        self.assertIn('离家守护', rows[0]['detail'])
        self.assertGreater(self.query('SELECT due FROM scene_actions ORDER BY rowid DESC LIMIT 1')[0][0], until+100)
        self.api('POST', 'guard/choices', {'token': token, 'kind': 'scene', 'target': scene, 'keep': True})
        self.api('PATCH', path, {'revision': 2, 'action': 'early'})
        self.wait_station(lambda: child['values']['power'])
        self.wait_station(lambda: any(e['kind'] == 'running' for e in self.api('GET', 'guard')['events']))
        self.api('POST', 'guard/choices', {'token': token, 'kind': 'device', 'target': device, 'keep': True})
        self.assertEqual(self.api('GET', 'guard')['kept'], [device])
        self.api('POST', 'guard/presence', {'status': 'home'}, client=self.member)
        self.assertIsNone(self.api('GET', 'guard')['trip'])
        self.api('POST', 'guard/choices', {'token': token, 'kind': 'device', 'target': device, 'keep': True}, expected=409)
        booking = {'kind': 'reserve', 'target': device, 'end': time.time()+300}
        reserve = self.api('POST', plans, booking)['id']
        self.api('POST', plans, booking, expected=409)
        self.api('PATCH', path, {'revision': 3, 'action': 'early'})
        self.assertIn('预约', self.query('SELECT reason FROM scene_actions ORDER BY rowid DESC LIMIT 1')[0][0])
        self.api('PATCH', plans + '/' + reserve, {'revision': 1, 'action': 'cancel'})
        self.api('POST', plans, {'kind': 'countdown', 'target': device, 'seconds': 1})
        self.wait_station(lambda: not child['values']['power'])
        self.assertEqual(self.query("SELECT count(*) FROM commands WHERE source='countdown'"), [(1,)])

    def test_guard_confirmation_and_original_receipt(self):
        front, lock = self.add("smartLock")
        cooker, rice = self.add("riceCooker")
        offline, missing = self.add("airConditioner")
        self.station.act({"action": "physical", "childId": cooker["childId"], "values": {"riceMode": "煮饭"}})
        self.station.act({"action": "child-online", "childId": offline["childId"]})
        invite = self.api("POST", "houses/home/invitations", {"username": "other"})["id"]
        third = build_opener(HTTPCookieProcessor(CookieJar()))
        self.api("POST", "login", {"username": "other", "password": "OtherAdmin123"}, client=third)
        self.api("POST", "invitations/" + invite + "/accept", {}, client=third)
        self.api("PUT", "guard/config", {"entryId": lock["deviceId"], "devices": [rice["deviceId"], missing["deviceId"]]})
        self.api("POST", "guard/presence", {"status": "away"})
        self.api("POST", "guard/presence", {"status": "away"}, client=self.member)
        self.assertIsNone(self.api("GET", "guard")["inspection"])
        self.api("POST", "guard/presence", {"status": "away"}, client=third)
        token = self.api("GET", "guard", client=third)["confirmation"]
        self.api("POST", "guard/confirmation", {"token": token, "approved": True}, expected=409)
        self.api("POST", "guard/confirmation", {"token": token, "approved": False}, client=third)
        self.assertIsNone(self.api("GET", "guard")["inspection"])
        self.api("POST", "guard/presence", {"status": "away"}, client=third)
        token = self.api("GET", "guard", client=third)["confirmation"]
        self.api("POST", "guard/presence", {"status": "home"}, client=self.member)
        self.api("POST", "guard/confirmation", {"token": token, "approved": True}, client=third, expected=409)
        self.api("POST", "guard/presence", {"status": "away"}, client=self.member)
        token = self.api("GET", "guard", client=self.member)["confirmation"]
        for _ in range(2):
            self.api("POST", "guard/confirmation", {"token": token, "approved": True}, client=self.member)
        self.assertEqual(self.query("SELECT count(*) FROM guard_inspections"), [(1,)])
        self.assertEqual(self.query("SELECT count(*) FROM commands"), [(0,)])
        events = {event["kind"]: event for event in self.api("GET", "guard")["events"]}
        self.assertEqual(set(events), {"unlocked", "running", "unknown"})
        self.assertEqual(self.api("GET", "guard", client=self.member)["events"], [])
        event = events["unlocked"]["id"]
        self.api("POST", "guard/reminders", {"eventId": event, "action": "snooze"})
        self.assertFalse(next(row for row in self.api("GET", "guard")["events"] if row["id"] == event)["reminded"])
        self.api("POST", "guard/reminders", {"eventId": event, "action": "show"})
        self.assertTrue(next(row for row in self.api("GET", "guard")["events"] if row["id"] == event)["reminded"])
        self.api("POST", "guard/reminders", {"eventId": event, "action": "ignore"})
        self.api("POST", "guard/reminders", {"category": "running", "mode": "priority"})
        self.assertEqual(self.api("GET", "guard")["events"][0]["kind"], "running")
        self.assertFalse(next(row for row in self.api("GET", "guard")["events"] if row["id"] == event)["reminded"])
        route = "guard/events/" + event + "/handle"
        self.api("POST", route, expected=403, client=self.member)
        self.station.act({"action": "silent-next", "childId": front["childId"]})
        command = self.api("POST", route, {})["id"]
        self.station.tick()
        self.expire(command)
        self.wait_station(lambda: self.query("SELECT status FROM commands WHERE id='%s'" % command) == [("timeout",)])
        front["values"]["locked"] = True
        self.station.act({"action": "snapshot", "childId": front["childId"]})

        def lock_event():
            return next(row for row in self.api("GET", "guard")["events"] if row["id"] == event)

        self.assertIsNone(lock_event()["solvedAt"])
        front["seq"] += 1
        self.station.send("report", **self.station.routes[front["childId"]], source="receipt",
                          commandId=command, seq=front["seq"], values=front["values"])
        self.wait_station(lambda: lock_event()["solvedAt"] is not None)
        self.assertEqual(front["deliveries"], 1)

    def test_guard_configuration_checks_new_targets_and_keeps_unavailable_saved_targets(self):
        _, lock = self.add("smartLock", snapshot=False)
        _, watched = self.add("riceCooker")
        unlinked = self.api("POST", "furniture", {
            "name": "未接入的门锁", "typeId": "smartLock", "roomId": "kids", "x": 1, "y": 1, "placed": True,
        }, expected=201)
        path = "guard/config"
        self.api("PUT", path, {"entryId": unlinked["deviceId"]}, expected=409)
        self.api("PUT", path, {"devices": [unlinked["deviceId"]]}, expected=409)
        self.move(lock, "kids", placed=False)
        self.move(watched, "kids", placed=False)
        self.api("PUT", path, {"entryId": lock["deviceId"]}, expected=409)
        self.api("PUT", path, {"devices": [watched["deviceId"]]}, expected=409)

        self.move(lock, "kids")
        self.move(watched, "kids")
        saved = self.api("PUT", path, {"entryId": lock["deviceId"], "devices": [watched["deviceId"]]})
        self.move(lock, "kids", placed=False)
        self.move(watched, "kids", placed=False)
        self.assertEqual(self.api("PUT", path, dict(saved, freshnessSeconds=180)), dict(saved, freshnessSeconds=180))
        self.assertEqual(self.api("PUT", path, {"entryId": None, "devices": []})["devices"], [])
        self.api("PUT", path, {"entryId": lock["deviceId"], "devices": [watched["deviceId"]]}, expected=409)

    def test_scene_advice_keeps_each_target_and_latest_change_per_round(self):
        first, lamp = self.add("lamp")
        second, another = self.add("lamp")
        curtain, window = self.add("curtain")
        devices = [(first, lamp, "brightness", 80, 55), (second, another, "brightness", 70, 50),
                   (curtain, window, "curtain", 80, 5)]
        scene = self.scene([{"deviceId": device["deviceId"], "values": {key: start}}
                            for _, device, key, start, _ in devices])
        for round_id in range(3):
            run = self.run_scene(scene)["id"]
            self.result_after_poll(run, ["ok", "ok", "ok"])
            self.command(lamp, f"adjust-first-{round_id}", {"brightness": 65})
            self.station.tick()
            for _, device, key, _, value in devices:
                self.command(device, f"final-{device['deviceId']}-{round_id}", {key: value})
                self.station.tick()
        proposal = self.api("GET", "guard/scene-advice")[0]
        self.assertEqual({(row["key"], row["value"], len(row["evidence"])) for row in proposal["changes"]},
                         {("brightness", 55, 3), ("brightness", 50, 3), ("curtain", 5, 3)})
        action = {"action": "approve", "evidence": proposal["id"]}
        route = "guard/scene-advice/" + scene
        self.api("POST", route, action, expected=403, client=self.member)
        before = tuple(child["deliveries"] for child, _, _, _, _ in devices)
        self.api("POST", route, action)
        self.assertEqual(tuple(child["deliveries"] for child, _, _, _, _ in devices), before)
        run = self.run_scene(scene)["id"]
        self.result_after_poll(run, ["ok", "ok", "ok"])
        self.assertEqual(self.api("GET", "scene-runs/" + run)["definition"]["version"], proposal["version"] + 1)
        self.assertEqual(tuple(child["values"][key] for child, _, key, _, _ in devices), (55, 50, 5))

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

    def test_same_scene_tracks_outdoor_and_rechecks_indoor_before_cooling(self):
        child, ac = self.add("airConditioner")
        action = {"deviceId": ac["deviceId"], "climate": {"season": "summer"}}
        scene = self.scene([action])
        readings = {"temperature": 32, "humidity": 75}
        for outdoor, expected in [(30, 25), (35, 26)]:
            readings["outdoor"] = outdoor
            self.station.act({"action": "sample", "childId": child["childId"], "values": readings})
            run = self.run_scene(scene)["id"]
            result = self.result_after_poll(run, ["ok"])[0]["confirmedValues"]
            self.assertEqual(result["roomTemperature"], expected)
            self.assertTrue(result["power"])

        delayed = self.scene([dict(action, delay=1)])
        run = self.run_scene(delayed)["id"]
        self.result(run, ["waiting"])
        self.station.act({"action": "sample", "childId": child["childId"], "values": {"temperature": 24}})
        self.result(run, ["pending"])
        result = self.result_after_poll(run, ["ok"])[0]["confirmedValues"]
        self.assertEqual(result["roomTemperature"], 27)
        self.assertFalse(result["power"])

    def test_delayed_climate_uses_latest_outdoor_power_and_vacancy_with_original_plan(self):
        sensor, lamp = self.add("lamp")
        actuator, ac = self.add("airConditioner")
        actions = [
            {"deviceId": ac["deviceId"], "delay": 60, "climate": {"season": "summer", "outdoor": 30}},
            {"deviceId": lamp["deviceId"], "delay": 60, "onlyIfVacant": True, "values": {"power": False}},
        ]
        self.station.act({"action": "sample", "childId": sensor["childId"],
                          "values": {"temperature": 28.5, "humidity": 50, "outdoor": 30, "occupancy": "vacant"}})
        scene = self.scene(actions)
        run = self.run_scene(scene)["id"]
        self.assertIsNone(self.result(run, ["waiting", "waiting"])[0]["values"])
        self.api("PUT", "scenes/" + scene, {"name": "已改为冬季", "actions": [
            {"deviceId": ac["deviceId"], "climate": {"season": "winter"}},
        ]})
        self.station.act({"action": "sample", "childId": sensor["childId"],
                          "values": {"outdoor": 35, "occupancy": "present"}})
        self.station.act({"action": "physical", "childId": actuator["childId"], "values": {"power": True}})
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE scene_actions SET due=0 WHERE runId=?", (run,))
        self.result(run, ["pending", "skipped"])
        actual = self.result_after_poll(run, ["ok", "skipped"])
        self.assertEqual(actual[0]["confirmedValues"], {"power": True, "acMode": "制冷", "roomTemperature": 28})
        self.assertIn("室外 35 ℃", actual[0]["reason"])
        self.assertIn("有人", actual[1]["reason"])
        self.assertEqual(self.api("GET", "scene-runs/" + run)["definition"]["actions"], actions)
        self.assertEqual((sensor["deliveries"], actuator["deliveries"]), (0, 1))

    def test_expired_samples_skip_only_dependent_actions_at_due_time(self):
        sensor, lamp = self.add("lamp")
        actuator, ac = self.add("airConditioner")
        self.station.act({"action": "sample", "childId": sensor["childId"],
                          "values": {"temperature": 32, "humidity": 75, "outdoor": 35, "occupancy": "vacant"}})
        actions = [
            {"deviceId": ac["deviceId"], "delay": 60, "climate": {"season": "summer", "outdoor": 35}},
            {"deviceId": lamp["deviceId"], "delay": 60, "values": {"power": False}, "onlyIfVacant": True},
            {"deviceId": lamp["deviceId"], "delay": 60, "values": {"brightness": 70}},
        ]
        run = self.run_scene(self.scene(actions))["id"]
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE samples SET at=at-301")
        self.station.act({"action": "sample", "childId": sensor["childId"], "values": {"temperature": 33, "humidity": 70}})
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE scene_actions SET due=0 WHERE runId=?", (run,))
        self.result(run, ["skipped", "skipped", "pending"])
        actual = self.result_after_poll(run, ["skipped", "skipped", "ok"])
        self.assertIn("缺少室外温度", actual[0]["reason"])
        self.assertIn("未知", actual[1]["reason"])
        self.assertEqual((sensor["deliveries"], actuator["deliveries"]), (1, 0))

    def test_expired_room_window_blocks_manual_and_scheduled_conditions(self):
        sensor, lamp = self.add("lamp")
        actuator, ac = self.add("airConditioner")
        self.api("PUT", "house/rooms/kids/environment", {"lights": [lamp["deviceId"]], "sampleSeconds": 10})
        self.station.act({"action": "sample", "childId": sensor["childId"],
                          "values": {"temperature": 32, "humidity": 75, "outdoor": 35}})
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE samples SET at=at-15")
        actions = [{"deviceId": ac["deviceId"], "climate": {"season": "summer", "outdoor": 35}}]
        skipped = self.result(self.run_scene(self.scene(actions))["id"], ["skipped"])
        self.assertIn("缺少室温、室外温度、湿度", skipped[0]["reason"])
        scene = self.api("POST", "scenes", {
            "name": "失效条件", "actions": actions, "scheduledAt": time.time() + 0.8,
            "trigger": {"deviceId": lamp["deviceId"], "metric": "temperature", "above": 28},
        })["id"]
        self.assertEqual(self.run_scene(scene, expected=409)["code"], "sensor_reading_missing")
        path = "scenes/" + scene + "/runs"
        self.wait_station(lambda: len(self.api("GET", path)) == 2)
        self.assertEqual({(run["source"], run["rejection"]["code"]) for run in self.api("GET", path)},
                         {("manual", "sensor_reading_missing"), ("schedule", "sensor_reading_missing")})
        self.assertEqual((sensor["deliveries"], actuator["deliveries"]), (0, 0))

    def test_restart_discards_precomputed_climate_values_and_old_connection_readings(self):
        sensor, _ = self.add("lamp")
        actuator, ac = self.add("airConditioner")
        self.station.act({"action": "sample", "childId": sensor["childId"],
                          "values": {"temperature": 32, "humidity": 75, "outdoor": 35}})
        climate = {"season": "summer", "outdoor": 35}
        scene = self.scene([{"deviceId": ac["deviceId"], "delay": 60, "climate": climate}])
        run = self.run_scene(scene)["id"]
        self.stop_server(self.server)
        # 模拟旧版服务停机时已计算、尚未下发的温控动作。
        old = {"climate": climate, "values": {"power": True, "acMode": "制冷", "roomTemperature": 26}}
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE scene_actions SET data=? WHERE runId=?", (json.dumps(old), run))
        self.start_server()
        self.station.backend = self.base
        self.station.act({"action": "reconnect"})
        for child in (sensor, actuator):
            self.station.act({"action": "snapshot", "childId": child["childId"]})
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE scene_actions SET due=0 WHERE runId=?", (run,))
        skipped = self.result(run, ["skipped"])[0]
        self.assertIn("缺少室温、室外温度、湿度", skipped["reason"])
        self.assertIsNone(skipped["values"])
        self.assertEqual(self.api("GET", "scenes/" + scene)["actions"][0]["climate"], climate)
        self.station.tick()
        self.assertEqual(actuator["deliveries"], 0)

    def test_room_climate_uses_confirmed_sensor_and_keeps_independent_action(self):
        sensor, lamp = self.add("lamp")
        actuator, ac = self.add("airConditioner")
        scene = self.scene(
            [
                {"deviceId": lamp["deviceId"], "values": {"power": True}},
                {
                    "deviceId": ac["deviceId"],
                    "climate": {"season": "summer"},
                },
            ]
        )
        run = self.run_scene(scene)["id"]
        self.station.tick()
        rows = self.result(run, ["ok", "skipped"])
        self.assertIn("缺少室温、室外温度、湿度", rows[1]["reason"])
        self.station.act(
            {
                "action": "sample",
                "childId": sensor["childId"],
                "values": {"temperature": 32, "humidity": 75, "outdoor": 35},
            }
        )
        run = self.run_scene(scene)["id"]
        self.station.tick()
        rows = self.result(run, ["ok", "ok"])
        self.assertIn("目标 26 ℃", rows[1]["reason"])
        self.assertIn("24～28 ℃", rows[1]["reason"])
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
                    "climate": {"season": "summer"},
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

        reading(sensor, {"temperature": 28, "outdoor": 30})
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
        reading(sensor, {"temperature": 28, "outdoor": 30})
        check_reason("skipped", "缺少湿度")


class PolicyAndMigration(unittest.TestCase):
    def test_climate_targets_stopping_band_and_missing_readings(self):
        for season, indoor, outdoor, humidity, target in [
            ("summer", 28, 30, 50, 27),
            ("summer", 32, 35, 75, 26),
            ("winter", 14, 0, 40, 21),
            ("winter", 17, 7, 55, 20),
        ]:
            decision, reason = climate_decision(
                {"season": season},
                {"temperature": indoor, "humidity": humidity, "outdoor": outdoor},
                False,
            )
            self.assertEqual(decision["roomTemperature"], target)
            self.assertIn("18～22 ℃" if season == "winter" else "24～28 ℃", reason)
        for indoor, previous, expected in [
            (27, False, True),
            (26.5, True, True),
            (26.5, False, False),
            (26, True, False),
        ]:
            decision, _ = climate_decision(
                {"season": "summer", "fixedTarget": 26},
                {"temperature": indoor, "humidity": 70, "outdoor": 30},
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
