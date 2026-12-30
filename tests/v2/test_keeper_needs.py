"""Scope, shared planning, passive recommendations and revalidation in isolated homes."""
import unittest
from unittest.mock import patch

import test_phase4
import test_keeper_intent
import test_keeper_planner
import keeper_needs


class NeedResolution(unittest.TestCase):
    ask=test_keeper_intent.IntentTests.ask

    def setUp(self):
        test_keeper_intent.IntentTests.setUp(self)
        self.v["rooms"].append(dict(id="s",name="书房"))
        self.v["environment"]={}
        for room in ("k","s"):
            self.v["devices"].extend([
                dict(id=room+"ac",name="空调",kind="airConditioner",level=2,room=room,
                     values=dict(power=False,acMode="制冷",target=26,fan=2),issue="",last=None),
                dict(id=room+"lamp",name="阅读灯",kind="readingLamp",level=2,room=room,keys=["power","brightness"],
                     values=dict(power=False,brightness=35),issue="",last=None)])
        self.v["keeper"]["presets"]={"slamp":{"brightness":68},"kac":{"target":25}}

    def test_location_is_supplied_by_user_not_model(self):
        self.assertEqual(set(self.ask("太热了","方案/降温")["roomOptions"]),{"s","k"})
        self.assertEqual(self.ask("厨房太热","控制/开启书房空调")["rows"][0]["device"],"kac")
        self.assertEqual(self.ask("厨房太热","方案/降温")["rows"][0]["status"],"电源 开、模式 制冷、目标温度 25℃")
        for q in ("全屋都太热了","厨房和书房都热"):
            plan=self.ask(q,"方案/降温")
            self.assertEqual(set(plan["selected"]),{"kac","sac"})
            self.assertNotIn("排风扇",str(plan))
        for q in ("厨房太热，书房太暗","厨房很热，书房好黑"):
            plan=self.ask(q,"方案/降温+调亮")
            self.assertEqual(set(plan["selected"]),{"kac","slamp"})
        for q in ("不要给全屋降温","明天全屋降温","除了厨房全屋降温","厨房太热又太冷","厨房太热书房太暗"):
            self.assertNotIn("ticket",self.ask(q,"方案/降温"),q)

    def test_capability_grounding_and_fallback(self):
        self.assertIn("办公",keeper_needs.model_context(self.v)["书房"])
        plan=self.ask("我要在书房赶一份材料","方案/办公")
        self.assertEqual(plan["rows"][0]["device"],"slamp")
        self.assertIn("68%",plan["rows"][0]["status"])
        self.assertIn("个人偏好",plan["answer"])
        with patch.dict(self.v["devices"][-1],level=1):
            self.assertNotIn("办公",keeper_needs.model_context(self.v)["书房"])
            self.assertNotIn("ticket",self.ask("书房看书","方案/阅读"))
        with patch.dict(self.v["devices"][-2],issue="离线"):
            plan=self.ask("全屋降温","方案/降温")
            self.assertEqual(plan["selected"],["kac"])
            self.assertIn("书房",plan["answer"])

    def test_running_automation_has_priority(self):
        self.v["rules"]=[dict(id="temp",name="温控",enabled=True,status="调节中",
                              rule=dict(kind="comfort",ac="kac",sensor="k",low=22,high=28))]
        reply=self.ask("厨房太热了","方案/降温")
        self.assertEqual(reply["relatedRules"],["temp"])
        self.assertIn("不重复",reply["answer"])
        self.assertNotIn("ticket",reply)
        self.v["rules"][0]["status"]=""
        self.v["keeper"]["presets"]={}
        self.assertIn("25℃",self.ask("厨房太热","方案/降温")["rows"][0]["status"])

    def test_bathroom_reports_each_goal_then_combines_local_devices(self):
        q="卫生间很闷热啊 还很黑"
        reply=self.ask(q,"方案/换气")
        self.assertEqual([r["device"] for r in reply["rows"]],["排风扇"])
        self.assertEqual(reply["addLampRoom"],"wc")
        for phrase in ("没有可见的灯","墙壁开关","没有可用的空调","不能直接制冷"):
            self.assertIn(phrase,reply["answer"])
        with patch.dict(self.v,role="member"):
            self.assertNotIn("addLampRoom",self.ask("卫生间又闷又暗","通风/换气"))
        lamp=dict(id="bath",name="卫生间灯",room="wc",kind="lamp",level=2,issue="",last=None,
                  keys=["power","brightness"],values=dict(power=False,brightness=40))
        self.v["devices"].append(lamp)
        self.v["keeper"]["presets"]["bath"]={"brightness":82}
        for text in (q,"卫生间又闷又暗","厕所又黑又闷","卫生间太暗了还很闷","卫生间开灯换气"):
            reply=self.ask(text,"通风/换气")
            self.assertEqual(set(reply["selected"]),{"排风扇","bath"},text)
            self.assertIn("82%",next(r["status"] for r in reply["rows"] if r["device"]=="bath"))
            self.assertFalse(reply.get("addLampRoom"))
        for change,note in ((dict(level=1),"只能查看"),(dict(issue="设备离线"),"离线"),
                            (dict(values=dict(power=True,brightness=100)),"最大亮度")):
            with patch.dict(lamp,change):
                reply=self.ask(q,"方案/调亮")
                self.assertIn(note,reply["answer"])
                self.assertFalse(reply.get("addLampRoom"))
                self.assertEqual([r["device"] for r in reply["rows"]],["排风扇"])
        self.assertNotIn("ticket",self.ask("卫生间又闷又暗，先别开灯","方案/换气+调亮"))

    def test_compound_command_keeps_the_named_room(self):
        self.assertNotIn("ticket",self.ask("打开卫生间的排风扇和灯","控制/打开灯"))
        self.v["devices"].append(dict(id="bath",name="卫生间灯",room="wc",kind="lamp",level=2,issue="",last=None,
                                      keys=["power","brightness"],values=dict(power=False,brightness=60)))
        for q in ("打开卫生间的排风扇和灯","把卫生间的灯和排风扇打开","卫生间开灯和排风扇"):
            self.assertEqual({r["device"] for r in self.ask(q,"通风/换气")["rows"]},{"排风扇","bath"},q)
        reply=self.ask("打开卫生间排风扇和厨房的灯","控制/打开排风扇")
        self.assertEqual({r["device"] for r in reply["rows"]},{"排风扇","klamp"})

    def test_ambiguous_room_type_requires_a_choice(self):
        self.v["rooms"]=[dict(id="k",name="主卧",kind="卧室"),dict(id="s",name="次卧",kind="卧室")]
        reply=self.ask("卧室太热了","方案/降温")
        self.assertNotIn("ticket",reply)
        self.assertEqual(reply["roomOptions"],["k","s"])
        self.assertEqual(reply["roomWord"],"卧室")
        self.assertEqual(set(self.ask("所有卧室都太热","方案/降温")["selected"]),{"sac","kac"})
        self.assertEqual(self.ask("次卧太热","方案/降温")["rows"][0]["device"],"sac")

    def test_combined_advice_uses_only_current_card_actions(self):
        self.v["keeper"]["advice"]=[dict(key="one",device="slamp",goal="调亮",values=dict(brightness=80)),
                                   dict(key="two",device="kac",goal="降温",values=dict(power=True,target=23))]
        plan=self.ask("帮我综合改善全屋环境","方案/升温")
        self.assertEqual(set(plan["selected"]),{"slamp","kac"})
        self.assertIn("23℃",plan["rows"][1]["status"])
        self.assertEqual(len(self.ask("书房舒服一点","方案/降温")["rows"]),1)
        self.assertNotIn("ticket",self.ask("全屋明天舒服一点","方案/降温"))


