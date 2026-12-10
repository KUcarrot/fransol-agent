"""Six FranSOL categories through Jeff or TypeSafe Jev's System One API."""

from contextlib import closing
import http.client
import json
import os
from typing import Literal, cast
import unicodedata

import mask as M
import normalize as N
import tools as T


Category = Literal["review", "qsc", "manual", "recipe", "education", "NULL"]

# Keep descriptions and choice order aligned with the FranSOL Jeff adapter.
QUESTION = {
    "type": "choice",
    "instructions": (
        "질문이 요구하는 결과로 라벨 하나를 고르세요. 메뉴 위치나 화면 요청도 접근할 업무 기준으로 분류합니다. "
        "무엇을 해야 하는지에 대한 운영 지침은 매뉴얼입니다. 실제 심사 자료는 QSC, 실제 고객 반응은 리뷰, "
        "교육 시스템의 수강 기록은 교육시스템입니다. 다섯 업무 밖이면 NULL을 고르세요."
    ),
    "criteria": {
        "review": "매장리뷰 분석 · 실제 고객 후기·별점·댓글 조회와 비교, 답글 작성 여부, 리뷰 채널 연동 상태",
        "qsc": "QSC 매장점검 · 본사 매장 심사 점수·감점·보고서·개선조치 조회, 공식 점검표·심사원·일정 관리",
        "manual": "매뉴얼 · 매장 운영 절차와 기준 조회. 오픈·마감·위생·기기 세척·환불·후기 답글 대응·신입 현장 교육 절차",
        "recipe": "레시피 · 음료나 음식 제조법 조회. 메뉴별 재료·계량·샷 수·용량·추출 온도와 제조 순서",
        "education": "교육시스템 LMS · LMS 강의·동영상·수강 대상 관리, 수강 진도·미수강·이수 기록 조회",
        "NULL": "지원 범위 밖 · 급여, 전자계약, 매출, 상권, 외부 서비스, 일상 질문 등 다른 업무. 매장이나 기간만 빠진 질문은 해당 업무로 분류",
    },
}

_BOUNDARIES = {
    "qsc": "점검이라는 단어가 없어도 위생·청결·품질·서비스 점수와 점수 변화",
    "manual": "출근·퇴근 전후에 해야 할 작업, 안전사고 대응",
    "recipe": "레시피 본문 외에 메뉴 종류, 어떤 음료가 있는지와 등록 메뉴 목록도 포함",
    "review": "심사 감점 자료가 아닌 고객 불만의 건수 및 내용",
}


class ClassificationUnavailable(Exception):
    """The configured classifier could not return a supported category."""


class QuestionRejected(Exception):
    """The question cannot be passed to a classifier."""


class UnsafeQuestion(QuestionRejected):
    """The masked question still contains sensitive data."""


def provider_name():
    return os.environ.get("INTENT_PROVIDER", "none").strip().lower() or "none"


def classify(question: str, *, alternatives: tuple[Category, Category] | None = None) -> Category:
    provider = provider_name()
    if provider not in {"jeff", "jev"}:
        raise ClassificationUnavailable("INTENT_PROVIDER에 jeff 또는 jev를 설정해 주세요.")

    text = unicodedata.normalize("NFC", question.strip())
    if not text:
        raise QuestionRejected("분류할 질문을 입력해 주세요.")
    text = N.fix_typos(T.correct_recipe_request(text))
    if N.find_refusal(text) or T.private_document(text):
        raise QuestionRejected("지원 범위에 해당하는 프랜솔 질문을 입력해 주세요.")
    masked, _ = M.mask(text)
    if not M.is_safe(masked):
        raise UnsafeQuestion("가릴 수 없는 개인정보가 남아 질문을 분류할 수 없어요.")

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if provider == "jev":
        key = os.environ.get("TYPESAFE_API_KEY", "").strip()
        if not key:
            raise ClassificationUnavailable("TYPESAFE_API_KEY를 설정해 주세요.")
        headers["Authorization"] = f"Bearer {key}"
        model = os.environ.get("JEV_MODEL", "").strip() or "jev-latest"
        connection = http.client.HTTPSConnection("api.typesafe.ai", timeout=10)
    else:
        model = os.environ.get("JEFF_MODEL", "").strip() or "fransol-six"
        try:
            port = int(os.environ.get("JEFF_PORT", "8765"))
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            raise ClassificationUnavailable("JEFF_PORT를 올바른 포트 번호로 설정해 주세요.") from None
        connection = http.client.HTTPConnection("127.0.0.1", port=port, timeout=10)

    criteria = QUESTION["criteria"]
    choice = QUESTION
    if alternatives:
        criteria = {
            label: f"{criteria[label]} · {_BOUNDARIES[label]}" if label in _BOUNDARIES else criteria[label]
            for label in alternatives
        }
        choice = {**QUESTION, "criteria": criteria}
    body = json.dumps(
        {"model": model, "state": masked, "questions": {"category": choice}},
        ensure_ascii=False,
    ).encode("utf-8")
    try:
        with closing(connection):
            connection.request("POST", "/v1/systemone", body=body, headers=headers)
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ClassificationUnavailable(f"{provider} 분류 요청에 실패했어요 (HTTP {response.status}).")
                answer = json.loads(response.read())["answers"]["category"]
        category = answer["choice"]
        if answer["type"] != "choice" or not isinstance(category, str) or category not in criteria:
            raise ValueError
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        raise ClassificationUnavailable(f"{provider} 분류 결과를 받을 수 없어요.") from None
    return cast(Category, category)
