"""Personal routines, preference boundaries and revalidated proactive advice."""
import json
import sqlite3
import time
import unittest
from unittest.mock import patch
from contextlib import closing
import test_phase4
import keeper_learning


class Insights(unittest.TestCase):
    def test_model_only_ranks_verified_facts(self):
        facts=[dict(id="0",text="建议保存偏好。",reason="近期亮度 65%。")]
        with patch.dict("os.environ",QI_LOCAL_AI="1"), patch.object(keeper_learning,"insights",return_value=("uid",facts)), \
                patch.object(keeper_learning,"answer_from_facts",return_value=("已经保存到个人偏好。",facts,"local-model")):
            result=keeper_learning.insight(None,"home")
            self.assertEqual(result["text"],facts[0]["text"])
            self.assertEqual(result["basis"],[facts[0]["reason"]])


class Memory(unittest.TestCase):
    service = test_phase4.NewHome.service
    device = test_phase4.NewHome.device
    wait = test_phase4.NewHome.wait

    def setUp(self):
        test_phase4.NewHome.setUp(self)
        self.p = self.path+"housekeeper/"
        self.ac = self.device(self.a.state(),"airConditioner")["id"]

    def test_personal_presets(self):
        p = self.p
        lamp = self.device(self.a.state(),"lamp")["id"]
        self.b.call("/api/join",self.a.call(self.path+"invite",{}))
        for values in ({"power":True},{"target":14},{"target":True},{"brightness":25},{}):
            self.a.call(p+"preference",dict(device=self.ac,values=values),422)
        self.a.call(p+"preference",dict(device=self.ac,values=dict(target=26,fan=1)))
        self.assertFalse(self.b.state()["keeper"]["presets"])
        self.assertNotIn("ticket",self.b.call(p+"ask",dict(question="空调调成我喜欢的温度")))
        self.a.call(p+"preference",dict(device=lamp,values=dict(brightness=65,kelvin=3500)))
        reply = self.a.call(p+"ask",dict(question="我的设备偏好是什么？"))
        self.assertEqual(len(reply["rows"]),2)
        self.assertNotIn("ticket",reply)
        ask = lambda q:self.a.call(p+"ask",dict(question=q))
        self.assertEqual(len(ask("按我平时的习惯来")["choices"]),2)
        self.assertNotIn("ticket",ask("不要按我平时的习惯来"))
        draft = ask("帮我把客厅灯调成平时喜欢的样子")
        self.assertIn("65%",draft["rows"][0]["status"])
        self.assertIn("3500K",draft["rows"][0]["status"])
        self.a.call(p+"preference",dict(device=lamp))
        self.a.call(p+"decision",dict(ticket=draft["ticket"],confirm=True),409)
        preview = ask("空调调成我喜欢的温度")
        self.assertEqual(preview["rows"][0]["status"],"目标温度 26℃")
        self.a.call(p+"decision",dict(ticket=preview["ticket"],confirm=True))
        self.wait(lambda v:self.device(v,"airConditioner")["values"]["target"]==26)

    def test_learning_on_off_clear(self):
        p = self.p
        def repeat(actor,temp):
            stamp = self.a.state()["clock"]["stamp"]
            with closing(sqlite3.connect(self.db)) as db,db:
                for day in (1,2,3):
                    db.execute("""INSERT INTO events(home,device,actor,action,stamp,result,payload,created)
                                 VALUES(?,?,?,'调温',?,'成功',?,?)""",
                               (self.home,self.ac,actor,stamp-day*86400,json.dumps(dict(target=temp)),time.time()))
        repeat("bob",27)
        self.assertFalse(self.a.call(p+"learning")["scenes"])
        self.a.call(p+"memory",dict(action="暂停"))
        repeat("alice",25)
        self.a.call(p+"memory",dict(action="开启"))
        self.assertFalse(self.a.call(p+"learning")["suggestions"])
        repeat("alice",26)
        learn = self.a.call(p+"learning")
        self.assertEqual(learn["suggestions"][self.ac]["target"]["value"],26)
        tip = learn["scenes"][0]
        self.assertTrue(tip["regular"])
        self.assertEqual(tip["draft"]["at"],"18:30")
        self.assertTrue(self.a.call(p+"insight")["text"])
        self.a.call(p+"choices",dict(key=tip["key"],action="忽略"))
        self.assertEqual(len(self.a.call(p+"learning")["hidden"]),1)
        self.a.call(p+"choices",dict(key=tip["key"],action="恢复"))
        self.assertEqual(len(self.a.call(p+"learning")["scenes"]),1)
        self.a.call(p+"preference",dict(device=self.ac,values=dict(target=27)))
        logs = self.a.state()["logs"]
        self.a.call(p+"memory",dict(action="清除记录"))
        self.assertFalse(self.a.call(p+"learning")["suggestions"])
        self.assertEqual(self.a.state()["logs"],logs)
        self.assertEqual(self.a.state()["keeper"]["presets"][self.ac]["target"],27)

    def test_discoveries_are_independent_and_private(self):
        p = self.p
        lamp = self.device(self.a.state(),"lamp")["id"]
        self.b.call("/api/join",self.a.call(self.path+"invite",{}))
        stamp = self.a.state()["clock"]["stamp"]
        with closing(sqlite3.connect(self.db)) as db,db:
            for day in (1,2,3):
                for did,values in [(lamp,dict(brightness=40)),(self.ac,dict(target=25))]:
                    db.execute("""INSERT INTO events(home,device,actor,action,stamp,result,payload,created)
                                 VALUES(?,?,?,'手动操作',?,'成功',?,?)""",
                               (self.home,did,"alice",stamp-86400*day,json.dumps(values),time.time()))
        def cards():
            return self.a.call(p+"learning")
        initial = cards()
        ac_key = initial["preferenceKeys"][self.ac]
        lamp_key = initial["preferenceKeys"][lamp]
        self.assertNotEqual(lamp_key,ac_key)
        self.assertEqual(len(initial["scenes"]),1)
        self.b.call(p+"choices",dict(key=lamp_key,action="忽略"),403)
        self.a.call(p+"choices",dict(key=lamp_key,action="忽略"))
        self.assertEqual(cards()["preferenceKeys"],{self.ac:ac_key})
        self.assertEqual(cards()["scenes"],initial["scenes"])
        self.a.call(p+"choices",dict(key=lamp_key,action="恢复"))
        self.assertEqual(cards()["preferenceKeys"],initial["preferenceKeys"])
        before=self.device(self.a.state(),"lamp")["values"]
        self.a.call(p+"preference",dict(device=lamp,values=dict(brightness=40)))
        self.assertEqual(cards()["preferenceKeys"],{self.ac:ac_key})
        self.assertEqual(self.device(self.a.state(),"lamp")["values"],before)
        self.assertEqual(len(cards()["suggestions"][lamp]["brightness"]["evidence"]),3)
        self.a.call(self.path+"rules",dict(rule=initial["scenes"][0]["draft"]))
        self.assertFalse(cards()["scenes"])
        self.assertEqual(cards()["preferenceKeys"],{self.ac:ac_key})
        self.a.call(p+"choices",dict(key=ac_key,action="明天再看"))
        self.assertFalse(cards()["preferenceKeys"])
        self.a.call(p+"insight",status=409)
        self.sim.call(self.world,dict(local="2026-12-21T18:30",speed=0))
        self.assertEqual(cards()["preferenceKeys"],{self.ac:ac_key})

    def test_recheck_environment_before_applying(self):
        p = self.p
        for r in self.a.state()["rules"]:
            if r["rule"]["kind"]=="comfort" and r["enabled"]:
                self.a.call(self.path+"rules/"+r["id"]+"/toggle",{})
        self.a.call(p+"preference",dict(device=self.ac,values=dict(target=25)))
        self.sim.call("/climate/"+self.room,{"air":32})
        empty = self.wait(lambda v:v["environment"][self.room]["air"]["value"]==32)
        self.assertFalse(any(a["device"]==self.ac for a in empty["keeper"]["advice"]))
        self.sim.call(self.world,{"people":1})
        v = self.wait(lambda v:any(a["device"]==self.ac for a in v["keeper"]["advice"]))
        key = next(a["key"] for a in v["keeper"]["advice"] if a["device"]==self.ac)
        draft = self.a.call(p+"advice",dict(key=key))
        self.assertIn("25℃",draft["rows"][0]["status"])
        self.sim.call("/climate/"+self.room,{"air":24})
        self.wait(lambda v:not any(a["key"]==key for a in v["keeper"]["advice"]))
        self.a.call(p+"decision",dict(ticket=draft["ticket"],confirm=True),409)
        self.assertFalse(self.device(self.a.state(),"airConditioner")["power"])
