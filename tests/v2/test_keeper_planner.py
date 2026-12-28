"""Comfort plans, selective execution and proactive reminders in isolated homes."""
import json
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

import test_phase4
import test_keeper_intent
import keeper_state
from db import Store


class Proposals(unittest.TestCase):
    setUp=test_keeper_intent.IntentTests.setUp
    ask=test_keeper_intent.IntentTests.ask

    def test_lighting_complaint_is_not_a_home_inventory(self):
        self.v["rooms"].extend([dict(id="lr",name="客厅"),dict(id="study",name="书房")])
        def light(name,room,on,brightness):
            return dict(id=name,name=name,room=room,kind="lamp",level=2,issue="",last=None,
                        values=dict(power=on,brightness=brightness),keys=["power","brightness"])
        floor=light("落地灯","lr",True,65)
        self.v["devices"] += [light("客厅主灯","lr",False,40),floor,light("阅读灯","study",False,70),
            dict(id="lux",name="窗边光照",room="lr",kind="lux",level=1,issue="",last=None,
                 keys=["lux"],values=dict(lux=355))]
        for query in ("你有没有觉得很黑啊","好黑啊","是不是觉得有点暗？","黑漆漆的","光线太暗了"):
            reply=self.ask(query,"方案/调亮")
            self.assertEqual(reply["choices"],["落地灯","阅读灯"])
            self.assertEqual(reply["choiceLabels"]["落地灯"],"调亮落地灯至 75%")
            self.assertNotIn("ticket",reply)
            self.assertNotIn("排风扇",str(reply))
        for intent in ("状态/家庭设备","方案/客厅灯调亮","澄清/"):
            reply=self.ask("你有没有觉得很黑啊",intent,"落地灯")
            self.assertIn("ticket",reply)
            self.assertIn("355 lux",reply["answer"])
            self.assertEqual(reply["rows"][0]["status"],"电源 开、亮度 75%")
            self.assertEqual(floor["values"]["brightness"],65)
        with patch.dict("os.environ",QI_LOCAL_AI="0"):
            self.assertIn("choiceLabels",self.ask("好黑啊",""))
            self.assertIn("墙壁开关",self.ask("厨房好黑啊","")["answer"])
            self.assertIn("355 lux",self.ask("客厅现在的照度是多少？","")["answer"])
        for q in ("好黑啊，先别开灯","好暗，十分钟后再开灯","客厅有没有灯开着？"):
            self.assertNotIn("ticket",self.ask(q,"方案/调亮"))
        for patch_values in (dict(level=1),dict(issue="设备离线"),dict(values=dict(power=True,brightness=100))):
            with patch.dict(floor,patch_values):
                self.assertNotIn("ticket",self.ask("客厅好暗啊","方案/调亮","落地灯"))

    def test_room_inspection_prioritizes_actionable_findings(self):
        cooker=dict(id="rice",name="电饭煲",room="k",kind="riceCooker",level=2,
                    keys=["stage"],values={"stage":"工作"},issue="",last=None)
        self.v["devices"].append(cooker)
        reply=self.ask("帮我检查一下厨房","状态/厨房电器")
        self.assertIn("正在烹饪",reply["answer"])
        self.assertNotIn("排风扇",str(reply))
        self.assertNotIn("ticket",reply)
        cooker["issue"]="离线"
        reply=self.ask("帮我检查一下厨房","状态/厨房电器")
        self.assertIn("离线",reply["answer"])
        self.assertNotIn("正在烹饪",reply["answer"])

    def test_fan_offers_without_an_imperative(self):
        d=self.v["devices"][0]
        for q in ("卫生间怎么臭臭的","为什么厕所这么臭？","卫生间好闷","浴室有股怪味"):
            with self.subTest(q=q):
                reply=self.ask(q,"通风/建议手动开窗散味")
                self.assertIn("要不要我帮你打开排风扇",reply["answer"])
                self.assertEqual(reply["confirmLabel"],"打开排风扇")
                self.assertEqual(reply["rows"][0]["device"],d["id"])
                self.assertFalse(d["values"]["power"])
        with patch.dict("os.environ",QI_LOCAL_AI="0"):
            self.assertIn("ticket",self.ask("卫生间怎么臭臭的？",""))
        for change in [dict(level=1),dict(issue="离线"),dict(values={}),dict(values={"power":True}),
                       dict(last={"result":"处理中"})]:
            with patch.dict(d,change):
                self.assertNotIn("ticket",self.ask("卫生间有点臭","通风/卫生间"))
        for q in ("卫生间不臭了","卫生间有股燃气味","卫生间闷，先别开","昨天卫生间有异味",
                  "卫生间怎么通风？","卫生间排风扇开没开？","厨房和卫生间好闷"):
            self.assertNotIn("ticket",self.ask(q,"通风/卫生间"),q)

    def test_model_combinations_are_bounded(self):
        self.v["devices"] += [dict(id="ac",name="空调",room="k",kind="airConditioner",level=2,
            values=dict(power=False,acMode="制冷",target=23,fan=2),issue="",last=None),
            dict(id="shade",name="窗帘",room="k",kind="curtain",level=2,values=dict(curtain=50),issue="",last=None)]
        self.v["keeper"]["presets"]={"ac":dict(target=25,fan=1)}
        reply=self.ask("厨房像个烤箱","方案/降温+遮阳")
        self.assertEqual(set(reply["selected"]),{"ac","shade"})
        self.assertIn("25℃",reply["rows"][0]["status"])
        self.assertIn("1档",reply["rows"][0]["status"])
        for q,output in [("厨房像个烤箱","方案/降温+开锁"),("厨房温度是多少","方案/降温"),
                         ("厨房太热，明天再调","方案/降温"),("厨房像个烤箱","方案/睡眠")]:
            self.assertNotIn("ticket",self.ask(q,output))
        self.assertNotIn("ticket",self.ask("卫生间太热","方案/降温"))


