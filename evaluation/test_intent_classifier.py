import json
import os
import unittest
from types import SimpleNamespace
from urllib.error import URLError
from unittest.mock import patch

import chat_planner as P
import intent_classifier as C
from llm import ClaudeProvider, OllamaProvider
from chat_planner import ActionPlan
from server import ChatIn, chat


LABELS = ["review", "qsc", "manual", "recipe", "education", "NULL"]


class IntentClassifierTest(unittest.TestCase):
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
        result = C.classify("강남역점 김민수 점장 010-1234-5678 교육 이수 화면 어디야?")
        self.assertEqual(result, "education")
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
        self.assertEqual(C.classify("콜드브루 어떠케 만들어"), "recipe")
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
                with self.assertRaises(C.QuestionRejected):
                    C.classify(message)
        connect.assert_not_called()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jev", "TYPESAFE_API_KEY": ""})
    @patch("intent_classifier.http.client.HTTPSConnection")
    def test_missing_key_never_reaches_jev(self, connect):
        with self.assertRaises(C.ClassificationUnavailable):
            C.classify("이번 달 교육 현황")
        connect.assert_not_called()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "none"})
    def test_feature_is_opt_in(self):
        with self.assertRaises(C.ClassificationUnavailable):
            C.classify("바닐라라떼 레시피")

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff", "JEFF_PORT": "8765"})
    @patch("intent_classifier.http.client.HTTPConnection")
    def test_unsupported_provider_label_does_not_escape(self, connect):
        self.mock_response(connect, category="screen")
        with self.assertRaises(C.ClassificationUnavailable):
            C.classify("리뷰 화면 어디야?")

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jev", "TYPESAFE_API_KEY": "dummy-key"})
    @patch("intent_classifier.http.client.HTTPSConnection")
    def test_upstream_errors_are_reported_without_response_body(self, connect):
        self.mock_response(connect, status=429)
        with self.assertRaisesRegex(C.ClassificationUnavailable, "429") as rejected:
            C.classify("리뷰 화면 어디야?")
        self.assertNotIn("dummy-key", str(rejected.exception))
        connect.return_value.request.side_effect = TimeoutError("provider details")
        with self.assertRaises(C.ClassificationUnavailable) as timed_out:
            C.classify("리뷰 화면 어디야?")
        self.assertNotIn("provider details", str(timed_out.exception))

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("agent._sroberta_intent", side_effect=AssertionError("legacy classification called"))
    @patch("intent_classifier.classify", return_value="review")
    @patch("chat_planner.plan")
    def test_same_category_can_choose_screen_or_query(self, plan, _classify, _legacy_classify):
        plan.return_value = (ActionPlan(category="review", action="open_screen"), True)
        result = chat(ChatIn(message="리뷰 어디서 봐?"))
        self.assertIn("지점별 리뷰현황 화면", result["answer"].replace("**", ""))
        self.assertEqual(result["classification"], {"provider": "jeff", "category": "review"})
        plan.return_value = (ActionPlan(category="review", action="query_data"), True)
        result = chat(ChatIn(message="홍대점 어제 카카오에 올라온 부정 리뷰 몇 건이야?"))
        for fragment in ("어제(", "부정 리뷰만", "카카오맵만", "홍대점"):
            self.assertIn(fragment, result["answer"])
        self.assertEqual(result["intent"], "review (query_data)")

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="review")
    @patch("chat_planner.plan", return_value=(ActionPlan(category="review", action="compare_periods"), True))
    def test_period_compare_preserves_platform_sentiment_and_direction(self, _plan, _classify):
        result = chat(ChatIn(message="이번 주랑 지난주 네이버 부정 리뷰가 늘어난 매장만 보여줘."))
        self.assertIn("부정 리뷰 수가 늘어난 매장", result["answer"])
        self.assertIn("platform=%EB%84%A4%EC%9D%B4%EB%B2%84", result["answer"])
        self.assertIn("sentiment=%EB%B6%80%EC%A0%95", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("agent._execute_plan", side_effect=AssertionError("unexpected execution"))
    @patch("intent_classifier.classify")
    @patch("chat_planner.plan")
    def test_mismatch_and_null_do_not_execute(self, plan, classify, _execute):
        message = "전자계약 문서 발송 화면 어디야?"
        for jeff, llm, expected in (
            ("education", "NULL", "- (category mismatch)"),
            ("NULL", "education", "- (category mismatch)"),
            ("NULL", "NULL", "NULL (registered screen)"),
        ):
            with self.subTest(jeff=jeff, llm=llm):
                classify.return_value = jeff
                plan.return_value = (ActionPlan(category=llm, action="clarify"), True)
                self.assertEqual(chat(ChatIn(message=message))["intent"], expected)
        self.assertEqual(plan.call_count, 3)
        plan.assert_called_with(message, "NULL")

        self.assertEqual(chat(ChatIn(message="이동 시간 계산해 줘"))["intent"], "NULL (out of scope)")

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="education")
    @patch("chat_planner.plan")
    def test_plan_cannot_select_a_menu_in_another_category(self, plan, _classify):
        plan.return_value = (ActionPlan(category="education", action="open_screen"), True)
        result = chat(ChatIn(message="교육 이수율 어디서 봐?"))
        self.assertIn("/education/status", result["answer"])
        self.assertNotIn("/review-analysis", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("llm.understand", side_effect=AssertionError("fallback called the LLM"))
    @patch("intent_classifier.classify", side_effect=C.ClassificationUnavailable)
    @patch("chat_planner.plan")
    def test_classifier_error_falls_back_to_legacy(self, plan, _classify, understand):
        result = chat(ChatIn(message="아이스 아메리카노 레시피 알려줘"))
        self.assertEqual(result["routing"], "legacy")
        self.assertEqual(result["fallback_reason"], "classifier_unavailable")
        self.assertIn("에스프레소 2샷", result["answer"])
        self.assertNotIn("classification", result)
        plan.assert_not_called()
        understand.assert_not_called()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="recipe")
    @patch("chat_planner.L.provider")
    def test_llm_outage_falls_back_and_next_chat_recovers(self, provider, _classify):
        complete = provider.return_value.complete_json
        complete.side_effect = [ConnectionError, {"category": "recipe", "action": "read_document"}]
        body = ChatIn(message="아이스 아메리카노 레시피 알려줘")

        failed = chat(body)
        self.assertEqual(failed["routing"], "legacy")
        self.assertEqual(failed["fallback_reason"], "planner_unavailable")
        self.assertIn("에스프레소 2샷", failed["answer"])
        self.assertNotIn("classification", failed)

        recovered = chat(body)
        self.assertEqual(recovered["routing"], "jeff")
        self.assertEqual(recovered["classification"]["category"], "recipe")
        self.assertIn("에스프레소 2샷", recovered["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", side_effect=["review", "manual"])
    @patch("chat_planner.L.provider", return_value=None)
    def test_compound_llm_outage_falls_back_with_original_question(self, _provider, _classify):
        result = chat(ChatIn(message="청결 불만 많은 매장 알려주고 위생 매뉴얼도 같이 보여줘"))
        self.assertEqual(result["routing"], "legacy")
        self.assertEqual(result["fallback_reason"], "planner_unavailable")
        self.assertIn("청결 관련", result["answer"])
        self.assertIn("위생 관리 매뉴얼", result["answer"])

    @patch("chat_planner.L.provider")
    def test_planner_masks_shop_and_provides_category_hint(self, provider):
        complete = provider.return_value.complete_json
        complete.return_value = {"category": "review", "action": "query_data"}
        plan, sent = P.plan("홍대점 어제 리뷰 보여줘", "review")
        self.assertTrue(sent)
        self.assertEqual(plan.action, "query_data")
        self.assertEqual(complete.call_args.args[2], "[매장1] 어제 리뷰 보여줘\n업무 참고값: review")
        self.assertEqual(complete.call_args.kwargs["schema"], P.SCHEMA)

        complete.return_value["target"] = "/unregistered"
        with self.assertRaisesRegex(P.PlanningUnavailable, "planner_invalid_json"):
            P.plan("홍대점 어제 리뷰 보여줘", "review")

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="recipe")
    @patch("chat_planner.L.provider")
    def test_unusable_planner_output_falls_back(self, provider, _classify):
        complete = provider.return_value.complete_json
        body = ChatIn(message="아이스 아메리카노 레시피 알려줘")
        for output in (json.JSONDecodeError("invalid", "{", 1), {"category": "recipe", "action": "invalid"}):
            with self.subTest(output=output):
                complete.side_effect = [output]
                result = chat(body)
                self.assertEqual(result["fallback_reason"], "planner_invalid_json")
                self.assertIn("에스프레소 2샷", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.http.client.HTTPConnection")
    @patch("chat_planner.L.provider")
    def test_unsafe_masking_falls_back_without_model_call(self, provider, connect):
        body = ChatIn(message="아이스 아메리카노 레시피 알려줘 user@localhost")
        result = chat(body)
        self.assertEqual(result["routing"], "legacy")
        self.assertEqual(result["fallback_reason"], "unsafe_after_masking")
        connect.assert_not_called()
        provider.assert_not_called()
        with patch("intent_classifier.classify", return_value="recipe"):
            result = chat(body)
            self.assertEqual(result["fallback_reason"], "unsafe_after_masking")
        provider.assert_not_called()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="recipe")
    @patch("llm.urllib.request.urlopen")
    def test_ollama_timeout_falls_back_without_retry(self, open_url, _classify):
        with patch.dict(os.environ):
            os.environ.pop("LLM_TIMEOUT", None)
            ollama = OllamaProvider()
        body = ChatIn(message="아이스 아메리카노 레시피 알려줘")
        for error in (TimeoutError(), URLError(TimeoutError())):
            with self.subTest(error=error), patch("chat_planner.L.provider", return_value=ollama):
                open_url.reset_mock()
                open_url.side_effect = error
                result = chat(body)
                self.assertEqual(result["fallback_reason"], "planner_timeout")
                self.assertIn("에스프레소 2샷", result["answer"])
                open_url.assert_called_once()
                self.assertEqual(open_url.call_args.kwargs["timeout"], 30)

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="manual")
    @patch("chat_planner.plan")
    def test_clarification_choice_stays_attached_to_original_question(self, plan, classify):
        plan.return_value = (ActionPlan(category="manual", action="read_document"), True)
        result = chat(ChatIn(message="매뉴얼이요", history=[
            {"role": "user", "content": "위생 교육 자료"},
            {"role": "assistant", "content": "어떤 작업을 원하시는지 조금 더 알려 주세요. **LMS 교육**와 **매뉴얼** 중 어느 쪽을 찾으시나요?"},
        ]))
        expected = "위생 교육 자료\n사용자가 선택한 업무: 매뉴얼"
        classify.assert_called_once_with(expected)
        plan.assert_called_once_with(expected, "manual")
        self.assertIn("위생 관리 매뉴얼", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="education")
    @patch("chat_planner.plan")
    def test_explicit_education_navigation_uses_registered_screen(self, plan, _classify):
        for action in ("query_data", "read_document"):
            with self.subTest(action=action):
                plan.return_value = (ActionPlan(category="education", action=action), True)
                result = chat(ChatIn(message="교육 이수율 확인하는 방법"))
                self.assertEqual(result["intent"], "education (open_screen)")
                self.assertIn("/education/status", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify")
    @patch("chat_planner.plan")
    def test_pointer_rebuilds_only_registered_links_in_current_brand(self, plan, classify):
        result = chat(ChatIn(message="그거 어디서 봐?", history=[
            {"role": "user", "content": "리뷰 보여줘"},
            {"role": "assistant", "content": "[리뷰](/brand/298/review-analysis?unknown=foo)\n"
             "[가짜](/brand/999/review-analysis)\n[임의](/brand/298/admin)"},
        ]))
        self.assertEqual(result["intent"], "- (previous answer link)")
        self.assertIn("/brand/298/review-analysis)", result["answer"])
        for untrusted in ("999", "unknown=", "/admin"):
            self.assertNotIn(untrusted, result["answer"])
        self.assertEqual(chat(ChatIn(message="그거 어디서 봐?"))["intent"], "- (clarify pointer)")
        classify.assert_not_called()
        plan.assert_not_called()

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify")
    @patch("chat_planner.plan_many")
    def test_compound_agreement_executes_both_parts_and_batches_planning(self, plan, classify):
        question = "청결 불만 많은 매장 알려주고 위생 매뉴얼도 같이 보여줘"
        classify.side_effect = ["review", "manual"] * 2
        plan.return_value = ([
            ActionPlan(category="review", action="query_data"),
            ActionPlan(category="manual", action="read_document"),
        ], True)
        result = chat(ChatIn(message=question))
        self.assertEqual(result["intent"], "multi (planned)")
        self.assertIn("청결 관련", result["answer"])
        self.assertIn("위생 관리 매뉴얼", result["answer"])
        plan.assert_called_once()
        self.assertEqual([item["category"] for item in result["classifications"]], ["review", "manual"])

        plan.return_value[0][1] = ActionPlan(category="education", action="open_screen")
        with patch("agent._execute_plan", side_effect=AssertionError("unexpected execution")):
            self.assertEqual(chat(ChatIn(message=question))["intent"], "- (compound clarify)")

    @patch("chat_planner.L.provider")
    def test_compound_plan_masks_every_clause_before_one_llm_call(self, provider):
        complete = provider.return_value.complete_json
        complete.return_value = {"steps": [
            {"category": "review", "action": "query_data"},
            {"category": "manual", "action": "read_document"},
        ]}
        plans, sent = P.plan_many(["홍대점 리뷰 보여줘", "위생 매뉴얼 보여줘"], ["review", "manual"])
        self.assertTrue(sent)
        self.assertEqual([plan.action for plan in plans], ["query_data", "read_document"])
        complete.assert_called_once()
        self.assertIn("[매장1]", complete.call_args.args[2])
        self.assertNotIn("홍대점", complete.call_args.args[2])

    @patch("anthropic.Anthropic")
    def test_claude_compound_wire_schema_preserves_server_validation(self, client):
        claude = ClaudeProvider()
        send = client.return_value.beta.messages.create
        questions = ["홍대점 리뷰 보여줘", "위생 매뉴얼 보여줘"]
        categories = ["review", "manual"]
        steps = [
            {"category": "review", "action": "query_data"},
            {"category": "manual", "action": "read_document"},
        ]
        content = SimpleNamespace(type="text", text=json.dumps({"steps": steps}))
        send.return_value = SimpleNamespace(stop_reason="end_turn", content=[content])

        with patch("chat_planner.L.provider", return_value=claude):
            plans, sent = P.plan_many(questions, categories)
            self.assertTrue(sent)
            self.assertEqual([plan.category for plan in plans], categories)
            wire_steps = send.call_args.kwargs["output_config"]["format"]["schema"][
                "properties"
            ]["steps"]
            self.assertNotIn("minItems", wire_steps)
            self.assertNotIn("maxItems", wire_steps)
            self.assertEqual(P.COMPOUND_SCHEMA["properties"]["steps"]["minItems"], 2)
            self.assertEqual(P.COMPOUND_SCHEMA["properties"]["steps"]["maxItems"], 3)
            for wrong_steps in (steps[:1], [*steps, steps[0]], steps * 2):
                with self.subTest(count=len(wrong_steps)):
                    content.text = json.dumps({"steps": wrong_steps})
                    with self.assertRaisesRegex(P.PlanningUnavailable, "planner_invalid_json"):
                        P.plan_many(questions, categories)

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="manual")
    @patch("chat_planner.plan", return_value=(ActionPlan(category="manual", action="open_screen"), True))
    def test_exact_document_corrects_screen_action_but_explicit_navigation_does_not(self, _plan, _classify):
        for name in ("오픈 체크리스트", "마감 체크리스트"):
            result = chat(ChatIn(message=name))
            self.assertEqual(result["intent"], "manual (read_document)")
            self.assertIn(name, result["answer"])
        result = chat(ChatIn(message="오픈 체크리스트 화면 어디야?"))
        self.assertNotEqual(result["intent"], "manual (read_document)")

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="recipe")
    @patch("chat_planner.plan", return_value=(ActionPlan(category="recipe", action="read_document"), True))
    def test_recipe_question_suffix_preserves_the_registered_title(self, _plan, _classify):
        result = chat(ChatIn(message="아이스 아메리카노 레시피 뭐야"))
        self.assertIn("**아이스 아메리카노**", result["answer"])
        self.assertIn("에스프레소 2샷", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify")
    @patch("chat_planner.plan")
    def test_existing_queries_recover_from_incompatible_actions(self, plan, classify):
        cases = (
            ("review", "compare_periods", "강남역점이랑 홍대입구점 리뷰 비교해줘", "강남역점, 홍대입구점"),
            ("qsc", "compare_periods", "강남역점이랑 성수점 QSC 비교", "강남역점 vs 성수점"),
            ("qsc", "query_data", "올해 들어 점검 몇 번 했어?", "**24건**"),
            ("recipe", "query_data", "망고 들어간 음료", "망고 스무디"),
            ("recipe", "query_data", "이번 달 새로 올라온 레시피 뭐야?", "새로 등록된 레시피"),
        )
        for category, action, question, expected in cases:
            with self.subTest(question=question):
                classify.return_value = category
                plan.return_value = (ActionPlan(category=category, action=action), True)
                self.assertIn(expected, chat(ChatIn(message=question))["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="education")
    @patch("chat_planner.plan", return_value=(ActionPlan(category="education", action="query_data"), True))
    def test_education_completion_question_points_to_verified_status_screen(self, _plan, _classify):
        result = chat(ChatIn(message="알바생 교육 다 들었는지 확인하고 싶어"))
        self.assertEqual(result["intent"], "education (open_screen)")
        self.assertIn("/education/status", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", return_value="NULL")
    @patch("chat_planner.plan", return_value=(ActionPlan(category="NULL", action="clarify"), True))
    def test_outside_category_can_explain_registered_menu_permissions(self, _plan, _classify):
        result = chat(ChatIn(message="직원 월급 어디서 줘?", role="staff"))
        self.assertEqual(result["intent"], "NULL (registered screen)")
        self.assertIn("볼 수 없어요", result["answer"])
        self.assertNotIn("](/", result["answer"])

    @patch.dict(os.environ, {"INTENT_PROVIDER": "jeff"})
    @patch("server.QUESTION_LOG", "off")
    @patch("intent_classifier.classify", side_effect=["review", "qsc"])
    @patch("chat_planner.plan", return_value=(ActionPlan(category="qsc", action="query_data"), True))
    def test_qsc_evidence_requests_second_jeff_decision(self, plan, classify):
        question = "청결 점수가 오른 지점을 알려줘"
        result = chat(ChatIn(message=question))
        classify.assert_called_with(question, alternatives=("qsc", "review"))
        plan.assert_called_once_with(question, "qsc")
        self.assertIn("청결(C) 점수", result["answer"])


if __name__ == "__main__":
    unittest.main()
