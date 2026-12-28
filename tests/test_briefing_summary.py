"""本地 AI 简报只使用可核对依据，且摘要输入不包含账号身份。"""
import json
import unittest
import time
from io import BytesIO
from unittest.mock import patch

from backend.services import briefing_summary as summary


class LocalBriefingSummaryTests(unittest.TestCase):
    def tearDown(self):
        summary.clear_cache()

    def source(self):
        return {
            "metrics": {"periodHours": 24, "successfulCommands": 2,
                        "failedCommands": 0, "onlineDevices": 1, "visibleDevices": 1,
                        "unresolvedReminders": 0, "planCount": 0, "recordCount": 1,
                        "activityCount": 1, "truncated": False},
            "facts": [{"id": "c-test", "at": 1760000000, "category": "command",
                       "status": "ok", "text": "客厅 · 阅读灯 · 电源开"}],
            "plans": [],
        }

    def response(self, payload):
        class Result(BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        return Result(json.dumps({"choices": [{"message": {"content": json.dumps(payload)}}]},
                                 ensure_ascii=False).encode())

    def test_local_request_uses_schema_and_only_highlights_existing_facts(self):
        opener = type("Opener", (), {})()
        captured = {}
        def open_local(request, timeout):
            captured.update(url=request.full_url, body=json.loads(request.data), timeout=timeout)
            return self.response({"overview": "近期设备操作均已完成。", "highlightIds": ["c-test"]})
        opener.open = open_local
        with patch.object(summary, "build_opener", return_value=opener) as build:
            overview, highlights = summary._ask_model(self.source())
        self.assertEqual(overview, "近期设备操作均已完成。")
        self.assertEqual(highlights, ["c-test"])
        self.assertEqual(captured["url"], summary.MODEL_URL)
        self.assertEqual(captured["timeout"], 30)
        self.assertEqual(captured["body"]["response_format"]["type"], "json_schema")
        self.assertIn("阅读灯", captured["body"]["messages"][1]["content"])
        self.assertNotIn("username", captured["body"]["messages"][1]["content"])
        build.assert_called_once()

    def test_unrecognized_highlight_is_rejected(self):
        opener = type("Opener", (), {})()
        opener.open = lambda request, timeout: self.response(
            {"overview": "电源刚刚打开。", "highlightIds": ["private-event"]})
        with patch.object(summary, "build_opener", return_value=opener):
            with self.assertRaises(ValueError):
                summary._ask_model(self.source())

    def test_rule_fallback_uses_computed_facts(self):
        source = self.source()
        source["metrics"]["failedCommands"] = 1
        source["metrics"]["unresolvedReminders"] = 2
        text = summary._fallback(source)
        self.assertIn("2项守护提醒", text)
        self.assertNotIn("成员", text)

    def test_cache_is_isolated_per_member_and_house(self):
        source = self.source()
        info = {"houseId": "home", "username": "admin"}
        with patch.object(summary, "_ask_model", return_value=("本地总结。", ["c-test"])):
            first = summary.summarize(source, info, 10)
            self.assertEqual(first["mode"], "pending")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                result = summary.summarize(source, info, 10)
                if result["mode"] == "local-model":
                    break
                time.sleep(.01)
            first = result
        self.assertEqual(first["mode"], "local-model")
        self.assertEqual(first["highlights"][0]["id"], "c-test")
        with patch.object(summary, "_ask_model", side_effect=AssertionError("should use cache")):
            cached = summary.summarize(source, info, 10)
        self.assertTrue(cached["cached"])
        with patch.object(summary, "_ask_model", return_value=("成员独立总结。", [])):
            member = summary.summarize(source, {"houseId": "home", "username": "member"}, 10)
            self.assertEqual(member["mode"], "pending")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                isolated = summary.summarize(source, {"houseId": "home", "username": "member"}, 10)
                if isolated["mode"] == "local-model":
                    break
                time.sleep(.01)
        self.assertEqual(isolated["overview"], "成员独立总结。")


if __name__ == "__main__":
    unittest.main()
