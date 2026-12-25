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
