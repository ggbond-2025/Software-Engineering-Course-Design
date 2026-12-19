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
        self.addCleanup(tmp.cleanup)
        self.db = tmp.name + "/test.sqlite"
        self.a = self.service("api")
        self.b = Client(self.a.url)
        for user, name in [(self.a,"alice"),(self.b,"bob")]:
            user.call("/api/register",dict(username=name,password="sample123"))
        self.home = self.a.call("/api/homes",dict(name="家"))["houseId"]
        self.path = "/api/homes/"+self.home+"/"
        self.invite = self.a.call(self.path+"invite",{})
        self.uid = self.b.call("/api/join", self.invite)["uid"]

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
        self.hid = self.sim.call("/world")["lights"][0]["id"]

    def test_device(self):
        self.light()
        a,b,p = self.a,self.b,self.path
        a.call(p+"devices",dict(name="台灯",room="unassigned",requestId="b"))
        self.assertEqual(len(self.sim.call("/world")["gates"]),1)
        cmd = dict(requestId="c",values=dict(power=True,brightness=56,temperature=4200))
        send = self.device+"/control"
        first = b.call(send,cmd)
        self.assertEqual(first["id"], b.call(send,cmd)["id"])
        time.sleep(.65)
        self.assertEqual(a.state()["devices"][0]["brightness"],56)
        self.assertTrue(self.sim.call("/world")["lights"][0]["power"])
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
        self.a.call(self.path+"pair",dict(code=sim.call("/world")["gates"][0]["code"]))
        data=dict(name="灯",room="whole",hardware=hid,requestId="test")
        self.a.call(self.path+"devices", data)
        self.a.call(self.path+"devices", dict(data,requestId="again"),409)
        sim.call(path,dict(online=False))
        self.assertEqual(self.a.state()["devices"][0]["issue"],"网关离线")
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
