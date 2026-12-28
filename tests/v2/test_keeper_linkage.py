"""Exercise advice against a private simulated family and the real rule engine."""
import unittest
from datetime import datetime,timedelta
import test_phase4
from environment import zone
from keeper_advice import recommendations


class LinkedAdvice(unittest.TestCase):
    service = test_phase4.NewHome.service
    device = test_phase4.NewHome.device
    wait = test_phase4.NewHome.wait

    def setUp(self):
        test_phase4.NewHome.setUp(self)
        self.p = self.path+"housekeeper/"
        v=self.a.state()
        self.comfort = next(r["id"] for r in v["rules"] if r["rule"]["kind"]=="comfort")
        # Start beyond the initial real-time watermark even when the fixture rewound its clock.
        latest=max([v["clock"]["stamp"],*(r.get("water",0) for r in v["rules"])])
        self.date=(datetime.fromtimestamp(latest,zone(v["home"]["zone"])).date()+timedelta(days=1)).isoformat()

    def jump(self,hm,people=1):
        self.sim.call(self.world,dict(local=self.date+"T"+hm,speed=0,people=people))
        return self.wait(lambda v:self.device(v,"people")["values"].get("people")==people
                         and (not people or v["keeper"]["guard"]["phase"] in ("未开启","守护结束"))
                         and not self.device(v,"curtain")["issue"]
                         and all(r.get("water",0)>=v["clock"]["stamp"] for r in v["rules"]
                                 if r["rule"]["kind"]=="time" and r["enabled"]))

    def toggle(self,rid):
        self.a.call(self.path+"rules/"+rid+"/toggle",{})

    def climate(self,temp):
        self.sim.call("/climate/"+self.room,dict(air=temp))
        return self.wait(lambda v:v["environment"][self.room]["air"]["value"]==temp)

    def test_bedtime_and_comfort_independent(self):
        self.toggle(self.comfort)
        self.jump("22:10")
        v=self.climate(32)
        tips=v["keeper"]["advice"]
        sleep=next(a for a in tips if a.get("question"))
        hot=next(a for a in tips if a.get("ruleId")==self.comfort)
        self.assertIn("已暂停",hot["why"])
        self.assertTrue(hot["values"]["power"])
        self.assertEqual(hot["draft"]["at"],"22:10")
        self.assertTrue(self.a.call(self.path+"rules/preview",dict(rule=hot["draft"]))["ready"])
        for key,value in (("2",28),("3",True)):
            self.assertFalse(self.a.call(self.path+"rules/preview",dict(rule=hot["draft"],assume={key:value}))["ready"])
        self.assertEqual(sleep["draft"]["at"],"22:00")
        preview=self.a.call(self.p+"advice",dict(key=sleep["key"]))
        self.assertIn("晚安",preview["answer"])
        self.assertTrue(any(row["status"]=="夜晚" for row in preview["rows"]))
        self.a.call(self.p+"choices",dict(key=sleep["key"],action="明天再看"))
        k=self.a.state()["keeper"]
        self.assertEqual(k["deferred"],[dict(key=sleep["key"],title=sleep["title"])])
        self.assertIn(hot,k["advice"])
        self.a.call(self.p+"decision",dict(ticket=preview["ticket"],confirm=True),409)
        self.a.call(self.p+"choices",dict(key=sleep["key"],action="恢复"))
        self.assertFalse(self.a.state()["keeper"]["deferred"])
        preview=self.a.call(self.p+"advice",dict(key=sleep["key"]))
        self.toggle(sleep["sceneId"])
        self.a.call(self.p+"decision",dict(ticket=preview["ticket"],confirm=True),409)
        self.assertEqual(self.a.state()["home"]["mode"],"日常")
        self.toggle(self.comfort)
        v=self.wait(lambda v:self.device(v,"airConditioner")["power"] and any(
            a.get("ruleId")==self.comfort and "调节中" in a["why"] for a in v["keeper"]["advice"]))
        active=next(a for a in v["keeper"]["advice"] if a.get("ruleId")==self.comfort)
        self.assertIsNone(active["values"])
        self.assertNotIn("draft",active)
        self.assertIn("目标 24℃",active["why"])
        self.assertTrue(any(a.get("question") for a in v["keeper"]["advice"]))
        self.assertNotIn("sceneId",next(a for a in v["keeper"]["advice"] if a.get("question")))
        self.a.call(self.p+"choices",dict(key=active["key"],action="忽略"))
        self.assertFalse(self.a.state()["keeper"]["deferred"])

    def test_combined_time_and_temperature_rule(self):
        self.toggle(self.comfort)
        self.jump("11:59")
        v=self.climate(32)
        curtain=self.device(v,"curtain")["id"]
        tip=next(t for t in v["keeper"]["advice"] if t["device"]==curtain)
        draft=tip["draft"]
        self.assertEqual(draft["at"],"12:00")
        self.assertEqual(draft["actions"],[dict(device=curtain,values=dict(curtain=30))])
        def check(**assume):
            return self.a.call(self.path+"rules/preview",dict(rule=draft,assume=assume))["ready"]
        self.assertTrue(check())
        self.assertFalse(check(**{"0":0}))
        self.assertFalse(check(**{"1":"离家"}))
        self.assertFalse(check(**{"2":28}))
        self.assertFalse(check(**{"3":0}))
        self.assertEqual(len(v["rules"]),len(self.a.state()["rules"]))
        rid=self.a.call(self.path+"rules",dict(rule=draft))["id"]
        linked=next(t for t in self.a.state()["keeper"]["advice"] if t.get("ruleId")==rid)
        self.assertNotIn("draft",linked)
        self.sim.call(self.world,dict(speed=60))
        v=self.wait(lambda v:self.device(v,"curtain")["values"]["curtain"]==30)
        self.assertTrue(any(x["rule"]==rid for x in v["reports"]))
        self.assertFalse(any(t.get("ruleId")==rid for t in v["keeper"]["advice"]))

    def test_time_boundaries_and_visibility(self):
        v=self.jump("07:30")
        self.assertTrue(any("晨光" in t["title"] for t in v["keeper"]["advice"]))
        v=self.jump("19:50")
        evening=next(t for t in v["keeper"]["advice"] if "晚间合帘" in t["title"])
        self.assertIn("20:00",evening["why"])
        self.assertIsNone(evening["values"])
        self.assertNotIn("draft",evening)
        self.a.call(self.path+"rules/"+evening["ruleId"]+"/skip",{})
        self.assertIn("跳过下次",next(t["why"] for t in self.a.state()["keeper"]["advice"]
                                     if t["key"]==evening["key"]))
        v=self.jump("20:10")
        after=next(t for t in v["keeper"]["advice"] if t["key"]==evening["key"])
        self.assertIn("不会补跑",after["why"])
        self.assertEqual(after["values"],dict(curtain=0))
        self.assertNotEqual(self.device(v,"curtain")["values"]["curtain"],0)
        v=self.jump("19:50")
        self.assertIn("回拨",next(t["why"] for t in v["keeper"]["advice"] if t["key"]==evening["key"]))
        self.assertFalse(any(p["id"]==evening["ruleId"] and p["stamp"]-v["clock"]["stamp"]<3600
                             for p in v["keeper"]["plans"]))
        v.update(role="member",rules=[],reports=[])
        v["keeper"]["plans"]=[]
        self.assertTrue(all(not t.get("ruleId") and not t.get("draft") for t in recommendations(v)))
        v=self.jump("22:10",0)
        self.assertFalse(any(t.get("question") or t.get("draft") for t in v["keeper"]["advice"]))
