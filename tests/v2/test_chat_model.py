import json
import sys
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
from starlette.requests import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"backend-v2"))
import accounts
import keeper_models as models
import keeper_intent
import housekeeper


class ChatModel(unittest.TestCase):
    def setUp(self):
        self.request = Request({"type":"http","headers":[(b"cookie",f"{accounts.COOKIE}=demo".encode())]})
        self.addCleanup(models.forget, "demo")
        self.enterContext(patch.object(models,"access"))
        db = self.enterContext(patch.object(models,"transaction"))
        db.return_value.__enter__.return_value.one.return_value = {"expires":9999999999}
        self.opener = self.enterContext(patch.object(models,"build_opener")).return_value
        self.config = models.Settings(provider="OpenAI",key="sample-key")

    def respond(self,text):
        self.opener.open.return_value = BytesIO(json.dumps({"choices":[{"message":{"content":text}}]}).encode())

    def test_isolation_and_fallback(self):
        self.respond("OK")
        result = models.configure(self.request,"a",self.config)
        self.assertNotIn("sample-key",json.dumps(result))
        req = self.opener.open.call_args.args[0]
        self.assertEqual(req.get_header("Authorization"),"Bearer sample-key")
        self.assertNotIn(b"sample-key",req.data)
        self.assertIsNone(models.get_profile(self.request,"b"))
        self.assertIsNone(models.get_profile(Request({"type":"http","headers":[]}),"a"))
        self.opener.open.side_effect = TimeoutError
        with self.assertRaises(HTTPException):
            models.configure(self.request,"a",models.Settings(provider="Ollama"))
        self.assertEqual(models.get_profile(self.request,"a").provider,"OpenAI")
        models.configure(self.request,"a",models.Settings(provider="default"))
        self.assertIsNone(models.get_profile(self.request,"a"))

    def test_intent_and_logout(self):
        self.respond("OK")
        models.configure(self.request,"a",self.config)
        self.respond("状态/天气")
        with patch.object(housekeeper,"current",return_value={"uid":"u","role":"member","devices":[],"rules":[]}), patch.object(housekeeper,"respond",return_value={}) as answer:
            result=housekeeper.ask(self.request,"a",housekeeper.Question(question="今天天气怎么样？"))
            self.assertEqual(answer.call_args.kwargs["intent"].intent,"状态")
        self.assertEqual(result["provider"],"OpenAI")
        self.assertIsNone(models.active.get())
        self.assertNotIn("grammar",json.loads(self.opener.open.call_args.args[0].data))
        models.forget("demo")
        self.assertIsNone(models.get_profile(self.request,"a"))
