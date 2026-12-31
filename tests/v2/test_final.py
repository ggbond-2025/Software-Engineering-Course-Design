"""Regression cases for the shared automation, gateway and keeper flows."""
import unittest
import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch
import test_live
import time
import test_phase4
import test_keeper_commands
from climate import automatic


class Climate(unittest.TestCase):
    def test_seasonal_setpoints(self):
        for month,indoor,outside,rh,mode,target in (
                (7,32,35,75,"制冷",26),(12,16,1,30,"制热",20)):
            values,note=automatic(month,indoor,outside,rh)
            self.assertEqual(values,dict(power=True,acMode=mode,target=target))
            self.assertIn(f"{rh}%",note)
        values,note=automatic(4,29,20,65)
        self.assertFalse(values)
        self.assertIn("通风",note)
        self.assertEqual(automatic(4,29,20,65,seasonal=False)[0]["target"],24)
        self.assertFalse(automatic(7,None,34,75)[0])


class ConfiguredLight(unittest.TestCase):
    service=test_live.Live.service
    wait=test_phase4.NewHome.wait

    def test_added_light_from_shared_definition(self):
        # Start a clean copy, changing only the shared template file.
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("definitions","backend","backend-v2","gateway-v2"):
            shutil.copytree(test_live.ROOT/folder,root/folder,
                            ignore=shutil.ignore_patterns("__pycache__","*.sqlite*",".venv","*.db",".env"))
        (root/"examples").mkdir()
        shutil.copyfile(test_live.ROOT/"examples/standard-home.json",root/"examples/standard-home.json")
        path=root/"definitions/space.json"
        lib=json.loads(path.read_text(encoding="utf8"))
        lib["studyLamp"]=dict(lib["readingLamp"],name="护眼灯")
        path.write_text(json.dumps(lib),encoding="utf8")
        self.enterContext(patch.object(test_live,"ROOT",root))
        test_live.Live.setUp(self)
        self.service("simulator")
        did=self.a.call(self.path+"devices",dict(kind="studyLamp",name="护眼灯",room="whole",requestId="light"))["id"]
        item=dict(id="read",kind="studyLamp",device=did,x=1000,y=1000,w=300,h=300,z=430)
        self.a.call(self.path+"plan",dict(revision="",plan=dict(walls=[],openings=[],items=[item])))
        preview=self.a.call(self.path+"housekeeper/ask",dict(question="打开护眼灯并调到42%"))
        self.a.call(self.path+"housekeeper/decision",dict(ticket=preview["ticket"],confirm=True))
        self.wait(lambda v:v["devices"][0]["brightness"]==42)
        self.a.call("/api/import",self.a.call(self.path+"package"))
        v=self.a.state()
        device=v["devices"][0]
        self.assertEqual(device["kind"],"studyLamp")
        self.assertEqual(device["brightness"],42)
        self.assertTrue(device["power"])
        self.assertNotEqual(device["id"],did)
        self.assertEqual(v["plan"]["items"][0]["device"],device["id"])


