"""Dialogue control through the real API and an isolated simulated gateway."""
import unittest
import test_phase4


class Commands(unittest.TestCase):
    service=test_phase4.NewHome.service
    setUp=test_phase4.NewHome.setUp
    wait=test_phase4.NewHome.wait
    device=test_phase4.NewHome.device

    def ask(self,question,focus="",client=None):
        return (client or self.a).call(self.path+"housekeeper/ask",dict(question=question,focus=focus))

    def decide(self,preview,confirm=True,status=200,client=None):
        return (client or self.a).call(self.path+"housekeeper/decision",
                                      dict(ticket=preview["ticket"],confirm=confirm),status)

    def test_control_requires_confirmation_and_cannot_replay(self):
        before=self.a.state()
        lamp=self.device(before,"lamp")
        for q in ("客厅主灯开着吗？","不要打开客厅主灯","十分钟后打开客厅主灯","把客厅主灯调到200%","关闭不存在的灯"):
            self.assertNotIn("ticket",self.ask(q))
        cancelled=self.ask("请关闭客厅主灯")
        self.assertTrue(self.decide(cancelled,False)["cancelled"])
        self.decide(cancelled,status=409)
        preview=self.ask("打开客厅主灯并调到 40%")
        self.assertIn("40%",preview["rows"][0]["status"])
        self.assertEqual(self.a.state()["logs"],before["logs"])
        event=self.decide(preview)["events"][0]
        self.decide(preview,status=409)
        self.wait(lambda v:self.device(v,"lamp")["brightness"]==40)
        v=self.a.state()
        self.assertTrue(self.device(v,"lamp")["power"])
        self.assertEqual(v["logs"][0]["id"],event)
        self.assertEqual(v["logs"][0]["result"],"成功")
        self.decide(self.ask("再暗一点",lamp["id"]))
        self.wait(lambda v:self.device(v,"lamp")["brightness"]==30)
        self.decide(self.ask("关掉它",lamp["id"]))
        self.wait(lambda v:not self.device(v,"lamp")["power"])

    def test_selection_batch_and_scene(self):
        q="打开客厅的灯"
        choice=self.ask(q)
        self.assertEqual(len(choice["choices"]),2)
        self.assertNotIn("ticket",choice)
        selected=self.ask(q,choice["choices"][0])
        self.assertEqual(len(selected["devices"]),1)
        batch=self.ask("把客厅所有灯都关掉")
        ids=self.decide(batch)["events"]
        self.assertEqual(len(ids),2)
        self.wait(lambda v:sum(e["id"] in ids and e["result"]=="成功" for e in v["logs"])==2)
        self.decide(selected,status=409)
        self.assertEqual(len(self.ask("关闭客厅主灯和电视")["rows"]),2)
        self.assertNotIn("ticket",self.ask("关闭客厅主灯和不存在的设备"))
        self.assertNotIn("ticket",self.ask("打开电视，然后关闭电视"))
        self.assertEqual(len(self.ask("关闭电视，然后打开空调")["rows"]),2)
        self.assertIn("26℃",self.ask("能帮我把空调开到26度吗？")["rows"][0]["status"])
        for q,detail in [("空调调到二十六度","26℃"),("把窗帘拉上","0%"),("把电视音量调到15","15%"),
                         ("把窗帘开到一半","50%"),("主灯亮度调到百分之四十","40%")]:
            self.assertIn(detail,self.ask(q)["rows"][0]["status"])
        preview=self.ask("运行「观影」")
        self.assertEqual(len(preview["rows"]),3)
        run=self.decide(preview)["run"]
        self.wait(lambda v:any(e["result"]=="移动中" for e in v["reports"][0]["events"]))
        self.sim.call(self.world,{"speed":1})
        v=self.wait(lambda v:any(r["id"]==run and r["result"]=="完成" for r in v["reports"]))
        self.assertEqual(self.device(v,"lamp")["brightness"],18)
        self.decide(preview,status=409)
        self.assertEqual(self.ask("执行晚安场景")["rows"][-1]["status"],"夜晚")

    def test_colloquial_adjustments(self):
        before=self.a.state()
        lamp=self.device(before,"lamp")
        q="把客厅的灯调稍微亮一点"
        choose=self.ask(q)
        self.assertEqual(len(choose["choices"]),2)
        self.assertNotIn("ticket",choose)
        all_lights=self.ask(choose["together"])
        self.assertEqual({d["id"] for d in all_lights["devices"]},set(choose["choices"]))
        self.decide(all_lights,False)
        selected=self.ask(q,lamp["id"])
        self.assertIn("75%",selected["rows"][0]["status"])
        self.assertEqual(before["logs"],self.a.state()["logs"])
        self.decide(selected)
        self.wait(lambda v:self.device(v,"lamp")["brightness"]==75)
        self.decide(self.ask("再暗一丢丢吧",lamp["id"]))
        self.wait(lambda v:self.device(v,"lamp")["brightness"]==70)
        for q,expected in [("麻烦你把客厅主灯稍微调暗一点好吗？","65%"),("空调往上调两度吧","26℃"),
                           ("空调再凉快点儿","23℃"),("电视声音小点呗","15%"),("客厅主灯能稍微亮一点吗？","75%"),
                           ("净化器风小一档","1档"),("把窗帘再拉开点儿","90%"),("音箱大声一点","35%")]:
            with self.subTest(q=q):
                self.assertIn(expected,self.ask(q)["rows"][0]["status"])
        for q in ["客厅主灯有多亮？","现在灯再亮一点了吗？","别把灯调暗一点","十分钟后再把主灯调亮一点","主灯调高两度"]:
            self.assertNotIn("ticket",self.ask(q))

    def test_permissions_and_scene_changes(self):
        uid=self.b.call("/api/join",self.a.call(self.path+"invite",{}))["uid"]
        lamp=self.device(self.a.state(),"lamp")
        preview=self.ask("关闭客厅主灯",client=self.b)
        self.decide(preview,status=409)
        self.a.call(self.path+"permissions",dict(cells=[dict(uid=uid,device=lamp["id"],before=2,level=0)]))
        self.decide(preview,status=409,client=self.b)
        self.assertNotIn(lamp["name"],str(self.ask("关闭客厅主灯",client=self.b)))
        self.assertNotIn("ticket",self.ask("运行观影",client=self.b))
        batch=self.ask("关闭全屋所有灯",client=self.b)
        self.assertNotIn(lamp["id"],str(batch))
        scene=self.ask("执行观影")
        rid=next(r["id"] for r in self.a.state()["rules"] if r["name"]=="观影")
        self.a.call(self.path+"rules/"+rid+"/toggle",{})
        self.decide(scene,status=409)
        self.assertFalse(self.a.state()["reports"])

    def test_offline_and_gateway_failures(self):
        hid=next(d["hardware"] for d in self.pack["devices"] if d["kind"]=="lamp")
        path="/lights/"+hid+"/fault"
        preview=self.ask("打开客厅主灯")
        self.sim.call(path,dict(fault="离线"))
        self.decide(preview,status=409)
        self.assertNotIn("ticket",self.ask("打开客厅主灯"))
        self.sim.call(path,dict(fault="拒绝"))
        event=self.decide(self.ask("打开客厅主灯"))["events"][0]
        self.wait(lambda v:any(e["id"]==event and e["result"]=="设备拒绝执行" for e in v["logs"]))