class LivePlanning(unittest.TestCase):
    service=test_phase4.NewHome.service
    setUp=test_phase4.NewHome.setUp
    wait=test_phase4.NewHome.wait
    device=test_phase4.NewHome.device

    def ask(self,q,choice="",status=200):
        return self.a.call(self.path+"housekeeper/ask",dict(question=q,sleepChoice=choice),status)

    def submit(self,draft,selected=None,status=200):
        return self.a.call(self.path+"housekeeper/decision",
                           dict(ticket=draft["ticket"],confirm=True,selected=selected),status)

    def test_subset_replay_memory_and_effects(self):
        v=self.a.state()
        ac=self.device(v,"airConditioner")["id"]
        fan=self.device(v,"exhaustFan")["id"]
        cleaner=self.device(v,"purifier")["id"]
        q="客厅又热又闷"
        for bad in ([],[fan],[ac,ac]):
            self.submit(self.ask(q),bad,422)
        self.assertFalse(self.device(self.a.state(),"exhaustFan")["power"])
        draft=self.ask(q)
        self.assertEqual(set(draft["selected"]),{ac,cleaner})
        result=self.submit(draft,[ac])
        self.assertEqual(len(result["events"]),1)
        self.assertEqual(result["observations"][0]["metric"],"air")
        self.assertEqual(result["observations"][0]["before"],26)
        self.submit(draft,[ac],409)
        v=self.wait(lambda v:self.device(v,"airConditioner")["power"])
        self.assertFalse(self.device(v,"purifier")["power"])
        self.submit(self.ask("关闭客厅空调"))
        self.wait(lambda v:not self.device(v,"airConditioner")["power"])
        self.assertEqual(self.ask(q)["selected"],[ac])
        for action,size in [("暂停",2),("开启",1),("清除记录",2)]:
            self.a.call(self.path+"housekeeper/memory",dict(action=action))
            self.assertEqual(len(self.ask(q)["selected"]),size)
        stale=self.ask(q)
        self.submit(self.ask("打开客厅净化器"))
        self.wait(lambda v:self.device(v,"purifier")["power"])
        self.submit(stale,[ac],409)

    def test_sleep_choices_scene_and_individual(self):
        q="我有点想睡觉了"
        before=self.a.state()
        scene=next(r for r in before["rules"] if r["name"]=="晚安")
        movie=next(r for r in before["rules"] if r["name"]=="观影")
        key="scene:"+scene["id"]
        for text in (q,"我有点困了","我准备休息了","晚安"):
            menu=self.ask(text)
            self.assertNotIn("ticket",menu)
            self.assertEqual([x["key"] for x in menu["sleepOptions"]],[key,"devices"])
        for text in ("我不想睡觉了","我还不想睡","我昨天想睡觉了","我有点困了，先别调"):
            self.assertNotIn("sleepOptions",self.ask(text))
        self.ask("客厅有点热","devices",409)
        self.ask(q,"scene:"+movie["id"],409)
        self.ask("我在主卧想睡觉了",key,409)
        plan=self.ask(q,key)
        self.assertIn("晚安",plan["answer"])
        self.assertEqual(plan["rows"][-1]["status"],"夜晚")
        self.assertNotIn("selected",plan)
        self.assertEqual(before["home"]["mode"],self.a.state()["home"]["mode"])
        self.a.call(self.path+"rules/"+scene["id"]+"/toggle",{})
        self.submit(plan,status=409)
        self.ask(q,key,409)
        self.assertEqual([x["key"] for x in self.ask(q)["sleepOptions"]],["devices"])
        draft=self.ask(q,"devices")
        curtain=self.device(before,"curtain")["id"]
        self.assertIn(curtain,draft["selected"])
        self.assertTrue(all(row["device"] for row in draft["rows"]))
        result=self.submit(draft,[curtain])
        self.assertEqual(len(result["events"]),1)
        # Curtain motors move with the simulated household clock.
        self.sim.call(self.world,dict(speed=10))
        v=self.wait(lambda v:self.device(v,"curtain")["values"]["curtain"]==0)
        self.assertEqual(v["home"]["mode"],before["home"]["mode"])
        self.assertEqual(self.device(v,"night")["power"],self.device(before,"night")["power"])
        self.a.call(self.path+"rules/"+scene["id"]+"/toggle",{})
        result=self.submit(self.ask(q,key))
        self.assertTrue(result["run"])
        self.assertEqual(self.a.state()["home"]["mode"],"夜晚")

    def test_sleep_reminder_and_pause(self):
        self.sim.call(self.world,dict(people=1,local="2026-12-20T22:10",speed=0))
        tip=lambda v:next((a for a in v["keeper"]["advice"] if a.get("question")),None)
        v=self.wait(tip)
        menu=self.ask(tip(v)["question"])
        self.assertNotIn("ticket",menu)
        self.assertIn("devices",[o["key"] for o in menu["sleepOptions"]])
        preview=self.ask(tip(v)["question"],"devices")
        self.assertIn("准备睡眠环境",preview["answer"])
        self.assertTrue(preview["rows"])
        self.assertFalse(any("门" in r["title"] for r in preview["rows"]))
        self.a.call(self.path+"housekeeper/choices",dict(key=tip(v)["key"],action="明天再看"))
        self.assertIsNone(tip(self.a.state()))
        self.sim.call(self.world,dict(people=0,local="2026-12-21T22:10",speed=0))
        self.wait(lambda v:self.device(v,"people")["values"].get("people")==0)
        self.assertIsNone(tip(self.a.state()))

    def test_verified_empty_interval(self):
        v=self.a.state()
        d=self.device(v,"people")
        now=v["clock"]["stamp"]
        with closing(sqlite3.connect(":memory:",factory=Store)) as db:
            db.row_factory=sqlite3.Row
            db.execute("CREATE TABLE samples(id INTEGER PRIMARY KEY,device TEXT,stamp REAL,readings TEXT)")
            for i in range(11):
                db.execute("INSERT INTO samples VALUES(NULL,?,?,?)",(d["id"],now-600+i*60,json.dumps({"people":0})))
            self.assertTrue(keeper_state.empty_long(db,v,[]))
            self.assertFalse(keeper_state.empty_long(db,v,[{"state":"在家"}]))
            db.execute("DELETE FROM samples WHERE id=6")
            self.assertFalse(keeper_state.empty_long(db,v,[]))
