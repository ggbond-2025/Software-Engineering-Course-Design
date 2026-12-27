"""本地家庭问答的输出约束、离线回退及账号隔离。"""
import json
import unittest
from io import BytesIO
from unittest.mock import patch

from backend.models.validation import Problem
from backend.services import assistant_chat as chat


class LocalAssistantChatTests(unittest.TestCase):
    def response(self, content):
        return BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps(content, ensure_ascii=False)}}]},
                                  ensure_ascii=False).encode("utf-8"))

    def test_local_answer_uses_only_passed_context_and_allowed_evidence(self):
        captured = {}
        opener = type("Opener", (), {})()

        def open_local(request, timeout):
            captured.update(url=request.full_url, timeout=timeout,
                            prompt=json.loads(request.data)["messages"][1]["content"],
                            schema=json.loads(request.data)["response_format"])
            return self.response({"answer": "阅读灯目前开启。", "evidenceIds": ["d:lamp"]})

        opener.open = open_local
        evidence = [{"id": "d:lamp", "type": "device", "text": "阅读灯开启"}]
        with patch.object(chat, "build_opener", return_value=opener):
            answer, ids = chat._ask_model("阅读灯开了吗？", {"devices": ["阅读灯开启"]}, evidence)
        self.assertEqual(answer, "阅读灯目前开启。")
        self.assertEqual(ids, ["d:lamp"])
        self.assertEqual(captured["url"], chat.MODEL_URL)
        self.assertEqual(captured["timeout"], 45)
        self.assertEqual(captured["schema"]["type"], "json_schema")
        self.assertIn("阅读灯开了吗？", captured["prompt"])
        self.assertNotIn("username", captured["prompt"])

    def test_model_cannot_cite_unknown_or_duplicate_evidence(self):
        opener = type("Opener", (), {})()
        opener.open = lambda request, timeout: self.response(
            {"answer": "这是一个回答。", "evidenceIds": ["d:private"]})
        with patch.object(chat, "build_opener", return_value=opener):
            with self.assertRaises(ValueError):
                chat._ask_model("你好", {}, [{"id": "d:lamp", "text": "灯开启"}])

    def test_fallback_returns_existing_plan_evidence_and_does_not_invent(self):
        evidence = [{"id": "p:1", "type": "plan", "text": "计划：阅读场景，12月16日 20:00"}]
        answer, sources = chat._fallback("接下来有什么安排？", {"upcomingPlans": []}, evidence)
        self.assertIn("阅读场景", answer)
        self.assertEqual(sources, evidence)
        empty, sources = chat._fallback("接下来有什么安排？", {}, [])
        self.assertEqual(empty, "目前没有可见的待执行计划。")
        self.assertEqual(sources, [])

    def test_question_jobs_are_private_to_house_and_member(self):
        info = {"houseId": "home", "username": "admin"}
        with patch.object(chat, "_context", return_value=({}, [])), \
                patch.object(chat._executor, "submit"):
            created = chat.submit(None, info, "今天家里有什么动态？")
        self.assertEqual(chat.status(info, created["id"])["status"], "pending")
        with self.assertRaises(Problem):
            chat.status({"houseId": "home", "username": "member"}, created["id"])
        with self.assertRaises(Problem):
            chat.submit(None, info, " " * 501)

    def tearDown(self):
        chat.clear_jobs()


if __name__ == "__main__":
    unittest.main()
