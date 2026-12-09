import json
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server import app


LABELS = ["review", "qsc", "manual", "recipe", "education"]


class IntentEndpointTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def post(self, message):
        return self.client.post("/api/classify", json={"message": message})

    def mock_response(self, connect, *, category="education", status=200):
        connection = connect.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = status
        response.read.return_value = json.dumps({
            "answers": {"category": {"type": "choice", "choice": category}},
        }).encode("utf-8")
        return connection

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff", "JEFF_PORT": "8765", "JEFF_MODEL": "fransol"})
    @patch("intent_classifier.http.client.HTTPConnection")
    def test_jeff_requests_only_masked_question_and_returns_category(self, connect):
        connection = self.mock_response(connect)
        result = self.post("강남역점 김민수 점장 010-1234-5678 교육 이수 화면 어디야?")
        self.assertEqual(result.json(), {"category": "education"})
        self.assertEqual(result.status_code, 200)
        connect.assert_called_once_with("127.0.0.1", port=8765, timeout=10)
        request = connection.request.call_args
        self.assertEqual(request.args, ("POST", "/v1/systemone"))
        payload = json.loads(request.kwargs["body"])
        self.assertEqual(set(payload), {"model", "state", "questions"})
        self.assertEqual(payload["model"], "fransol")
        self.assertEqual(payload["state"], "[매장1] [이름1] 점장 [전화1] 교육 이수 화면 어디야?")
        self.assertEqual(list(payload["questions"]["category"]["criteria"]), LABELS)
        self.assertNotIn("Authorization", request.kwargs["headers"])
        connection.close.assert_called_once()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jev", "JEV_MODEL": "jev-1.14.0", "TYPESAFE_API_KEY": "dummy-key"})
    @patch("intent_classifier.http.client.HTTPSConnection")
    def test_jev_uses_system_one_and_recipe_normalization(self, connect):
        connection = self.mock_response(connect, category="recipe")
        self.assertEqual(self.post("콜드브루 어떠케 만들어").json(), {"category": "recipe"})
        connect.assert_called_once_with("api.typesafe.ai", timeout=10)
        request = connection.request.call_args
        self.assertEqual(request.args, ("POST", "/v1/systemone"))
        self.assertEqual(request.kwargs["headers"]["Authorization"], "Bearer dummy-key")
        payload = json.loads(request.kwargs["body"])
        self.assertEqual(payload["model"], "jev-1.14.0")
        self.assertEqual(payload["state"], "콜드브루 어떻게 만들어")
        self.assertEqual(payload["questions"]["category"]["type"], "choice")
        self.assertEqual(list(payload["questions"]["category"]["criteria"]), LABELS)

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jev", "TYPESAFE_API_KEY": "dummy-key"})
    @patch("intent_classifier.http.client.HTTPSConnection")
    def test_rejected_questions_never_reach_provider(self, connect):
        for message in ("   ", "이 계정 user@localhost 교육 상태 조회", "오늘 날씨 어때?", "원가 정책 문서 열어줘"):
            with self.subTest(message=message):
                self.assertEqual(self.post(message).status_code, 422)
        connect.assert_not_called()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jev", "TYPESAFE_API_KEY": ""})
    @patch("intent_classifier.http.client.HTTPSConnection")
    def test_missing_key_never_reaches_jev(self, connect):
        self.assertEqual(self.post("이번 달 교육 현황").status_code, 503)
        connect.assert_not_called()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "none"})
    def test_feature_is_opt_in(self):
        self.assertEqual(self.post("바닐라라떼 레시피").status_code, 503)

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff", "JEFF_PORT": "8765"})
    @patch("intent_classifier.http.client.HTTPConnection")
    def test_unsupported_provider_label_does_not_escape(self, connect):
        self.mock_response(connect, category="screen")
        self.assertEqual(self.post("리뷰 화면 어디야?").status_code, 503)

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jev", "TYPESAFE_API_KEY": "dummy-key"})
    @patch("intent_classifier.http.client.HTTPSConnection")
    def test_upstream_errors_are_reported_without_response_body(self, connect):
        self.mock_response(connect, status=429)
        rejected = self.post("리뷰 화면 어디야?")
        self.assertEqual(rejected.status_code, 503)
        self.assertIn("429", rejected.json()["detail"])
        self.assertNotIn("dummy-key", rejected.text)
        connect.return_value.request.side_effect = TimeoutError("provider details")
        timed_out = self.post("리뷰 화면 어디야?")
        self.assertEqual(timed_out.status_code, 503)
        self.assertNotIn("provider details", timed_out.text)


if __name__ == "__main__":
    unittest.main()
