"""Local retrieval, dialogue boundaries and actions on a fresh snapshot."""

import json
import unittest
from io import BytesIO
from unittest.mock import patch
from fastapi import HTTPException

import test_keeper_intent
import housekeeper
import keeper_dialogue


class Dialogue(unittest.TestCase):
    def setUp(self):
        test_keeper_intent.IntentTests.setUp(self)
        self.v["devices"].extend(
            [
                dict(
                    id="win",
                    name="厨房窗",
                    kind="contact",
                    room="k",
                    level=1,
                    issue="",
                    last=None,
                    keys=["contact"],
                    values={"contact": False},
                ),
                dict(
                    id="lamp",
                    name="厨房主灯",
                    kind="lamp",
                    room="k",
                    level=2,
                    issue="",
                    last=None,
                    keys=["power", "brightness"],
                    values={"power": False, "brightness": 50},
                ),
            ]
        )
        self.v["environment"] = {"k": {"air": {"value": 23}}}
        self.v["keeper"]["presets"] = {"lamp": {"brightness": 67}}

    def send(self, q, *outputs, **extra):
        self.model.open.side_effect = [
            BytesIO(json.dumps({"choices": [{"message": {"content": text}}]}).encode()) for text in outputs
        ]
        return housekeeper.ask(None, "home", housekeeper.Question(question=q, **extra))

    def test_retrieval_and_history_are_bounded(self):
        q = "外面好像快下雪了 我有点怕"
        text = "天气变化让你心里不踏实，要不要先看看门窗？"
        result = self.send(
            q, "交流/门窗+照明", "A|" + text, history=[dict(question="我在厨房", reply="怎么了？")]
        )
        self.assertEqual(result["mode"], "local-model")
        self.assertNotIn("ticket", result)
        self.assertEqual(result["answer"], text)
        prompts = [
            json.loads(call.args[0].data)["messages"][-1]["content"]
            for call in self.model.open.call_args_list
        ]
        self.assertNotIn("我在厨房", prompts[0])
        self.assertIn("我在厨房", prompts[1])
        self.assertIn("怎么了", prompts[1])
        for prompt in prompts:
            self.assertNotIn("排风扇", prompt)
            self.assertNotIn("23℃", prompt)
        self.assertNotIn("厨房窗", prompts[0])
        self.assertIn("厨房窗", prompts[1])
        self.assertIn("67%", prompts[1])
        option = result["followUps"][0]
        self.assertEqual(option["label"], "检查门窗")
        self.assertEqual(self.send(q, suggestion=option["key"])["rows"][0]["device"], "win")
        self.assertEqual(self.model.open.call_count, 2)
        happy = self.send("外面好像快下雪了，我好期待", "交流/聊天", "无|要是真下起来，窗外一定很美吧？")
        self.assertEqual(happy["followUps"], [])
        self.assertEqual(happy["evidence"], [])
        self.assertNotIn("厨房窗", str(self.model.open.call_args.args[0].data.decode()))

    def test_button_rechecks_new_permissions_and_state(self):
        q = "我一个人待在厨房有点慌"
        r = self.send(q, "交流/照明", "A|开盏灯会不会让你安心一点？")
        self.assertNotIn("ticket", r)
        key = r["followUps"][0]["key"]
        preview = self.send(q, suggestion=key)
        self.assertIn("ticket", preview)
        self.assertIn("67%", preview["rows"][0]["status"])
        lamp = self.v["devices"][-1]
        self.assertFalse(lamp["values"]["power"])
        for change in (dict(level=1), dict(issue="离线"), dict(values=dict(power=True, brightness=100))):
            with patch.dict(lamp, change), self.assertRaises(HTTPException):
                self.send(q, suggestion=key)
        with self.assertRaises(HTTPException):
            self.send("卫生间", suggestion=key)
        with self.assertRaises(HTTPException):
            self.send(q, suggestion="执行:开锁")

    def test_invalid_or_stale_prose_never_becomes_a_command(self):
        q = "外面好像快下雪了 我有点怕"
        result = self.send(q, "交流/门窗", "A|要不要我帮你确认门窗是否都关好了？")
        self.assertEqual(result["followUps"][0]["key"], "门窗")
        for output in ("A|我已经关了空调。", "Z|要不要关空调？", "无|现在室温34℃。", "开门", "无|" + q):
            result = self.send(q, "交流/门窗", output)
            self.assertNotIn("ticket", result)
            self.assertNotIn("制冷", result["answer"])
            self.assertNotIn("followUps", result)
            self.assertEqual(result["mode"], "fallback")
        window = dict(self.v["devices"][1], values=dict(contact=True))
        self.current.side_effect = [
            self.v,
            dict(self.v, devices=[self.v["devices"][0], window, self.v["devices"][2]]),
        ]
        changed = self.send(q, "交流/门窗", "A|需要看看门窗吗？")
        self.assertIn("变化", changed["answer"])
        self.assertNotIn("followUps", changed)
        self.current.side_effect = [self.v, dict(self.v, devices=self.v["devices"][:1])]
        with self.assertRaises(HTTPException):
            self.send(q, "交流/门窗", "A|需要看看门窗吗？")

    def test_gas_control_and_forecast_take_precedence(self):
        self.assertIn("撤离", self.send("厨房有煤气味", "交流/空气")["answer"])
        self.assertIn("ticket", self.send("外面下雪了，打开厨房主灯", "交流/门窗"))
        self.assertIn("预报", self.send("明天会下雪吗", "交流/聊天")["answer"])
        with patch.dict("os.environ", QI_LOCAL_AI="0"):
            r = self.send("外面好像快下雪了 我有点怕")
            self.assertNotIn("外面下雪了", r["answer"])
            self.assertNotIn("ticket", r)
        self.assertFalse(keeper_dialogue.lookup(self.v, "不用开灯", {"照明"}).options)