class Integration(unittest.TestCase):
    service=test_phase4.NewHome.service
    setUp=test_phase4.NewHome.setUp
    wait=test_phase4.NewHome.wait
    device=test_phase4.NewHome.device
    ask=test_keeper_commands.Commands.ask
    decide=test_keeper_commands.Commands.decide

    def save(self,**rule):
        return self.a.call(self.path+"rules",dict(rule=rule))["id"]

    def restore(self,package):
        self.home=self.a.call("/api/import",package)["houseId"]
        self.path="/api/homes/"+self.home+"/"
        self.world="/environment/"+self.home
        return self.wait(lambda v:all(not d["issue"] for d in v["devices"]))

    def test_chat_countdown_is_a_draft_until_saved(self):
        before=self.a.state()
        lamp=self.device(before,"lamp")["id"]
        preview=self.ask("十分钟后关闭客厅主灯")
        self.assertIn("18:40",preview["answer"])
        self.assertIn("暂停",preview["answer"])
        self.assertNotIn("ticket",preview)
        self.assertEqual(preview["scheduleDraft"]["countdown"],600)
        self.assertEqual(preview["scheduleDraft"]["actions"],[dict(device=lamp,values=dict(power=False))])
        q="请帮我三十秒后关闭客厅主灯"
        draft=self.ask(q)["scheduleDraft"]
        self.assertEqual(draft["countdown"],30)
        self.assertEqual(self.ask("半小时后关客厅主灯")["scheduleDraft"]["countdown"],1800)
        self.assertEqual(self.ask("两小时后把客厅空调调到26度")["scheduleDraft"]["countdown"],7200)
        selection=self.ask("5分钟后关掉客厅的灯")
        self.assertIn(lamp,selection["choices"])
        self.assertEqual(self.ask("5分钟后关掉客厅的灯",lamp)["scheduleDraft"]["countdown"],300)
        for invalid in ("十分钟后不要开客厅主灯","十分钟后客厅主灯开着吗","每天十分钟后打开主灯",
                        "一分钟后开灯两分钟后关灯","十天后打开客厅主灯","十十分钟后开灯","0秒后打开客厅主灯",
                        "十分钟后把客厅主灯调暗一点","一小时后打开客厅主灯和电视","200小时后打开客厅主灯"):
            result=self.ask(invalid)
            self.assertNotIn("ticket",result,invalid)
            self.assertNotIn("scheduleDraft",result,invalid)
        self.assertEqual(before["logs"],self.a.state()["logs"])
        self.assertEqual(len(self.a.state()["rules"]),len(before["rules"]))
        self.b.call("/api/join",self.a.call(self.path+"invite",{}))
        self.assertNotIn("scheduleDraft",self.ask(q,client=self.b))
        self.b.call(self.path+"rules",dict(rule=draft),403)
        rid=self.save(**draft)
        self.assertEqual(self.ask(q)["relatedRules"],[rid])
        self.assertTrue(self.device(self.a.state(),"lamp")["power"])
        self.sim.call(self.world,dict(speed=60))
        v=self.wait(lambda v:not self.device(v,"lamp")["power"])
        self.assertEqual(sum(r["rule"]==rid for r in v["reports"]),1)

    def test_countdown_rechecks_admin_and_room(self):
        uid=self.b.call("/api/join",self.a.call(self.path+"invite",{}))["uid"]
        path=self.path+"members/"+uid
        self.a.call(path,dict(action="admin"))
        draft=self.ask("一分钟后关闭客厅主灯",client=self.b)["scheduleDraft"]
        self.b.call(self.path+"rules",dict(rule=draft))
        self.a.call(path,dict(action="member"))
        v=self.a.state()
        tv=self.device(v,"tv")
        self.save(kind="time",name="移动设备",countdown=60,actions=[dict(device=tv["id"],values=dict(power=True))])
        self.a.call(self.path+"devices/"+tv["id"],dict(name=tv["name"],room="unassigned"))
        self.sim.call(self.world,dict(speed=60))
        v=self.wait(lambda v:len(v["reports"])>=2)
        self.assertIn("失去管理权限",str(v["reports"]))
        self.assertIn("房间已变化",str(v["reports"]))
        self.assertFalse(self.device(v,"tv")["power"])
        self.assertTrue(self.device(v,"lamp")["power"])

    def test_spring_ventilation_avoids_invalid_setpoint(self):
        self.sim.call(self.world,dict(local="2026-04-10T12:00",outdoor=20))
        self.sim.call("/climate/"+self.room,dict(air=29))
        self.wait(lambda v:v["environment"][self.room]["air"]["value"]==29)
        reply=self.ask("外面很热")
        self.assertIn("29",reply["answer"])
        self.assertNotIn("ticket",reply)
        self.assertNotIn("降温方案",str(reply))

    def test_date_schedule_does_not_replay_on_rewound_export(self):
        feeder=self.device(self.a.state(),"feeder")
        self.save(name="单次预约",kind="time",date="2026-12-20",at="18:31",
                  actions=[dict(device=feeder["id"],values=dict(feed=True))])
        self.sim.call(self.world,dict(speed=60))
        self.wait(lambda v:self.device(v,"feeder")["values"]["feeds"]==1)
        self.sim.call(self.world,dict(local="2026-12-20T18:30",speed=0))
        package=self.a.call(self.path+"package")
        self.assertEqual(package["rules"][-1]["lastDay"],"2026-12-20")
        self.restore(package)
        self.sim.call(self.world,dict(speed=60))
        self.wait(lambda v:v["clock"]["stamp"]>=package["simulation"]["stamp"]+90)
        self.assertEqual(self.device(self.a.state(),"feeder")["values"]["feeds"],1)
        self.assertFalse(any(r["name"]=="单次预约" for r in self.a.state()["reports"]))

    def test_countdown_preserves_deadline_and_never_replays(self):
        feeder=self.device(self.a.state(),"feeder")
        self.save(name="喂一次",kind="time",countdown=60,
                  actions=[dict(device=feeder["id"],values=dict(feed=True))])
        pending=self.a.call(self.path+"package")
        end=pending["rules"][-1]["countdownEnd"]
        pending["simulation"]["stamp"]+=25
        self.assertEqual(self.restore(pending)["rules"][-1]["due"],end)
        self.sim.call(self.world,dict(speed=60))
        self.wait(lambda v:self.device(v,"feeder")["values"]["feeds"]==1)
        self.sim.call(self.world,dict(speed=0))
        done=self.a.call(self.path+"package")
        self.assertEqual(done["rules"][-1]["countdownEnd"],0)
        for package in (done,pending):
            if package is pending:
                package["rules"][-1].pop("countdownEnd")
            v=self.restore(package)
            saved=v["rules"][-1]
            self.assertFalse(saved["enabled"])
            self.a.call(self.path+"rules/"+saved["id"]+"/toggle",{},400)
            self.sim.call(self.world,dict(speed=60))
            time.sleep(1.3)
            self.assertEqual(self.device(self.a.state(),"feeder")["values"]["feeds"],int(package is done))

    def test_delayed_authorization_takeover_and_release(self):
        uid=self.b.call("/api/join",self.a.call(self.path+"invite",{}))["uid"]
        v=self.a.state()
        lamp=self.device(v,"lamp")["id"]
        tv=self.device(v,"tv")["id"]
        speaker=self.device(v,"speaker")["id"]
        rid=self.save(kind="manual",name="延时测试",actions=[
            dict(device=did,values=dict(power=True),delay=30) for did in (lamp,tv,speaker)])
        path=self.path+"rules/"+rid+"/run"
        self.b.call(path,{})
        self.assertTrue(all(e["result"]=="等待延时" for e in self.a.state()["reports"][0]["events"]))
        self.a.call(self.path+"permissions",dict(cells=[dict(uid=uid,device=lamp,before=2,level=1)]))
        self.wait(lambda v:all(e["result"].startswith(("权限","授权")) for e in v["reports"][0]["events"]))
        preview=self.ask("运行延时测试")
        self.assertIn("延时 30 秒",preview["rows"][0]["status"])
        run=self.decide(preview)["run"]
        self.a.call(self.path+"devices/"+tv+"/control",dict(requestId="newer",values=dict(power=False)))
        time.sleep(.8)
        self.assertFalse(self.device(self.a.state(),"speaker")["power"])
        self.sim.call(self.world,dict(speed=60))
        v=self.wait(lambda v:self.device(v,"speaker")["power"])
        self.assertFalse(self.device(v,"tv")["power"])
        events=next(r for r in v["reports"] if r["id"]==run)["events"]
        self.assertIn("更新操作",next(e["result"] for e in events if e["device"]==tv))
        self.assertEqual(sum(e["result"]=="成功" for e in events),2)

    def test_opt_in_rechecks_current_threshold_once(self):
        did=self.device(self.a.state(),"tv")["id"]
        rule=dict(name="阈值检查",kind="when",conditions=[
            dict(source=self.room,key="air",op="gt",value=20)],
            actions=[dict(device=did,values={"power":True},delay=15)])
        rid=self.save(**rule)
        before=self.a.call(self.path+"rules/preview",dict(rule=rule))
        self.assertIn("不会立即执行",str(before))
        self.assertFalse(self.a.state()["reports"])
        self.a.call(self.path+"rules",dict(rule=rule,id=rid,checkOnSave=True))
        self.wait(lambda v:v["reports"] and v["reports"][0]["events"][0]["result"]=="等待延时")
        self.sim.call(self.world,dict(speed=60))
        v=self.wait(lambda v:self.device(v,"tv")["power"])
        self.assertEqual(sum(r["rule"]==rid for r in v["reports"]),1)
        self.assertTrue(v["reports"][0]["events"][0]["result"]=="成功")

    def test_delayed_clock_jump_and_conditions(self):
        v=self.a.state()
        did=self.device(v,"tv")["id"]
        rid=self.save(kind="manual",name="延时复查",actions=[dict(device=did,values={"power":True},delay=30)],
                      conditions=[dict(source=self.room,key="air",op="gt",value=5)])
        path=self.path+"rules/"+rid+"/run"
        self.a.call(path,{})
        self.sim.call(self.world,dict(local="2026-12-20T18:50"))
        self.wait(lambda v:"跳变" in v["reports"][0]["events"][0]["result"])
        self.a.call(path,{})
        self.sim.call("/climate/"+self.room,dict(air=4))
        self.wait(lambda v:v["environment"][self.room]["air"]["value"]==4)
        self.sim.call(self.world,dict(speed=60))
        self.wait(lambda v:"条件已变化" in v["reports"][0]["events"][0]["result"])
        self.assertFalse(self.device(self.a.state(),"tv")["power"])

    def test_scene_preconditions_occupancy_and_explanation(self):
        self.assertIn("没有检测到人",self.ask("现在有人在家吗？")["answer"])
        self.b.call("/api/join",self.a.call(self.path+"invite",{}))
        self.assertIn("无法判断",self.ask("家里有人吗",client=self.b)["answer"])
        self.assertEqual(self.ask("运行睡眠场景")["rows"][-1]["status"],"夜晚")
        self.assertNotIn("ticket",self.ask("出门前帮我检查一下"))
        self.decide(self.ask("运行回家场景"))
        self.assertIn("跳过",self.a.state()["reports"][0]["summary"])
        self.sim.call(self.world,dict(local="2026-07-01T16:00",outdoor=35))
        self.sim.call("/climate/"+self.room,dict(air=32,humidity=75))
        self.wait(lambda v:v["environment"][self.room]["air"]["value"]==32)
        self.assertIn("26℃",self.ask("运行回家")["answer"])
        self.sim.call(self.world,dict(people=1))
        v=self.wait(lambda v:self.device(v,"airConditioner")["power"])
        self.assertEqual(self.device(v,"airConditioner")["values"]["target"],26)
        self.assertIn("1 人",self.ask("家里有几个人")["answer"])
        self.assertIn("采样时间",self.ask("家里有几个人")["answer"])
        why=self.ask("刚才空调为什么自动打开了？")
        for word in ("舒适温控","32","26℃","75%","成功"):
            self.assertIn(word,why["answer"])
        self.assertNotIn("ticket",why)
        self.assertEqual(why["relatedRules"],[next(r["id"] for r in v["rules"] if r["name"]=="舒适温控")])
        self.assertNotIn("舒适温控",str(self.ask("空调为什么打开了",client=self.b)))
        self.decide(self.ask("运行离家场景"))
        self.assertEqual(self.a.state()["home"]["mode"],"日常")

    def test_scene_exclusion_limits_confirmation(self):
        v=self.a.state()
        curtain=self.device(v,"curtain")["id"]
        q="我想看电影，但是别动窗帘"
        draft=self.ask(q)
        self.assertIn("已排除窗帘",draft["answer"])
        self.assertNotIn(curtain,[row["device"] for row in draft["rows"]])
        path=self.path+"housekeeper/decision"
        self.a.call(path,dict(ticket=draft["ticket"],confirm=True,selected=[curtain]),422)
        draft=self.ask(q)
        self.a.call(path,dict(ticket=draft["ticket"],confirm=True,selected=draft["selected"]))
        after=self.wait(lambda v:self.device(v,"tv")["power"])
        self.assertEqual(self.device(after,"curtain")["last"],self.device(v,"curtain")["last"])
        self.assertNotIn("ticket",self.ask("我明天想看电影，但是别动窗帘"))
        self.assertNotIn("ticket",self.ask("我想看电影，别动不存在的灯"))

    def test_ac_combined_no_partial_application(self):
        q="把客厅空调设为制冷模式，温度26度，风速二档"
        draft=self.ask(q)
        self.assertIn("不开机",draft["answer"])
        more=draft["followUps"][0]
        alternate=self.ask(more["question"],more["focus"])
        self.assertIn("ticket",alternate)
        for text in ("电源 开","26","制冷","2档"):
            self.assertIn(text,alternate["rows"][0]["status"])
        self.decide(alternate,False)
        self.assertIn("制冷",draft["rows"][0]["status"])
        self.assertIn("2档",draft["rows"][0]["status"])
        for text in ("不要"+q,q+"，加点音乐",q+"，温度29度","明天客厅空调打开并调到26度",q.replace("二档","四档")):
            self.assertNotIn("ticket",self.ask(text),text)
        self.decide(draft)
        v=self.wait(lambda v:self.device(v,"airConditioner")["values"]["target"]==26)
        self.assertFalse(self.device(v,"airConditioner")["power"])
        self.decide(self.ask("客厅空调打开并调到25度"))
        v=self.wait(lambda v:self.device(v,"airConditioner")["power"])
        self.assertEqual(self.device(v,"airConditioner")["values"]["target"],25)

    def test_curtain_resume_and_offline_preview(self):
        v=self.a.state()
        curtain=self.device(v,"curtain")["id"]
        lamp=self.device(v,"lamp")["id"]
        action=dict(device=lamp,values=dict(power=True))
        rule=dict(name="试运行",kind="manual",actions=[action])
        hid=next(d["hardware"] for d in self.pack["devices"] if d["id"]==lamp)
        self.sim.call("/lights/"+hid+"/fault",dict(fault="离线"))
        for expected in ("全部不可用","部分目标不可用"):
            preview=self.a.call(self.path+"rules/preview",dict(rule=rule))
            self.assertFalse(preview["ready"])
            self.assertIn(expected,preview["status"])
            rule["actions"].append(dict(device=curtain,values=dict(curtain=0)))
        self.sim.call("/lights/"+hid+"/fault",dict(fault="正常"))
        self.a.call(self.path+"devices/"+curtain+"/control",dict(requestId="curtain",values=dict(curtain=0)))
        v=self.wait(lambda v:self.device(v,"curtain")["moving"].get("curtain")==0)
        self.assertEqual(self.device(v,"curtain")["last"]["result"],"移动中")
        self.restore(self.a.call(self.path+"package"))
        self.sim.call(self.world,dict(speed=1))
        v=self.wait(lambda v:self.device(v,"curtain")["values"]["curtain"]==0)
        history=self.a.call(self.path+"devices/"+self.device(v,"curtain")["id"]+"/history")
        self.assertGreater(len(history),1)
        self.assertEqual(history[-1]["curtain"],0)
