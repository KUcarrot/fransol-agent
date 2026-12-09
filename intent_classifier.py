"""Five FranSOL categories through Jeff or TypeSafe Jev's System One API."""

from contextlib import closing
import http.client
import json
import os
from typing import Literal, cast
import unicodedata

import mask as M
import normalize as N
import tools as T


Category = Literal["review", "qsc", "manual", "recipe", "education"]

# Keep descriptions and choice order aligned with the FranSOL Jeff adapter.
QUESTION = {
    "type": "choice",
    "instructions": (
        "질문이 요구하는 결과로 라벨 하나를 고르세요. 메뉴 위치나 화면 요청도 접근할 업무 기준으로 분류합니다. "
        "무엇을 해야 하는지에 대한 운영 지침은 매뉴얼입니다. 실제 심사 자료는 QSC, 실제 고객 반응은 리뷰, "
        "교육 시스템의 수강 기록은 교육시스템입니다."
    ),
    "criteria": {
        "review": "매장리뷰 분석 · 실제 고객 후기·별점·댓글 조회와 비교, 답글 작성 여부, 리뷰 채널 연동 상태",
        "qsc": "QSC 매장점검 · 본사 매장 심사 점수·감점·보고서·개선조치 조회, 공식 점검표·심사원·일정 관리",
        "manual": "매뉴얼 · 매장 운영 절차와 기준 조회. 오픈·마감·위생·기기 세척·환불·후기 답글 대응·신입 현장 교육 절차",
        "recipe": "레시피 · 음료나 음식 제조법 조회. 메뉴별 재료·계량·샷 수·용량·추출 온도와 제조 순서",
        "education": "교육시스템 LMS · LMS 강의·동영상·수강 대상 관리, 수강 진도·미수강·이수 기록 조회",
    },
}


class ClassificationUnavailable(Exception):
    """The configured classifier could not return a supported category."""


class QuestionRejected(Exception):
    """The question cannot be passed to a classifier."""


def provider_name():
    return os.environ.get("INTENT_PROVIDER", "none").strip().lower() or "none"


def classify(question: str) -> Category:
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
        raise QuestionRejected("가릴 수 없는 개인정보가 남아 질문을 분류할 수 없어요.")

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if provider == "jev":
        key = os.environ.get("TYPESAFE_API_KEY", "").strip()
        if not key:
            raise ClassificationUnavailable("TYPESAFE_API_KEY를 설정해 주세요.")
        headers["Authorization"] = f"Bearer {key}"
        model = os.environ.get("JEV_MODEL", "").strip() or "jev-latest"
        connection = http.client.HTTPSConnection("api.typesafe.ai", timeout=10)
    else:
        model = os.environ.get("JEFF_MODEL", "").strip() or "fransol"
        try:
            port = int(os.environ.get("JEFF_PORT", "8765"))
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            raise ClassificationUnavailable("JEFF_PORT를 올바른 포트 번호로 설정해 주세요.") from None
        connection = http.client.HTTPConnection("127.0.0.1", port=port, timeout=10)

    body = json.dumps(
        {"model": model, "state": masked, "questions": {"category": QUESTION}},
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
        if answer["type"] != "choice" or not isinstance(category, str) or category not in QUESTION["criteria"]:
            raise ValueError
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        raise ClassificationUnavailable(f"{provider} 분류 결과를 받을 수 없어요.") from None
    return cast(Category, category)
