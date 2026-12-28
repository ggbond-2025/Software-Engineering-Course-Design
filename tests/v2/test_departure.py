import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend-v2"))
from departure import checks
from housekeeper import direct


def device(kind, name, **values):
    return dict(kind=kind, id=name, name=name, room="a", values=values, issue="", last=None)


class Departure(unittest.TestCase):
    def test_reply_conclusion_separates_sources(self):
        from housekeeper import conclusion
        self.assertEqual(conclusion("回答：**客厅灯亮度为75%**。依据：evidence 1。"), "客厅灯亮度为75%。")
        self.assertEqual(conclusion("依据：evidence 1。"), "")
        self.assertEqual(conclusion("状态正常。\n另一段"), "")

    def test_reply_lines_preserve_names_results_and_dates(self):
        from unittest.mock import patch
        import housekeeper
        now = 1780000000
        lamp = dict(device("lamp","阅读灯 · 右侧",power=True,brightness=75),level=2)
        log = dict(stamp=now-3,name=lamp["name"],device=lamp["id"],action="电源 · 关",result="响应超时")
        plan = dict(name="定时 · 阅读",id="1",stamp=now+60,skip=True)
        v = dict(clock={"stamp":now},home={"zone":"UTC"},rooms=[],devices=[lamp],rules=[],logs=[log],
                 reports=[],keeper=dict(watch=None,plans=[plan],alerts=[],reminders=[]))
        with patch.dict("os.environ", QI_LOCAL_AI="0"), patch.object(housekeeper,"current",return_value=v):
            def ask(q):
                return housekeeper.respond(None,"home",q)
            dim = ask("阅读灯 · 右侧的亮度是多少？")
            self.assertIn("75%",dim["answer"])
            self.assertNotIn("台设备",dim["answer"])
            activity = ask("最近有哪些操作？")["rows"][0]
            self.assertEqual(activity["title"],lamp["name"])
            self.assertIn("电源 · 关",activity["detail"])
            self.assertEqual(activity["status"],"响应超时")
            self.assertTrue(activity["attention"])
            self.assertEqual(ask("有哪些计划？")["rows"][0]["status"],"跳过下次")
            self.assertEqual(ask("有提醒吗？")["rows"],[])
            v["logs"] = [dict(log,stamp=now-i) for i in range(8)]
            self.assertEqual(len(ask("最近有哪些操作？")["rows"]),8)

    def test_summary_does_not_repeat_live_totals_or_invent_activity(self):
        from unittest.mock import patch
        import housekeeper
        lamp = dict(device("lamp","阅读灯",power=True),level=2)
        v = dict(uid="user",role="member",clock={"stamp":1780000000},home={"zone":"UTC"},rooms=[],
                 devices=[lamp],rules=[],logs=[],reports=[],keeper=dict(watch=None,plans=[],alerts=[],reminders=[]))
        v["keeper"]["plans"]=[dict(name="晚间合帘",id="p",stamp=v["clock"]["stamp"]+60,skip=False)]
        with patch.dict("os.environ", QI_LOCAL_AI="1"), patch.object(housekeeper,"current",return_value=v), \
                patch.object(housekeeper,"answer_from_facts") as model:
            reply = housekeeper.respond(None,"home")
            model.assert_not_called()
            self.assertIn("暂无可见的操作记录",reply["answer"])
            self.assertEqual(reply["evidence"],[])
            self.assertEqual(reply["devices"],[])
            self.assertNotIn("在线",reply["answer"])
            self.assertNotIn("亮着",reply["answer"])

    def test_summary_separates_activity_from_current_state_and_alerts(self):
        from unittest.mock import patch
        import housekeeper
        now=1780000000
        lamp=dict(device("night","小夜灯",power=True),level=2)
        fan=dict(device("exhaustFan","排风扇",power=True),level=2)
        entry=dict(stamp=now-3,device=lamp["id"],name=lamp["name"],action="电源 开",result="成功",run=7)
        latest=dict(entry,stamp=now,device=fan["id"],name=fan["name"],run=None)
        v=dict(uid="x",role="owner",clock={"stamp":now},home={"zone":"UTC"},rooms=[],
               devices=[lamp,fan],rules=[],logs=[latest,dict(latest,stamp=now-1,action="电源 关"),entry],
               reports=[dict(id=7,stamp=now-3,name="晚安",summary="手动运行",result="完成")],
               keeper=dict(watch=None,plans=[],alerts=[dict(id=fan["id"],status="离家期间仍在运行")],reminders=[]))
        with patch.dict("os.environ", QI_LOCAL_AI="1"), patch.object(housekeeper,"current",return_value=v), \
                patch.object(housekeeper,"answer_from_facts") as model:
            fallback=housekeeper.respond(None,"home",use_model=False)
            self.assertEqual(len(fallback["evidence"]),2)
            self.assertIn("排风扇",fallback["answer"])
            self.assertNotIn("小夜灯",str(fallback))
            self.assertEqual(fallback["devices"],[])
            for text in ("有一盏灯亮着。","2 台设备在线，已完成晚安。","排风扇已开启。"):
                model.side_effect=lambda prompt,context,refs:(text,refs,"local-model")
                self.assertEqual(housekeeper.respond(None,"home"),fallback)
            def recap(prompt,context,refs):
                self.assertNotIn("亮灯数",context)
                self.assertEqual([r["type"] for r in refs],["activity","activity"])
                return "排风扇操作成功。",refs[:1],"local-model"
            model.side_effect=recap
            reply=housekeeper.respond(None,"home")
            self.assertEqual(reply["mode"],"local-model")
            self.assertEqual(reply["devices"],[])
            self.assertEqual(len(housekeeper.respond(None,"home","最近有哪些操作？",use_model=False)["rows"]),4)

    def test_partial_readings_and_unconfirmed_commands(self):
        devices = [
            device("smartDoor", "大门", locked=False),
            device("contact", "小窗"),
            dict(device("smartLock", "侧门", locked=True), last={"result": "处理中"}),
            dict(device("readingLamp", "台灯", power=False), last={"result": "响应超时"}),
        ]
        groups = {g["key"]: g["summary"] for g in checks(devices)}
        self.assertEqual(groups["openings"], "2 处待核实")
        self.assertEqual(groups["locks"], "1 把未锁，1 把待核实")
        self.assertEqual(groups["lights"], "1 盏待核实")

    def test_room_scope_and_no_model_limit(self):
        rooms = {"a":"书房", "b":"客厅"}
        devices = [device("lamp", f"顶灯{i}", power=True) for i in range(22)]
        devices.append(dict(device("night", "小夜灯", power=False), room="b"))
        view = dict(devices=devices, departure=checks(devices), clock={"stamp": 1})
        result = direct(view, "出门前检查", rooms)
        self.assertEqual(len(result["devices"]), 22)
        self.assertEqual(len(result["rows"]), 22)
        self.assertIn("22 盏亮着", result["answer"])
        self.assertEqual(direct(view, "客厅哪些灯开着？", rooms)["devices"], [])
        self.assertEqual(len(direct(view, "顶灯10开着吗？", rooms)["devices"]), 1)
