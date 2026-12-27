"""Recovery must not replay an away action, even after a restart or clock jump."""
import json
import sys
import time
import unittest
from unittest.mock import patch

import test_phase4
from test_live import ROOT
sys.path.insert(0,str(ROOT/"backend-v2"))
import guard_state
import housekeeper


class Lifecycle(unittest.TestCase):
    def test_threshold_and_persistence(self):
        state = {"guard": [], "startedAt": 100}
        self.assertIsNone(guard_state.transition(state,None,False,105,5))
        self.assertIsNone(guard_state.transition(state,None,False,99999,34.9))
        self.assertEqual(guard_state.phase(state),"等待恢复")
        state = json.loads(json.dumps(state))
        self.assertIn("守护异常",guard_state.transition(state,None,False,99999,35))
        self.assertIsNone(guard_state.transition(state,None,False,99999,65))
        self.assertEqual(guard_state.phase(state),"守护异常")
        self.assertIn("继续本次守护",guard_state.transition(state,True,False,99999,66))
        self.assertEqual(guard_state.status(state)["interruptedAt"],105)
        self.assertIsNone(guard_state.transition(state,True,False,99999,67))
        self.assertEqual(state["guard"],[])
        self.assertIn("守护结束",guard_state.transition(state,False,False,99999,68))
        self.assertNotIn("guard",state)
        self.assertEqual(guard_state.phase(state),"守护结束")

    def test_initial_confirmation_restarts(self):
        s = {}
        guard_state.transition(s,True,False,0,0)
        guard_state.transition(s,None,False,179,1)
        guard_state.transition(s,True,False,181,2)
        self.assertEqual(s["since"],181)
        self.assertEqual(guard_state.phase(s),"离家确认中")
        guard_state.transition(s,True,True,360,3)
        self.assertNotIn("since",s)
        self.assertEqual(guard_state.phase(s),"守护异常")

    def test_history_is_not_current_and_delayed_model_is_discarded(self):
        desk = dict(watch=None,plans=[],alerts=[],reminders=[],guard=guard_state.status({}))
        old = dict(uid="x",role="owner",clock={"stamp":100200},home={"zone":"UTC"},rooms=[],
                   devices=[],rules=[],logs=[],keeper=desk,reports=[
                       dict(stamp=100100,name="离家守护",summary="守护中断 · 人数未知",result="请留意"),
                       dict(stamp=100150,name="回家",summary="事件发生",result="完成")])
        state = dict(guard=[],startedAt=100110,missingAt=100120,recoveredAt=100190,recovery="人数读数已恢复")
        latest = dict(old, keeper=dict(desk,guard=guard_state.status(state)))
        def model(prompt,context,evidence):
            self.assertNotIn("中断",str(evidence))
            return "守护中断，异常。",evidence,"local-model"
        with patch.dict("os.environ", QI_LOCAL_AI="1"), patch.object(housekeeper,"current",side_effect=[old,latest,latest,latest]), \
                patch.object(housekeeper,"answer_from_facts",side_effect=model) as mocked:
            result = housekeeper.respond(None,"x")
            self.assertIn("已恢复",result["answer"])
            self.assertNotIn("中断",str(result))
            history = housekeeper.respond(None,"x","上次守护记录")
            self.assertIn("中断",str(history["rows"]))
            self.assertIn("守护中",history["answer"])
            mocked.assert_called_once()


