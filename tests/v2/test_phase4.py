"""End-to-end cases using the same simulated hardware and clock as the demo."""
import sys
import sqlite3
from contextlib import closing
import time
import unittest
import test_live
from test_live import ROOT
sys.path.insert(0,str(ROOT/"backend-v2"))
from environment import aggregate
from catalog import TYPES, initial, CAPS, check
from rules import Rule
from engine import due


class Contracts(unittest.TestCase):
    def test_all_templates(self):
        self.assertGreaterEqual(len(TYPES),24)
        for kind,t in TYPES.items():
            state=initial(kind)
            for k in t["keys"]:
                mode=CAPS[k]["mode"]
                if mode=="read":
                    self.assertIn(k,state)
                else:
                    value=True if mode=="action" else state[k]
                    self.assertEqual(check(kind,{k:value},True),{k:value})
        self.assertEqual(check("lamp",{"temperature":4000}),{"kelvin":4000})

    def test_summary(self):
        for vals,expected in [([],None),([20],20),([20,21],20.5),([20,26],None),([21,22,60],22)]:
            self.assertEqual(aggregate(vals,"air"),expected)
        self.assertEqual(aggregate([40,50],"humidity"),45)
        self.assertIsNone(aggregate([40,51],"humidity"))

    def test_schedule_watermark(self):
        from datetime import timezone
        class C:
            now=0
            tz=timezone.utc
        r=Rule(kind="time",name="single",at="00:01",date="1970-01-01")
        s={}
        self.assertFalse(due(C,r,s))
        C.now=240
        self.assertTrue(due(C,r,s))
        C.now=30
        self.assertFalse(due(C,r,s))
        C.now=120
        self.assertFalse(due(C,r,s))


class PresetTime(unittest.TestCase):
    service=test_live.Live.service
    setUp=test_live.Live.setUp

    def test_live_presets_and_snapshot_clocks(self):
        homes=[]
        for phase in ("phase4","phase5"):
            start=time.time()
            home=self.a.call("/api/demo/"+phase,{})["houseId"]
            homes.append(home)
            package=self.a.call("/api/homes/"+home+"/package")
            self.assertLessEqual(start,package["simulation"]["stamp"])
            self.assertLessEqual(package["simulation"]["stamp"],time.time())
        yesterday=time.time()-86400
        package["simulation"].update(stamp=yesterday,speed=0)
        paused=self.a.call("/api/import",package)["houseId"]
        with closing(sqlite3.connect(self.db)) as db, db:
            # Emulate a shutdown with one synchronized clock and one manual clock.
            db.execute("UPDATE simulation SET stamp=?,wall=? WHERE home=?",(yesterday,yesterday,homes[0]))
            db.execute("UPDATE simulation SET stamp=?,wall=? WHERE home=?",(yesterday-3600,yesterday,homes[1]))
        sim=self.service("simulator")
        def clocks():
            return {h["home"]:h for h in sim.call("/world")["homes"]}
        world=clocks()
        self.assertEqual(world[homes[0]]["stamp"],world[homes[0]]["wall"])
        self.assertEqual(world[homes[0]]["generation"],1)
        self.assertAlmostEqual(world[homes[1]]["stamp"],yesterday-3600,delta=2)
        self.assertEqual(world[paused]["stamp"],yesterday)
        sim.call("/environment/"+paused,dict(local="now",speed=1))
        synced=clocks()[paused]
        self.assertEqual(synced["stamp"],synced["wall"])
        self.assertAlmostEqual(synced["stamp"],time.time(),delta=2)


