import unittest
import test_live


class FloorAPI(unittest.TestCase):
    service = test_live.Live.service
    setUp = test_live.Live.setUp

    def test_access_references_and_reload(self):
        a,b,p=self.a,self.b,self.path
        self.sim=self.service("simulator")
        def add(kind):
            return a.call(p+"devices",dict(name=kind,kind=kind,room="whole",requestId=kind))["id"]
        tv,camera=add("tv"),add("camera")
        plan=dict(walls=[dict(id="wall",a=[0,0],b=[3000,0])],openings=[],items=[
            dict(id="a",x=1500,y=1000,w=1400,h=300,z=820,device=tv,kind="tv"),
            dict(id="b",x=1500,y=0,w=300,h=300,z=250,parent="wall",device=camera,kind="camera")])
        payload=dict(revision="",plan=plan)
        b.call(p+"plan",payload,403)
        self.assertTrue(a.call(p+"plan",payload)["revision"])
        a.call(p+"plan",payload,409)
        a.call(p+"permissions",dict(cells=[dict(uid=self.uid,device=tv,before=2,level=0)]))
        seen=b.state()["plan"]["items"]
        self.assertEqual(len(seen),1)
        self.assertTrue(seen[0]["masked"])
        self.assertIsNone(seen[0]["device"])
        package=a.call(p+"package")
        self.assertEqual(package["version"],3)
        a.call(p+"edit",dict(name="测试",layout=False))
        self.assertNotIn("plan",a.state())
        a.call(p+"edit",dict(name="测试",layout=True))
        a.call(p+"devices/"+tv+"/remove",{})
        self.assertEqual(len(a.state()["plan"]["items"]),1)
        a.call("/api/import",package)
        v=a.state()
        self.assertEqual({i["device"] for i in v["plan"]["items"]},{d["id"] for d in v["devices"]})
        self.assertNotIn(tv,str(v["plan"]))
        a.call("/api/homes/"+v["houseId"]+"/plan",dict(revision=v["planRevision"],plan=plan),400)

    def test_furniture_room_roundtrip(self):
        p=self.path
        rid=self.a.call(p+"rooms",dict(name="茶室",kind="客厅"))["id"]
        item=dict(id="s",kind="sofa",name="茶室沙发",room=rid,note="皮质",status="待维修",
                  x=3000,y=1000,w=2000,h=800,z=800)
        plan=dict(walls=[],openings=[],items=[item])
        self.a.call(p+"plan/preview",plan,400)
        self.a.call(p+"plan",dict(revision="",plan=plan))
        home=self.a.call("/api/import",self.a.call(p+"package"))["houseId"]
        v=self.a.state()
        saved=v["plan"]["items"][0]
        self.assertNotEqual(saved["room"],rid)
        self.assertEqual(saved["room"],v["rooms"][0]["id"])
        self.assertEqual(saved["note"],"皮质")
        self.a.call("/api/homes/"+home+"/rooms/"+saved["room"]+"/remove",{})
        after=self.a.state()
        self.assertNotEqual(after["planRevision"],v["planRevision"])
        self.assertIsNone(after["plan"]["items"][0]["room"])
        self.assertEqual(after["plan"]["items"][0]["status"],"待维修")

    def test_geometry(self):
        p=self.path+"plan/preview"
        wall=dict(id="w",a=[0,0],b=[3000,3000])
        opening=dict(id="o",wall="w",kind="single",width=900,t=1000)
        sofa=dict(id="s",kind="sofa",x=3000,y=1000,w=2000,h=800,z=800,r=45)
        def verify(walls,openings,items,status=400):
            self.a.call(p,dict(walls=walls,openings=openings,items=items),status)
        verify([wall],[opening],[sofa],200)
        verify([wall],[opening],[dict(sofa,x=1000)])
        verify([wall],[opening,dict(opening,id="o2",t=1500)],[])
        verify([wall,dict(wall,id="w2",b=[2000,2000])],[],[])
        verify([],[],[sofa,dict(sofa,id="s2",r=90)])
        verify([],[],[dict(sofa,parent="s")])

    def test_demo_remap_and_authorization(self):
        a,b=self.a,self.b
        home=a.call("/api/demo/phase5",{})["houseId"]
        prefix="/api/homes/"+home+"/"
        b.call("/api/join",a.call(prefix+"invite",{}))
        admin,member=a.state(),b.state()
        self.assertEqual(len(admin["plan"]["items"]),70)
        self.assertEqual(len([i for i in admin["plan"]["items"] if i["device"]]),25)
        self.assertTrue(all(i["kind"] not in ("people","camera") for i in member["plan"]["items"]))
        package=a.call(prefix+"package")
        self.assertEqual(len(package["rules"]),9)
        damaged=a.call(prefix+"package")
        next(i for i in damaged["plan"]["items"] if i["device"])["device"]="other-home"
        a.call(prefix+"reload",damaged,400)
        self.assertEqual(a.state()["planRevision"],admin["planRevision"])
        a.call(prefix+"reload",package)
        after=a.state()
        devices={d["id"] for d in after["devices"]}
        self.assertFalse(devices & {d["id"] for d in admin["devices"]})
        self.assertEqual(devices,{i["device"] for i in after["plan"]["items"] if i["device"]})
        for entry in after["rules"]:
            for action in entry["rule"]["actions"]:
                self.assertIn(action["device"],devices)

    def test_attachment_constraints(self):
        p=self.path+"plan/preview"
        desk=dict(kind="desk",id="desk",x=2000,y=2200,w=1600,h=800,z=750,r=45)
        top=dict(kind="monitor",id="screen",parent="desk",x=2000,y=2200,w=500,h=200,z=450,r=45)
        for obj,status in [(top,200),(dict(top,parent="absent"),400),(dict(top,x=3300),400)]:
            self.a.call(p,dict(walls=[],openings=[],items=[desk,obj]),status)
        wall=dict(id="w",a=[0,0],b=[4500,0])
        hole=dict(id="o",wall="w",kind="window",width=1600,t=1500)
        art=dict(kind="picture",id="pic",x=1500,y=0,w=600,h=100,z=450,parent="w")
        self.a.call(p,dict(walls=[wall],openings=[hole],items=[art]),400)
        self.a.call(p,dict(walls=[wall],openings=[hole],items=[dict(art,x=3500)]))