class GuardHome(unittest.TestCase):
    service = test_phase4.NewHome.service
    setUp = test_phase4.NewHome.setUp
    wait = test_phase4.NewHome.wait
    device = test_phase4.NewHome.device

    def phase(self,label):
        return self.wait(lambda v:v["keeper"]["guard"]["phase"]==label)

    def test_reconnect_preserves_manual_light_and_rearms_after_return(self):
        self.sim.call(self.world,{"speed":60})
        v=self.phase("守护中")
        self.sim.call(self.world,{"speed":0})
        rule=next(r for r in v["rules"] if r["rule"]["kind"]=="guard")
        self.wait(lambda v:any(r["rule"]==rule["id"] and r["result"]!="处理中" for r in v["reports"]))
        lamp=next(d for d in v["devices"] if d["id"]==rule["rule"]["actions"][0]["device"])
        self.a.call(self.path+"devices/"+lamp["id"]+"/control",dict(requestId="mine",values={"power":True}))
        v=self.wait(lambda v:next(d for d in v["devices"] if d["id"]==lamp["id"])["power"])
        gate="/gateways/"+v["gateway"]["id"]
        self.sim.call(gate,{"online":False})
        self.phase("等待恢复")
        self.sim.call(gate,{"online":True})
        v=self.phase("守护中")
        self.assertIn("已恢复",self.a.call(self.path+"housekeeper/summary")["answer"])
        self.sim.call(self.world,{"local":"2026-12-20T19:00","speed":360})
        time.sleep(1.6)
        v=self.a.state()
        self.assertTrue(next(d for d in v["devices"] if d["id"]==lamp["id"])["power"])
        self.assertEqual(sum(bool(r["events"]) for r in v["reports"] if r["rule"]==rule["id"]),1)
        self.sim.call(self.world,{"people":1,"speed":0})
        self.phase("守护结束")
        self.sim.call(self.world,{"people":0,"speed":360})
        v=self.phase("守护中")
        self.assertEqual(sum(bool(r["events"]) for r in v["reports"] if r["rule"]==rule["id"]),2)

    def test_member_conflict_and_privacy(self):
        path=self.path+"housekeeper/"
        self.b.call("/api/join",self.a.call(self.path+"invite",{}))
        self.a.call(path+"presence",dict(state="在家",revision=0))
        self.sim.call(self.world,{"speed":360})
        self.phase("守护异常")
        time.sleep(1.5)
        self.assertEqual(self.a.state()["home"]["mode"],"日常")
        self.sim.call(self.world,{"people":1,"speed":0})
        self.wait(lambda v:self.device(v,"people")["values"].get("people")==1)
        self.a.call(path+"presence",dict(state="离家",revision=1))
        self.b.call(path+"presence",dict(state="离家",revision=2))
        self.b.call(path+"presence",dict(state="确认无人",revision=3))
        self.phase("守护异常")
        answer=self.b.call(path+"ask",dict(question="有守护提醒吗？"))
        self.assertIn("重新确认",answer["answer"])
        self.assertNotIn("人数",str(answer))
        self.assertNotIn(self.device(self.a.state(),"people")["name"],str(answer))
        self.b.call(path+"presence",dict(state="在家",revision=3))
        self.phase("未开启")

    def test_manual_retention_and_urgent_alert(self):
        path=self.path+"housekeeper/"
        self.a.call(path+"presence",dict(state="离家",revision=0))
        self.a.call(path+"presence",dict(state="确认无人",revision=1))
        def change(kind,values):
            hid=next(d["hardware"] for d in self.pack["devices"] if d["kind"]==kind)
            self.sim.call("/lights/"+hid,values)
        change("lamp",{"power":True})
        change("smartDoor",{"locked":False})
        view=self.a.state()
        lamp=self.device(view,"lamp")
        self.a.call(path+"keep",dict(device=lamp["id"],event=lamp["last"]["id"],keep=True,
                                     started=view["keeper"]["watch"]["started"]))
        self.sim.call(self.world,{"speed":360})
        v=self.wait(lambda v:any(r["summary"].startswith("守护开始") for r in v["reports"]))
        run=next(r for r in v["reports"] if r["summary"].startswith("守护开始"))
        self.assertNotIn(lamp["id"],[e["device"] for e in run["events"]])
        self.assertIn(lamp["id"],v["keeper"]["retained"])
        self.a.call(path+"read",dict(through=v["logs"][0]["id"]))
        urgent=self.a.state()["keeper"]["alerts"][0]
        self.assertEqual((urgent["level"],urgent["status"]),("紧急","门未锁"))
        change("smartDoor",{"locked":True})
        self.assertNotIn(urgent,self.a.state()["keeper"]["alerts"])
