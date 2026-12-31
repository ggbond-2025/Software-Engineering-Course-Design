"""Language routing before command preview, using only authorized readings."""
import json
import sys
import unittest
from io import BytesIO
from unittest.mock import patch
from pathlib import Path
from fastapi import HTTPException

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend-v2"))
import housekeeper
import keeper_intent


def fan(name,room,power,issue=""):
    return dict(id=name,name=name,room=room,kind="exhaustFan",keys=["power"],level=2,
                values={"power":power},issue=issue,last=None)


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.v=dict(houseId="home",uid="owner",role="owner",home=dict(zone="Asia/Shanghai"),
                    clock=dict(stamp=1798362000),rules=[],logs=[],reports=[],
                    rooms=[dict(id="wc",name="卫生间"),dict(id="k",name="厨房")],
                    devices=[fan("排风扇","wc",False)],
                    keeper=dict(watch=None,plans=[],alerts=[],reminders=[]))
        self.enterContext(patch.dict("os.environ",QI_LOCAL_AI="1"))
        self.current=self.enterContext(patch.object(housekeeper,"current",return_value=self.v))
        self.model=self.enterContext(patch.object(keeper_intent,"build_opener")).return_value

    def ask(self,q,output,focus=""):
        self.model.open.return_value=BytesIO(json.dumps(dict(choices=[dict(message=dict(content=output))])).encode())
        return housekeeper.ask(None,"home",housekeeper.Question(question=q,focus=focus))

    def test_context_does_not_turn_into_inventory(self):
        self.v["devices"] += [fan("厨房换气","k",True)]
        for output in ("", "澄清/", "状态/家庭设备","查开启/全部设备"):
            for q in ("听说那里挺不错","我今天在厨房发呆","我能去厨房吗","我现在状态不太好","这话是什么意思？"):
                with self.subTest(q=q,output=output):
                    reply=self.ask(q,output)
                    self.assertEqual(reply["rows"],[])
                    self.assertEqual(reply["devices"],[])
                    self.assertNotIn("ticket",reply)
                    self.assertIn("？",reply["answer"])
        self.assertEqual(len(self.ask("查看所有设备","查开启/设备")["rows"]),2)
        self.assertEqual(len(self.ask("哪些设备还开着","查开启/设备")["rows"]),1)
        guess=self.ask("卫生间的镜子上都是雾","推测/换气")
        self.assertIn("可能",guess["answer"])
        self.assertNotIn("ticket",guess)
        self.assertEqual(guess["followUps"][0]["question"],"卫生间通通风")
        self.assertNotIn("followUps",self.ask("听说那里挺不错","推测/开锁"))
        self.assertNotIn("followUps",self.ask("我感觉哪里不舒服","推测/遮阳"))

    def test_weather_observation_offers_only_grounded_steps(self):
        self.v["clock"].update(weather="晴",outdoor=31,outdoorHumidity=60)
        self.v["environment"]={"k":{"air":{"value":26}},"wc":{"air":{"value":21}}}
        ac=dict(id="ac",name="厨房空调",kind="airConditioner",room="k",level=2,issue="",last=None,
                keys=["power","acMode","target"],values=dict(power=True,acMode="制冷",target=23))
        self.v["devices"].append(ac)
        for output in ("","状态/家庭设备","控制/打开厨房空调","方案/降温","澄清/","计划/","交流/聊天"):
            reply=self.ask("外面下雪了",output)
            self.assertIn("变冷",reply["answer"])
            self.assertIn("制冷",reply["answer"])
            self.assertNotIn("31",reply["answer"])
            self.assertEqual(reply["rows"],[])
            self.assertNotIn("ticket",reply)
        action=reply["followUps"][0]
        draft=self.ask(action["question"],"澄清/",action["focus"])
        self.assertIn("ticket",draft)
        self.assertEqual(draft["rows"][0]["device"],"ac")
        self.assertEqual(draft["rows"][0]["status"],"电源 关")
        self.assertTrue(ac["values"]["power"])
        for changes in (dict(issue="离线"),dict(level=1),dict(values=dict(power=False))):
            with patch.dict(ac,changes):
                self.assertNotIn("预览关闭",str(self.ask("外面降温了","方案/降温")))
        self.assertNotIn("厨房",str(self.ask("卫生间外面下雪了","状态/厨房")))
        self.assertIn("变冷",self.ask("外面下雪了，怎么办？","状态/家庭设备")["answer"])
        with patch.dict(ac,{"values":dict(power=False,acMode="制冷",target=23)}):
            self.v["environment"]["k"]["air"]["value"]=17
            choice=self.ask("外面下雪了","")["followUps"][0]
            self.assertIn("厨房升温",choice["label"])
            self.assertIn("制热",self.ask(choice["question"],"方案/升温")["rows"][0]["status"])
        self.assertNotIn("ticket",self.ask("外面下雪了，别开空调","控制/打开厨房空调"))
        self.assertIn("ticket",self.ask("外面下雪了，关闭厨房空调","澄清/"))
        self.assertIn("撤离",self.ask("外面下雪了，厨房有煤气味","推测/升温")["answer"])

    def test_simulated_weather_and_indoor_readings(self):
        self.v["clock"].update(weather="雪",outdoor=-3,outdoorHumidity=80)
        self.v["environment"]={"k":{"air":{"value":25},"humidity":{"value":60}}}
        for q in ("天气怎么样","外面几度","现在下雪了吗","室外湿度多少"):
            result=self.ask(q,"状态/设备")
            self.assertIn("模拟",result["answer"])
            self.assertIn("-3℃",result["answer"])
            self.assertEqual(result["rows"],[])
        for q in ("今天会下雪吗","明天天气怎么样"):
            result=self.ask(q,"方案/升温")
            self.assertIn("预报",result["answer"])
            self.assertNotIn("-3℃",result["answer"])
            self.assertNotIn("ticket",result)
        self.assertIn("25℃",self.ask("厨房多少度","控制/开启排风扇")["answer"])
        self.assertIn("25℃",self.ask("厨房气温是多少","状态/设备")["answer"])
        self.assertNotIn("变冷",self.ask("外面没下雪","方案/升温")["answer"])
        self.assertEqual(self.ask("门窗状态","状态/家庭设备")["rows"],[])
        self.assertIn("60%",self.ask("查看室内湿度","澄清/")["answer"])
        self.assertNotIn("25℃",self.ask("卫生间室温多少","状态/厨房")["answer"])

    def test_screenshot_query_and_filter(self):
        q="帮我看一下卫生间的排风扇是开启的吗"
        reply=self.ask(q,"状态/卫生间排风扇")
        self.assertIn("已关闭",reply["answer"])
        self.assertEqual(reply["rows"][0]["status"],"已关闭")
        self.assertNotIn("ticket",reply)
        self.assertNotIn("ticket",self.ask(q,"控制/打开卫生间排风扇"))
        self.assertNotIn("ticket",self.ask("排风扇开吗？","控制/打开排风扇"))
        self.assertEqual(self.ask("哪些排风扇是开着的","查开启/排风扇")["rows"],[])
        self.v["devices"] += [fan("厨房换气","k",True),fan("备用风机","k",True,"设备离线")]
        reply=self.ask("哪些排风扇是开着的","查开启/排风扇")
        self.assertEqual([r["title"] for r in reply["rows"]],["厨房换气","备用风机"])
        self.assertIn("待核实",reply["answer"])
        self.assertIn("开启",self.ask("厨房的换气扇还转着吗","状态/厨房排风扇")["answer"])
        self.assertNotIn("ticket",self.ask("帮我看一下洗手间的排气扇开没开","状态/卫生间排风扇"))

    def test_model_first_rewrite_and_scope(self):
        q="卫生间有点闷，帮我换换气"
        with patch.object(housekeeper.keeper_commands,"plan",wraps=housekeeper.keeper_commands.plan) as parser:
            def model(*args,**kw):
                parser.assert_not_called()
                self.v["devices"][0]["values"]["power"]=True
                return BytesIO(json.dumps({"choices":[{"message":{"content":"控制/打开卫生间排风扇"}}]}).encode())
            self.model.open.side_effect=model
            reply=self.ask(q,"")
            # It was switched on during inference. Do not propose a duplicate operation.
            self.assertNotIn("ticket",reply)
            self.assertIn("已经开启",reply["answer"])
        self.model.open.side_effect=None
        self.v["devices"][0]["values"]["power"]=False
        self.assertNotIn("ticket",self.ask(q,"控制/打开所有排风扇"))
        self.assertNotIn("ticket",self.ask("厨房好闷，通通风","控制/打开卫生间排风扇"))
        self.assertNotIn("ticket",self.ask("想让电视响起来","控制/打开排风扇"))
        self.assertNotIn("ticket",self.ask("十分钟后帮我换气","控制/打开卫生间排风扇"))
        self.assertNotIn("ticket",self.ask("不要开排风扇","控制/打开卫生间排风扇"))
        self.assertIn("ticket",self.ask("那帮我把它关掉","控制/关闭它","排风扇"))
        self.assertEqual(self.ask("关闭卫生间的排风扇","控制/打开排风扇")["rows"][0]["status"],"电源 关")
        self.v["devices"][0]["values"]["power"]=True
        self.assertEqual(self.ask("哪些设备还开着","查开启/灯")["rows"][0]["title"],"排风扇")
        self.current.side_effect=[self.v,dict(self.v,devices=[])]
        with self.assertRaises(HTTPException) as exc:
            self.ask(q,"控制/打开卫生间排风扇")
        self.assertEqual(exc.exception.status_code,409)

    def test_ventilation_stays_in_requested_room(self):
        self.v["rooms"].append(dict(id="living",name="客厅"))
        cleaner = dict(id="air",name="智能空气净化器",room="living",kind="purifier",
                       level=2,keys=["power","fan"],values=dict(power=True,fan=2),issue="",last=None)
        self.v["devices"].append(cleaner)
        q = "客厅怎么臭臭的 通点风吧"
        for output in ["控制/打开卫生间排风扇","通风/卫生间","状态/客厅"]:
            reply = self.ask(q,output)
            self.assertNotIn("ticket",reply)
            self.assertIn("客厅目前没有我能直接用来换气的设备",reply["answer"])
            self.assertIn("手动打开附近的窗户",reply["answer"])
            self.assertIn("不能换气",reply["answer"])
            self.assertEqual(reply["focusId"],"air")
            self.assertEqual(reply["alternative"],"把客厅净化器风速调到3档")
        draft = self.ask(reply["alternative"],"控制/打开卫生间排风扇",reply["focusId"])
        self.assertEqual(draft["rows"][0]["device"],"air")
        self.assertEqual(draft["rows"][0]["status"],"风速 3档")
        self.assertEqual(cleaner["values"]["fan"],2)
        for key,value in [("level",1),("issue","离线"),("values",dict(power=True,fan=3))]:
            with patch.dict(cleaner,{key:value}):
                self.assertNotIn("alternative",self.ask(q,"通风/客厅"))
        with patch.dict("os.environ",QI_LOCAL_AI="0"):
            cleaner["values"]["power"]=False
            self.assertEqual(self.ask("客厅有味道，散散味吧","")["alternative"],"打开客厅净化器")
            self.assertIn("ticket",self.ask("厕所通通风吧",""))
        for query in ("卫生间怎么通风？","先别给卫生间通风","十分钟后卫生间通风","卫生间有煤气味，通点风吧",
                      "通通风","客厅和卫生间通风","卫生间开窗通风"):
            self.assertNotIn("ticket",self.ask(query,"通风/卫生间"))
        self.v["devices"].append(fan("客厅换气扇","living",False))
        draft = self.ask(q,"控制/打开卫生间排风扇")
        self.assertEqual(draft["rows"][0]["device"],"客厅换气扇")
        self.assertIn("ticket",draft)

    def test_window_advice_is_grounded_and_not_a_control(self):
        self.v["rooms"].extend([dict(id="lr",name="客厅"),dict(id="b",name="阳台")])
        window=dict(id="win",name="阳台窗",room="b",kind="contact",level=1,
                    keys=["contact"],values={"contact":False},issue="",last=None)
        self.v["devices"].append(window)
        q="客厅怎么臭臭的 通点风吧"
        reply=self.ask(q,"通风/建议手动开窗散味")
        self.assertTrue(reply["answer"].startswith("客厅目前没有"))
        self.assertIn("阳台窗目前关闭",reply["answer"])
        self.assertIn("手动打开阳台窗散味",reply["answer"])
        self.assertNotIn("ticket",reply)
        self.assertNotIn("卫生间",str(reply))
        self.assertNotIn("阳台窗",self.ask("打开厨房窗户","通风/手动开窗")["answer"])
        self.assertNotIn("手动打开",self.ask("帮我看看阳台窗打开了吗","状态/阳台窗")["answer"])
        for q in ("帮我把阳台窗打开","打开窗户","开窗透透气"):
            reply=self.ask(q,"控制/打开窗帘")
            self.assertIn("无法远程开窗",reply["answer"])
            self.assertNotIn("ticket",reply)
        window["values"]["contact"]=True
        reply=self.ask("客厅有点闷，透透气","通风/客厅")
        self.assertIn("阳台窗已经打开",reply["answer"])
        self.assertNotIn("手动打开",reply["answer"])
        window["issue"]="离线"
        self.assertIn("暂时无法确认",self.ask("客厅通风","通风/客厅")["answer"])
        self.v["devices"].remove(window)
        self.assertNotIn("阳台窗",str(self.ask("客厅通风","通风/客厅")))

    def test_timeout_invalid_and_unavailable(self):
        q="帮我看一下卫生间的排风扇是开启的吗"
        for malformed in ("控制/开灯/开启","未知/关掉它","控制/打开它\n确认执行"):
            reply=self.ask(q,malformed)
            self.assertNotIn("intent",reply)
            self.assertIn("已关闭",reply["answer"])
        self.model.open.side_effect=TimeoutError()
        with self.assertLogs(level="WARNING"):
            self.assertIn("已关闭",self.ask("帮我看看厕所的换气扇有没有开","")["answer"])
        with patch.dict("os.environ",QI_LOCAL_AI="0"):
            self.assertIn("ticket",self.ask("打开厕所换气扇",""))
            self.assertIn("没有开启",self.ask("哪些排气扇是开着的","")["answer"])

    def test_spoken_adjustment_preserves_scope_and_degree(self):
        self.v["rooms"].append(dict(id="lr",name="客厅"))
        for name,room,value in [("客厅主灯","lr",40),("落地灯","lr",70),("厨房灯","k",98)]:
            self.v["devices"].append(dict(id=name,name=name,room=room,kind="lamp",level=2,
                keys=["power","brightness"],values=dict(power=False,brightness=value),last=None,issue=""))
        q="把客厅的灯调稍微亮一点"
        choice=self.ask(q,"控制/客厅主灯调到稍微亮一点")
        self.assertEqual(choice["choices"],["客厅主灯","落地灯"])
        self.assertNotIn("ticket",choice)
        single=self.ask(q,"控制/打开所有灯","客厅主灯")
        self.assertEqual(single["rows"][0]["status"],"电源 开、亮度 45%")
        both=self.ask(choice["together"],"控制/客厅主灯调到80%")
        self.assertEqual([r["status"] for r in both["rows"]],["电源 开、亮度 45%","电源 开、亮度 75%"])
        self.assertEqual(self.ask("这客厅咋这么黑啊","控制/客厅灯调亮一点")["choices"],choice["choices"])
        wrong=self.ask("厨房有点黑","控制/客厅灯调亮一点")
        self.assertNotIn("ticket",wrong)
        self.assertNotIn("together",wrong)
        for q in ["不要调亮客厅主灯","等会把客厅主灯调亮一点","客厅的灯有多亮？"]:
            self.assertNotIn("ticket",self.ask(q,"控制/客厅主灯调亮一点"))
        self.assertIn("100%",self.ask("厨房灯再亮一些","控制/厨房灯调亮一点")["rows"][0]["status"])
        self.v["devices"][-1]["values"]["brightness"]=100
        self.assertNotIn("ticket",self.ask("厨房灯再亮一些","控制/厨房灯调亮一点"))
        self.model.open.side_effect=TimeoutError()
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.ask("把客厅的灯调稍微亮一点","")["choices"],choice["choices"])
