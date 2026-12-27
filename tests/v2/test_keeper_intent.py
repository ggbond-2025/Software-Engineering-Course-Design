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
            self.assertIn("ticket",reply)
            self.assertIn("当前电源 开",reply["rows"][0]["detail"])
        self.model.open.side_effect=None
        self.assertNotIn("ticket",self.ask(q,"控制/打开所有排风扇"))
        self.assertNotIn("ticket",self.ask("厨房好闷，通通风","控制/打开卫生间排风扇"))
        self.assertNotIn("ticket",self.ask("想让电视响起来","控制/打开排风扇"))
        self.assertNotIn("ticket",self.ask("十分钟后帮我换气","控制/打开卫生间排风扇"))
        self.assertNotIn("ticket",self.ask("不要开排风扇","控制/打开卫生间排风扇"))
        self.assertIn("ticket",self.ask("那帮我把它关掉","控制/关闭它","排风扇"))
        self.assertEqual(self.ask("关闭卫生间的排风扇","控制/打开排风扇")["rows"][0]["status"],"电源 关")
        self.assertEqual(self.ask("哪些设备还开着","查开启/灯")["rows"][0]["title"],"排风扇")
        self.current.side_effect=[self.v,dict(self.v,devices=[])]
        with self.assertRaises(HTTPException) as exc:
            self.ask(q,"控制/打开卫生间排风扇")
        self.assertEqual(exc.exception.status_code,409)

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