class NewHome(unittest.TestCase):
    service=test_live.Live.service

    def setUp(self):
        test_live.Live.setUp(self)
        self.sim=self.service("simulator")
        self.home=self.a.call("/api/demo/phase4",{})["houseId"]
        self.path="/api/homes/"+self.home+"/"
        self.world="/environment/"+self.home
        # Only the scripted scenarios require a fixed date and time.
        self.sim.call(self.world,{"local":"2026-12-20T18:30","speed":0})
        self.wait(lambda v: "people" in self.device(v,"people")["values"])
        self.room=self.device(self.a.state(),"airConditioner")["room"]
        self.pack=self.a.call(self.path+"package")

    def device(self,v,k):
        return next(d for d in v["devices"] if d["kind"]==k)

    def wait(self,predicate):
        for _ in range(70):
            v=self.a.state()
            if predicate(v):
                return v
            time.sleep(.1)
        self.fail(str(v["reports"][:2]))

    def test_environment_guard(self):
        self.sim.call("/climate/"+self.room,{"air":32})
        v=self.wait(lambda v:v["environment"][self.room]["air"]["value"]==32)
        self.assertEqual(set(v["environment"][self.room]),{"air","humidity"})
        self.assertFalse(self.device(v,"airConditioner")["power"])
        time.sleep(.6)
        self.sim.call(self.world,{"people":1})
        v=self.wait(lambda v:self.device(v,"airConditioner")["power"])
        self.sim.call(self.world,{"speed":10})
        self.wait(lambda v:v["environment"][self.room]["air"]["value"]<32)
        ac=self.device(v,"airConditioner")["id"]
        self.a.call(self.path+"devices/"+ac+"/control",dict(requestId="override",values={"power":False}))
        self.wait(lambda v:any(r["status"]=="人工接管" for r in v["rules"]))
        time.sleep(1)
        self.assertFalse(self.device(self.a.state(),"airConditioner")["power"])
        sensor=next(d["hardware"] for d in self.pack["devices"] if d["kind"]=="people")
        self.sim.call("/lights/"+sensor+"/fault",{"fault":"离线"})
        self.sim.call(self.world,{"people":0,"speed":60})
        time.sleep(3.8)
        self.assertEqual(self.a.state()["home"]["mode"],"日常")
        self.sim.call("/lights/"+sensor+"/fault",{"fault":"正常"})
        self.wait(lambda v:v["home"]["mode"]=="离家")
        self.sim.call(self.world,{"people":1})
        self.wait(lambda v:v["home"]["mode"]=="日常")
        self.assertTrue(any("守护结束" in r["summary"] for r in self.a.state()["reports"]))

    def test_privacy_manual_preview_and_import(self):
        a,b,p=self.a,self.b,self.path
        uid=b.call("/api/join",a.call(p+"invite",{}))["uid"]
        v=a.state()
        self.assertEqual(len(v["devices"]),25)
        self.assertEqual(len(v["rules"]),9)
        self.assertFalse(any(d["kind"] in ("people","camera") for d in b.state()["devices"]))
        for k in ("people","camera"):
            d=self.device(v,k)
            b.call(p+"devices/"+d["id"]+("/history" if k=="people" else "/image"),status=403)
        scene=next(x for x in v["rules"] if x["name"]=="观影")
        path=p+"rules/"+scene["id"]+"/run"
        self.assertTrue(a.call(p+"rules/preview",dict(rule=scene["rule"]))["ready"])
        self.assertFalse(a.state()["reports"])
        lamp=self.device(v,"lamp")["id"]
        a.call(p+"permissions",dict(cells=[dict(uid=uid,device=lamp,before=2,level=1)]))
        b.call(path,{},403)
        self.assertFalse(a.state()["reports"])
        a.call(path,{})
        self.wait(lambda v:any(e["result"]=="移动中" for e in v["reports"][0]["events"]))
        self.sim.call(self.world,{"speed":1})
        self.wait(lambda v:v["reports"][0]["result"]=="完成")
        day=p+"journal?day=2026-12-20"
        page=a.call(day)
        self.assertEqual(len(page["events"]),4)
        self.assertEqual(len(page["reports"]),1)
        tail=a.call(day+"&offset=4")
        self.assertEqual(len(tail["events"])+len(tail["reports"]),1)
        self.assertFalse(b.call(day)["reports"])
        a.call(p+"reload",self.pack)
        v=a.state()
        self.assertFalse(v["reports"])
        self.assertNotEqual(lamp,self.device(v,"lamp")["id"])
        path=p+"rules/"+next(r for r in v["rules"] if r["name"]=="观影")["id"]+"/run"
        a.call(path,{})
        self.wait(lambda v:self.device(v,"lamp")["brightness"]==18)

    def test_conditions_priority_and_receipts(self):
        p=self.path
        lamp=self.device(self.a.state(),"lamp")["id"]
        def save(name,brightness,priority=1,t=30):
            return self.a.call(p+"rules",dict(rule=dict(name=name,kind="when",priority=priority,
                conditions=[dict(source=self.room,key="air",op="ge",value=t)],
                actions=[dict(device=lamp,values=dict(brightness=brightness))])))
        save("测试A",30)
        save("测试B",90)
        save("测试C",55,2,34)
        save("测试D",22,1,34)
        self.sim.call("/climate/"+self.room,{"air":31})
        v=self.wait(lambda v:len(v["reports"])>=2)
        self.assertTrue(all("同级冲突" in x["events"][0]["result"] for x in v["reports"][:2]))
        self.sim.call("/climate/"+self.room,{"air":36})
        self.wait(lambda v:self.device(v,"lamp")["brightness"]==55)
        feeder=self.device(v,"feeder")["id"]
        for _ in range(2):
            self.a.call(p+"devices/"+feeder+"/control",dict(requestId="once",values={"feed":True}))
        self.wait(lambda v:self.device(v,"feeder")["values"]["feeds"]==1)
        time.sleep(.4)
        self.assertEqual(self.device(self.a.state(),"feeder")["values"]["feeds"],1)

    def test_clock_skip_jump_wait_and_rewind(self):
        def add(name,**schedule):
            rule=dict(name=name,kind="time",mode="夜晚",**schedule)
            return self.a.call(self.path+"rules",dict(rule=rule))["id"]
        def has(name):
            return lambda v:any(r["name"]==name for r in v["reports"])
        add("被跳过",at="18:31")
        self.sim.call(self.world,{"local":"2026-12-20T18:32"})
        time.sleep(.8)
        self.assertFalse(has("被跳过")(self.a.state()))
        skip=add("明天再来",at="18:33")
        self.a.call(self.path+"rules/"+skip+"/skip",{})
        add("到时检查",at="18:33",wait=600,conditions=[
            dict(source=self.room,key="air",op="gt",value=30)])
        add("倒计时",countdown=30)
        self.sim.call(self.world,{"speed":60})
        self.wait(has("明天再来"))
        self.sim.call(self.world,{"speed":0})
        self.assertFalse(has("到时检查")(self.a.state()))
        self.sim.call("/climate/"+self.room,{"air":32})
        self.wait(has("到时检查"))
        self.sim.call(self.world,{"local":"2026-12-20T18:32"})
        time.sleep(.8)
        self.sim.call(self.world,{"speed":60})
        time.sleep(2)
        v=self.a.state()
        for name in ["明天再来","到时检查","倒计时"]:
            self.assertEqual(sum(r["name"]==name for r in v["reports"]),1)

    def test_catalog_controls_disconnect_and_restore(self):
        v=self.a.state()
        for d in v["devices"]:
            kind=d["kind"]
            values={k:CAPS[k]["default"] for k in d["keys"] if CAPS[k]["mode"]=="write"}
            if values:
                self.a.call(self.path+"devices/"+d["id"]+"/control",dict(requestId=kind,values=values))
            for k in d["keys"]:
                if CAPS[k]["mode"] in ("measure","read"):
                    self.a.call(self.path+"devices/"+d["id"]+"/control",
                                dict(requestId=kind+k,values={k:CAPS[k]["default"]}),403)
        self.wait(lambda v:all(not d["last"] or d["last"]["result"]=="成功" for d in v["devices"]))
        gate="/gateways/"+v["gateway"]["id"]
        self.sim.call(gate,{"online":False})
        self.assertTrue(all(d["issue"] for d in self.a.state()["devices"]))
        self.sim.call(gate,{"online":True})
        self.wait(lambda v:all(not d["issue"] for d in v["devices"]))
        self.assertEqual(len(self.a.state()["devices"]),25)
