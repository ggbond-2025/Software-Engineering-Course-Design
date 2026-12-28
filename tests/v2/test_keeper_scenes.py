"""Imported, edited and model-recognized occasions use the same choice flow."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from fastapi import HTTPException
import test_phase4
import test_keeper_intent
import test_keeper_planner
import db
import keeper_scenes
import scene_usage
from rules import Rule


class Language(unittest.TestCase):
    setUp=test_keeper_intent.IntentTests.setUp
    ask=test_keeper_intent.IntentTests.ask

    def test_model_choice_is_scoped_and_cannot_execute(self):
        v=self.v
        r=Rule(kind="manual",name="蓝色时刻",usage="沐浴",
               actions=[dict(device="排风扇",values=dict(power=True))])
        item=dict(id="blue",enabled=True,name=r.name,uses=["沐浴"],rule=r.model_dump())
        v["rules"]=[item]
        menu=self.ask("我准备冲个澡了","场景/1")
        self.assertEqual([o["key"] for o in menu["sceneOptions"]],["scene:blue","devices"])
        self.assertNotIn("ticket",menu)
        with self.assertRaises(HTTPException):
            keeper_scenes.choose(dict(v,uid="another"),menu["sceneMenu"],"devices")
        self.assertIn("ticket",keeper_scenes.choose(v,menu["sceneMenu"],"devices"))
        for q in ("厨房想冲个澡","我不想冲澡","我明天想冲澡","排风扇开了吗","好黑啊","我想看场电影"):
            self.assertNotIn("sceneOptions",self.ask(q,"场景/1"),q)
        for changes in (dict(level=1),dict(issue="离线"),dict(last=dict(result="处理中"))):
            with patch.dict(v["devices"][0],changes):
                self.assertNotIn("sceneOptions",self.ask("我要沐浴","场景/1"))
        item["rule"]["kind"]="time"
        self.assertNotIn("sceneOptions",self.ask("我要沐浴","场景/1"))

    def test_model_terms_cannot_relabel_a_specific_scene(self):
        rule=Rule(name="观影",kind="manual")
        self.assertEqual(scene_usage.suggestions(rule,"看电影|放松|关灯"),["看电影"])


class Scenes(unittest.TestCase):
    service=test_phase4.NewHome.service
    setUp=test_phase4.NewHome.setUp
    wait=test_phase4.NewHome.wait
    device=test_phase4.NewHome.device
    ask=test_keeper_planner.LivePlanning.ask
    submit=test_keeper_planner.LivePlanning.submit

    def choose(self,menu,key,status=200):
        return self.a.call(self.path+"housekeeper/scene-choice",dict(menu=menu["sceneMenu"],key=key),status)

    def import_package(self):
        self.home=self.a.call("/api/import",self.pack)["houseId"]
        self.path="/api/homes/"+self.home+"/"
        return self.wait(lambda v:all(not d["issue"] for d in v["devices"]))

    def test_infer_from_import_then_edit_and_round_trip(self):
        film=next(i["rule"] for i in self.pack["rules"] if i["rule"]["name"]=="观影")
        film["name"]="周末时光"
        film.pop("usage",None)
        v=self.import_package()
        item=next(i for i in v["rules"] if i["name"]==film["name"])
        self.assertEqual(item["uses"],["观影"])
        for q in ("我想看一会儿电影","我想追剧","想窝在沙发上刷两集","我想看看电影"):
            menu=self.ask(q)
            self.assertEqual([o["key"] for o in menu["sceneOptions"]],["scene:"+item["id"],"devices"])
            self.assertNotIn("ticket",menu)
        for q in ("我在主卧看电影","我不想看电影","明天想看电影","一会儿看电影","昨天看电影","打开电视"):
            self.assertNotIn("sceneOptions",self.ask(q),q)
        draft=self.choose(menu,"devices")
        self.choose(menu,"devices",409)
        menu=self.ask("看电影")
        item["rule"]["usage"]="远程答辩、模拟面试"
        self.a.call(self.path+"rules",dict(id=item["id"],rule=item["rule"]))
        self.choose(menu,"devices",409)
        self.submit(draft,draft["selected"],409)
        self.pack=self.a.call(self.path+"package")
        self.import_package()
        self.assertNotIn("sceneOptions",self.ask("追剧"))
        self.assertIn("暂时没有匹配",self.ask("我想看电影")["answer"])
        self.assertEqual(self.ask("我要远程答辩了")["sceneOptions"][0]["name"],"周末时光")
        self.assertEqual(self.ask("准备模拟面试")["sceneOptions"][0]["name"],"周末时光")

    def test_competing_choices_and_subset(self):
        v=self.a.state()
        tv=self.device(v,"tv")
        film=next(i for i in v["rules"] if i["name"]=="观影")
        other=deepcopy(film["rule"])
        other.update(name="沙发时间",usage="追剧",mode="夜晚")
        rid=self.a.call(self.path+"rules",dict(rule=other))["id"]
        menu=self.ask("想看部电影")
        self.assertEqual([o["key"] for o in menu["sceneOptions"]],
                         ["scene:"+film["id"],"scene:"+rid,"devices:"+film["id"],"devices:"+rid])
        self.choose(menu,"devices",409)
        draft=self.choose(menu,"devices:"+rid)
        self.assertIn(tv["id"],draft["selected"])
        reply=self.submit(draft,[tv["id"]])
        self.assertEqual(len(reply["events"]),1)
        after=self.wait(lambda v:self.device(v,"tv")["power"])
        self.assertEqual(v["home"]["mode"],after["home"]["mode"])
        self.assertEqual(self.device(v,"lamp")["values"],self.device(after,"lamp")["values"])
        self.a.call(self.path+"rules/"+rid+"/toggle",{})
        menu=self.ask("我要追剧了")
        self.assertEqual(len(menu["sceneOptions"]),2)
        self.assertIn("ticket",self.ask("运行「观影」"))
        self.assertTrue(self.submit(self.choose(menu,"scene:"+film["id"]))["run"])

    def test_subset_respects_conditions(self):
        film=next(i for i in self.a.state()["rules"] if i["name"]=="观影")
        film["rule"]["conditions"]=[dict(source="home",key="mode",op="eq",value="度假")]
        self.a.call(self.path+"rules",dict(rule=film["rule"],id=film["id"]))
        draft=self.choose(self.ask("想看部电影"),"devices")
        self.submit(draft,draft["selected"],409)
        self.assertFalse(self.device(self.a.state(),"tv")["power"])

    def test_background_labels_persist_in_runtime(self):
        with patch.object(db,"PATH",self.db), patch("keeper_intent.generate",return_value="追剧|看电影|放松"):
            self.assertTrue(scene_usage.enrich_one())
        film=next(i for i in self.a.state()["rules"] if i["name"]=="观影")
        self.assertEqual(film["uses"],["观影","追剧","看电影"])