class LiveNeeds(unittest.TestCase):
    service=test_phase4.NewHome.service
    setUp=test_phase4.NewHome.setUp
    wait=test_phase4.NewHome.wait
    device=test_phase4.NewHome.device
    ask=test_keeper_planner.LivePlanning.ask
    submit=test_keeper_planner.LivePlanning.submit

    def test_only_selected_room_executes(self):
        before=self.a.state()
        plan=self.ask("客厅太热，主卧太暗")
        night=self.device(before,"night")["id"]
        self.assertEqual(set(plan["selected"]),{night,self.device(before,"readingLamp")["id"],
                                               self.device(before,"airConditioner")["id"]})
        self.assertEqual(len(self.submit(plan,[night])["events"]),1)
        after=self.wait(lambda v:self.device(v,"night")["power"])
        self.assertFalse(self.device(after,"airConditioner")["power"])
        self.assertFalse(self.device(after,"readingLamp")["power"])

    def test_humidity_triggers_existing_scene_and_expires(self):
        before=self.a.state()
        ac=self.device(before,"airConditioner")["id"]
        self.sim.call(self.world,{"people":1})
        self.sim.call("/climate/"+self.room,dict(air=25,humidity=78))
        def humid(v):
            return next((t for t in v["keeper"]["advice"] if t.get("goal")=="除湿"),None)
        self.wait(humid)
        combined=self.ask("帮我综合改善全屋环境")
        self.assertIn("ticket",combined)
        self.a.call(self.path+"rules",dict(rule=dict(name="干爽时光",kind="manual",usage="除湿",
            actions=[dict(device=ac,values=dict(power=True,acMode="除湿"))])))
        tip=humid(self.a.state())
        self.assertTrue(tip["hasScene"])
        menu=self.a.call(self.path+"housekeeper/advice",dict(key=tip["key"]))
        self.assertEqual(menu["sceneOptions"][0]["name"],"干爽时光")
        draft=self.a.call(self.path+"housekeeper/scene-choice",dict(menu=menu["sceneMenu"],key="devices"))
        self.sim.call("/climate/"+self.room,dict(humidity=55))
        self.wait(lambda v:not humid(v))
        self.submit(draft,[ac],409)
        self.submit(combined,status=409)
        self.assertFalse(self.device(self.a.state(),"airConditioner")["power"])
