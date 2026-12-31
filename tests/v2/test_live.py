"""Integration tests against isolated, ephemeral loopback services."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler, HTTPCookieProcessor

ROOT = Path(__file__).resolve().parents[2]


class Client:
    def __init__(self, url):
        self.url = url
        self.http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def call(self, path, data=None, status=200):
        req = Request(self.url+path, None if data is None else json.dumps(data).encode(),
                      {"Content-Type": "application/json"})
        try:
            res = self.http.open(req, timeout=5)
        except HTTPError as exc:
            res = exc
        with res:
            value = json.load(res)
            if res.code != status:
                raise AssertionError((path, res.code, status, value))
            return value

    def state(self):
        return self.call("/api/state")


def cleanup_database(tmp):
    # Windows may briefly keep SQLite file handles after the server process exits.
    for attempt in range(11):
        try:
            tmp.cleanup()
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != 32 or attempt == 10:
                raise
            time.sleep(.1)


class Live(unittest.TestCase):
    def service(self, app):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, QI_DB=self.db, PYTHONPATH=os.pathsep.join(
            str(ROOT / d) for d in ("backend-v2", "gateway-v2")))
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", app+":app",
                                 "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
        self.addCleanup(proc.wait, timeout=5)
        self.addCleanup(proc.terminate)
        c = Client(f"http://127.0.0.1:{port}")
        for _ in range(100):
            try:
                c.call("/health")
                return c
            except OSError:
                time.sleep(.05)
        self.fail("server start")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(cleanup_database, tmp)
        self.db = tmp.name + "/test.sqlite"
        self.a = self.service("api")
        self.b = Client(self.a.url)
        for user, name in [(self.a,"alice"),(self.b,"bob")]:
            user.call("/api/register",dict(username=name,password="sample123"))
        self.home = self.a.call("/api/homes",dict(name="家"))["houseId"]
        self.path = "/api/homes/"+self.home+"/"
        self.invite = self.a.call(self.path+"invite",{})
        self.uid = self.b.call("/api/join", self.invite)["uid"]

    def test_demo_delete(self):
        a,b = self.a,self.b
        demo = "/api/demo/phase5"
        home = a.call(demo,{})["houseId"]
        path = "/api/homes/"+home+"/"
        self.assertEqual(a.call(demo,{})["houseId"],home)
        b.call(demo,{},403)
        b.call("/api/join",a.call(path+"invite",{}))
        self.assertEqual(b.call(demo,{})["houseId"],home)
        b.call(path+"delete",dict(name="栖霞庭 8-1602"),403)
        a.call(path+"delete",dict(name="错误"),409)
        a.call(path+"delete",dict(name="栖霞庭 8-1602"))
        for client in (a,b):
            self.assertEqual(client.state()["houseId"],self.home)
        self.assertNotEqual(a.call(demo,{})["houseId"],home)
        a.call(path+"delete",dict(name="栖霞庭 8-1602"),409)

    def test_homes(self):
        a,b,p = self.a,self.b,self.path
        b.call("/api/join",self.invite)
        self.assertEqual(len(a.state()["members"]),2)
        b.call(p+"rooms",dict(name="客厅",kind="客厅"),403)
        a.call(p+"members/"+self.uid,dict(action="admin"))
        b.call(p+"members/"+a.state()["uid"],dict(action="member"),403)
        room = dict(name="卧室",kind="卧室")
        rid = b.call(p+"rooms",room)["id"]
        a.call(p+"rooms",room,409)
        a.call(p+"rooms/"+rid,dict(name="主卧",kind="卧室"))
        self.assertEqual(b.state()["rooms"][0]["name"],"主卧")
        other = b.call("/api/homes",dict(name="第二个家"))["houseId"]
        b.call(p+"rooms",room,409)
        b.call("/api/logout",{})
        b.call("/api/state",status=401)
        b.call("/api/login",dict(username="bob",password="sample123"))
        self.assertEqual(b.state()["houseId"],other)
        b.call(p+"select",{})
        a.call(p+"members/"+self.uid,dict(action="member"))
        a.call(p+"members/"+self.uid,dict(action="remove"))
        self.assertIsNone(b.state()["houseId"])
        b.call("/api/join",self.invite,400)

    def light(self):
        self.sim = self.service("simulator")
        data = dict(name="客厅灯",room="whole",requestId="a")
        self.did = self.a.call(self.path+"devices",data)["id"]
        self.assertEqual(self.did,self.a.call(self.path+"devices",data)["id"])
        self.device = self.path+"devices/"+self.did
        world = self.sim.call("/world")
        gid = next(g["id"] for g in world["gates"] if g["home"] == self.home)
        self.hid = next(light["id"] for light in world["lights"] if light["gateway"] == gid)

    def test_device(self):
        self.light()
        a,b,p = self.a,self.b,self.path
        a.call(p+"devices",dict(name="台灯",room="unassigned",requestId="b"))
        self.assertEqual(len([g for g in self.sim.call("/world")["gates"] if g["home"]==self.home]),1)
        cmd = dict(requestId="c",values=dict(power=True,brightness=56,temperature=4200))
        send = self.device+"/control"
        first = b.call(send,cmd)
        self.assertEqual(first["id"], b.call(send,cmd)["id"])
        time.sleep(.65)
        self.assertEqual(a.state()["devices"][0]["brightness"],56)
        self.assertTrue(next(l for l in self.sim.call("/world")["lights"] if l["id"] == self.hid)["power"])
        path = "/lights/"+self.hid
        self.sim.call(path,dict(power=False))
        self.assertFalse(b.state()["devices"][0]["power"])
        for fault,msg in (("离线","设备离线"),("拒绝","设备拒绝执行"),("无响应","响应超时")):
            self.sim.call(path+"/fault",dict(fault=fault))
            b.call(send,dict(cmd,requestId=fault))
            time.sleep(3.7 if fault=="无响应" else .7)
            self.assertEqual(a.state()["devices"][0]["last"]["result"],msg)
        self.sim.call(path+"/fault",dict(fault="正常"))
        time.sleep(.5)
        self.assertFalse(a.state()["devices"][0]["power"])
        a.call(self.device+"/remove",{})
        self.assertEqual(a.state()["available"][0]["id"],self.hid)

    def test_pair(self):
        sim=self.service("simulator")
        gid=sim.call("/gateways",{})["id"]
        path="/gateways/"+gid
        hid=sim.call(path+"/lights",dict(name="灯"))["id"]
        code = next(g["code"] for g in sim.call("/world")["gates"] if g["id"] == gid)
        self.a.call(self.path+"pair",dict(code=code))
        data=dict(name="灯",room="whole",hardware=hid,requestId="test")
        self.a.call(self.path+"devices", data)
        self.a.call(self.path+"devices", dict(data,requestId="again"),409)
        sim.call(path,dict(online=False))
        self.assertEqual(self.a.state()["devices"][0]["issue"],"网关离线")
        self.a.call(self.path+"devices", dict(name="新灯",room="whole",requestId="blocked"),400)
        self.assertEqual(self.a.state()["gateway"]["id"],gid)
        sim.call(path,dict(online=True))
        sim.call("/lights/"+hid+"/remove",{})
        self.assertEqual(self.a.state()["devices"][0]["issue"],"设备已断开")

    def test_grants(self):
        self.light()
        a,b,p=self.a,self.b,self.path
        def grant(before,level):
            return dict(cells=[dict(uid=self.uid,device=self.did,before=before,level=level)])
        b.call(p+"permissions",grant(2,1),403)
        a.call(p+"permissions",grant(2,1))
        self.assertEqual(b.state()["devices"][0]["level"],1)
        a.call(p+"permissions",grant(2,0),409)
        cmd=dict(requestId="x",values=dict(power=True))
        b.call(self.device+"/control",cmd,403)
        a.call(p+"permissions",grant(1,2))
        b.call(self.device+"/control",cmd)
        a.call(p+"permissions",grant(2,0))
        self.assertEqual(b.state()["devices"],[])
        self.assertEqual(b.state()["logs"],[])

    def test_package(self):
        self.light()
        a,b,p=self.a,self.b,self.path
        a.call(p+"permissions",dict(cells=[dict(uid=self.uid,device=self.did,before=2,level=1)]))
        snapshot=a.call(p+"package")
        b.call(p+"package",status=403)
        a.call(p+"reload",snapshot,403)
        other=a.call("/api/import",snapshot)["houseId"]
        q="/api/homes/"+other+"/"
        self.assertNotEqual(self.home,other)
        self.assertNotEqual(a.state()["devices"][0]["id"],self.did)
        self.assertEqual(a.state()["pending"][0]["username"],"bob")
        b.call("/api/join",a.call(q+"invite",{}))
        self.assertEqual(b.state()["devices"][0]["level"],1)
        a.call(q+"edit",dict(name="modified"))
        a.call(q+"reload",dict(snapshot,devices=snapshot["devices"]*2),400)
        self.assertEqual(a.state()["home"]["name"],"modified")
        a.call(q+"reload",snapshot)
        self.assertEqual(b.state()["devices"][0]["level"],1)
        self.assertEqual(a.state()["home"]["name"],"家")
        a.call(p+"select",{})
        self.assertEqual(a.state()["devices"][0]["id"],self.did)

    def test_latest_and_recovery(self):
        self.light()
        a,b,p=self.a,self.b,self.path
        rid=a.call(p+"rooms",dict(name="客厅",kind="客厅"))["id"]
        a.call(self.device,dict(name="灯",room=rid))
        a.call(p+"rooms/"+rid,dict(name="书房",kind="书房"))
        self.assertEqual(b.state()["devices"][0]["room"],rid)
        a.call(p+"rooms/"+rid+"/remove",{})
        self.assertEqual(a.state()["devices"][0]["room"],"unassigned")
        a.call(self.device+"/control",dict(requestId="1",values={"power":True}))
        b.call(self.device+"/control",dict(requestId="2",values={"power":False}))
        time.sleep(.8)
        self.assertFalse(a.state()["devices"][0]["power"])
        self.assertEqual([e["result"] for e in a.state()["logs"][:2]],["成功","成功"])
        a.call(p+"permissions",dict(cells=[dict(uid=self.uid,device=self.did,before=2,level=1)]))
        again=self.service("api")
        again.call("/api/login",dict(username="bob",password="sample123"))
        self.assertEqual(again.state()["devices"][0]["level"],1)
        self.assertEqual(again.state()["houseId"],self.home)
        self.assertEqual(again.state()["devices"][0]["name"],"灯")

    def test_reload_cancels_queued_commands(self):
        self.light()
        a,p=self.a,self.path
        original=a.call(p+"package")
        q="/api/homes/"+a.call("/api/import",original)["houseId"]+"/"
        did=a.state()["devices"][0]["id"]
        a.call(q+"devices/"+did+"/control",dict(requestId="r",values={"power":True}))
        a.call(q+"reload",original)
        time.sleep(.7)
        now=a.state()
        self.assertFalse(now["devices"][0]["power"])
        self.assertNotEqual(now["devices"][0]["id"],did)
        self.assertEqual(now["logs"],[])

    def test_three_permissions(self):
        self.light()
        c=Client(self.a.url)
        c.call("/api/register",dict(username="c",password="abcdef"))
        c_id=c.call("/api/join",self.invite)["uid"]
        d=Client(self.a.url)
        d.call("/api/register",dict(username="d",password="abcdef"))
        d_id=d.call("/api/join",self.invite)["uid"]
        self.a.call(self.path+"permissions",dict(cells=[
            dict(uid=c_id,device=self.did,before=2,level=1),
            dict(uid=d_id,device=self.did,before=2,level=0)]))
        self.assertEqual(self.b.state()["devices"][0]["level"],2)
        self.assertEqual(c.state()["devices"][0]["level"],1)
        self.assertEqual(d.state()["devices"],[])
        self.a.call(self.device+"/remove",{})
        self.assertEqual(self.b.state()["logs"][0]["action"],"移出家庭")
        self.assertEqual(d.state()["logs"],[])
        old_id=self.did
        new_id=self.a.call(self.path+"devices",dict(name="客厅灯",room="whole",requestId="different"))["id"]
        self.assertNotEqual(old_id,new_id)
        self.assertEqual(self.a.state()["logs"][1]["device"],old_id)

    def test_housekeeper_visible_facts_and_read_only(self):
        self.light()
        a, b, p = self.a, self.b, self.path
        path = p+"housekeeper/"
        question = {"question": "客厅灯开着吗？"}
        b.call(path+"ask", {"question":"   "}, 422)
        b.call(path+"ask", {"question":"问"*501}, 422)
        before = b.state()
        answer = b.call(path+"ask", question)
        self.assertIn("客厅灯", answer["evidence"][0])
        self.assertEqual(answer["devices"][0]["id"], self.did)
        self.assertIn("无可见门锁", b.call(path+"ask", {"question":"出门前帮我检查一下"})["answer"])
        b.call(path+"ask", {"question":"关闭客厅灯"})
        self.assertEqual(before["logs"], b.state()["logs"])
        a.call(p+"permissions", dict(cells=[dict(uid=self.uid,device=self.did,before=2,level=0)]))
        self.assertEqual(b.call(path+"ask", question)["evidence"], [])
        self.assertNotIn(self.did, str(b.state()["departure"]))
        b.call(path+"ask", dict(question="色温呢？",focus=self.did),409)
        self.assertEqual(b.call(path+"ask", {"question":"出门前检查"})["devices"], [])
        self.assertNotIn("客厅灯", str(b.call(path+"summary")))
        self.assertIn("客厅灯", str(a.call(path+"summary")))
        b.call("/api/homes",dict(name="其他家庭"))
        b.call(path+"ask",question,409)

    def test_housekeeper_departure(self):
        self.light()
        a, p = self.a, self.path
        def ask(q):
            return a.call(p+"housekeeper/ask", {"question":q})
        door = a.call(p+"devices",dict(name="入户门",room="whole",kind="smartDoor",requestId="door"))["id"]
        self.assertIn("1 把已锁", ask("门锁好了吗？")["answer"])
        a.call(p+"devices/"+door+"/control", dict(requestId="unlock",values=dict(locked=False,open=True)))
        time.sleep(.75)
        result = ask("出门前检查")
        self.assertIn("1 把未锁", result["answer"])
        self.assertIn("1 处打开", result["answer"])
        self.assertEqual([d["id"] for d in result["devices"]], [door])
        self.sim.call("/lights/"+self.hid,dict(power=True))
        self.assertEqual(ask("哪些灯开着？")["devices"], [dict(id=self.did,status="灯具 亮着")])
        self.sim.call("/lights/"+self.hid+"/fault",dict(fault="离线"))
        self.assertEqual(ask("哪些设备离线？")["devices"][0]["id"], self.did)
        self.assertIn("待核实", ask("哪些灯开着？")["answer"])
        self.assertNotIn("亮着", ask("客厅灯开着吗？")["answer"])

    def test_keeper_member_presence_read_and_watch(self):
        self.light()
        a, b, p = self.a, self.b, self.path+"housekeeper/"
        def mark(c, state, rev, status=200):
            c.call(p+"presence", dict(state=state,revision=rev), status)
        mark(a, "离家", 0)
        mark(a, "确认无人", 1, 409)
        mark(b, "离家", 0, 409)
        mark(b, "离家", 1)
        mark(a, "确认无人", 2, 409)
        self.assertTrue(b.state()["keeper"]["confirm"])
        mark(b, "确认无人", 2)
        self.sim.call("/lights/"+self.hid, {"power":True})
        view = a.state()
        self.assertIsNotNone(view["keeper"]["watch"])
        self.assertEqual(view["keeper"]["alerts"][0]["id"], self.did)
        before = view["logs"]
        a.call(p+"read", dict(through=before[0]["id"]))
        self.assertEqual(a.state()["keeper"]["seen"], before[0]["id"])
        self.assertEqual(b.state()["keeper"]["seen"], 0)
        self.assertTrue(a.state()["keeper"]["alerts"])
        self.assertEqual(a.state()["logs"], before)
        data = dict(started=view["keeper"]["watch"]["started"],device=self.did,event=before[0]["id"],keep=True)
        a.call(p+"keep",data)
        self.assertFalse(b.state()["keeper"]["alerts"])
        self.assertEqual(b.state()["keeper"]["retained"],[self.did])
        a.call(p+"keep",dict(data,keep=False))
        self.assertTrue(b.state()["keeper"]["alerts"])
        mark(a, "在家", 2)
        self.assertIsNone(b.state()["keeper"]["watch"])
        self.assertFalse(b.state()["keeper"]["alerts"])
        mark(b, "确认无人", 2, 409)

    def test_keeper_suppression_and_exception(self):
        self.light()
        a, b, p = self.a, self.b, self.path+"housekeeper/"
        a.call(p+"presence", dict(state="离家",revision=0))
        b.call(p+"presence", dict(state="离家",revision=1))
        b.call(p+"presence", dict(state="确认无人",revision=2))
        def create(name,mode):
            rule = dict(name=name,kind="time",mode=mode,countdown=2)
            return a.call(self.path+"rules",dict(rule=rule))["id"]
        off = create("默认跳过","离家")
        on = create("允许执行","夜晚")
        b.call(p+"exception",dict(rule=off,allow=True),403)
        a.call(p+"exception",dict(rule=on,allow=True))
        time.sleep(3.2)
        view = a.state()
        self.assertEqual(view["home"]["mode"],"夜晚")
        self.assertIn("已跳过", next(r for r in view["reports"] if r["rule"]==off)["summary"])
        a.call(p+"presence", dict(state="在家",revision=2))
        time.sleep(.7)
        self.assertEqual(len(a.state()["reports"]),2)

    def test_keeper_confirmed_preferences(self):
        self.light()
        a, b, p = self.a, self.b, self.path+"housekeeper/"
        def dim(n):
            return b.call(self.device+"/control", dict(requestId=str(n),values=dict(brightness=n)))["id"]
        for value in [60,40,50]:
            eid = dim(value)
        time.sleep(.85)
        data = dict(device=self.did,event=eid)
        a.call(p+"preference", data, 409)
        b.call(p+"preference", data)
        self.assertEqual(b.state()["keeper"]["preferences"][self.did], 50)
        self.assertEqual(a.state()["keeper"]["preferences"], {})
        self.assertEqual(b.call(p+"learning")["brightness"][self.did]["value"], 50)
        self.assertEqual(a.call(p+"learning")["brightness"], {})
        self.sim.call("/lights/"+self.hid+"/fault", dict(fault="拒绝"))
        eid = dim(90)
        time.sleep(.7)
        b.call(p+"preference",dict(data,event=eid),409)
        self.assertEqual(b.state()["keeper"]["preferences"][self.did],50)
        a.call(self.path+"permissions",dict(cells=[dict(uid=self.uid,device=self.did,before=2,level=1)]))
        self.assertEqual(b.state()["keeper"]["preferences"], {})
        self.assertEqual(b.call(p+"learning")["brightness"], {})
        b.call(p+"preference",data,403)

    def test_keeper_scenes_and_plans(self):
        import sqlite3
        from contextlib import closing
        self.light()
        a, b, p = self.a, self.b, self.path+"housekeeper/"
        tv = a.call(self.path+"devices",dict(name="电视",room="whole",requestId="tv",kind="tv"))["id"]
        stamp = a.state()["clock"]["stamp"]
        with closing(sqlite3.connect(self.db)) as db, db:
            for day in (1,2,3):
                for did,values in [(self.did,dict(brightness=35)),(tv,dict(power=True))]:
                    db.execute("""INSERT INTO events(home,device,actor,action,stamp,result,payload,created)
                        VALUES(?,?,?,'模拟操作',?,'成功',?,?)""",
                        (self.home,did,"alice",stamp-86400*day,json.dumps(values),time.time()))
        suggestion = a.call(p+"learning")["scenes"][0]
        self.assertEqual(suggestion["draft"]["name"],"家庭观影")
        self.assertEqual(len(suggestion["dates"]),3)
        self.assertEqual(b.call(p+"learning")["scenes"],[])
        choice = dict(key=suggestion["key"],action="明天再看")
        b.call(p+"choices",choice,403)
        before = a.state()["logs"]
        a.call(p+"choices",choice)
        self.assertFalse(a.call(p+"learning")["scenes"])
        a.call(self.path+"rules",dict(rule=suggestion["draft"]))
        self.assertEqual(before,a.state()["logs"])
        for seconds in (600,300):
            rule = dict(name=str(seconds),kind="time",mode="夜晚",countdown=seconds)
            a.call(self.path+"rules",dict(rule=rule))
        self.assertEqual([item["name"] for item in a.state()["keeper"]["plans"]],["300","600"])
        self.assertEqual(b.state()["keeper"]["plans"],[])
