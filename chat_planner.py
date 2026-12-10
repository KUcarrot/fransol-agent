"""Select chat actions while leaving registered targets and filters to the server."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

import intent_classifier as C
import llm as L
import mask as M


MENUS = {
    "review": ("review_by_shop", "review_place"),
    "qsc": ("qsc_dashboard", "qsc_matching", "qsc_module", "qsc_checklist", "qsc_plan",
            "qsc_feedback", "qsc_report", "qsc_detail"),
    "manual": ("manual",),
    "recipe": ("recipe",),
    "education": ("education", "education_status"),
}


class ActionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    category: C.Category | None
    action: Literal["open_screen", "query_data", "read_document", "compare_periods", "list_documents", "clarify"]
    missing: Literal["", "shop", "period", "document", "menu"] = ""


SCHEMA = ActionPlan.model_json_schema()
for field in SCHEMA["properties"].values():
    field.pop("default", None)


class CompoundPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    steps: list[ActionPlan] = Field(min_length=2, max_length=3)


COMPOUND_SCHEMA = CompoundPlan.model_json_schema()
COMPOUND_SCHEMA["$defs"]["ActionPlan"] = SCHEMA


SYSTEM = """프랜솔 질문의 업무와 동작을 정해 JSON 하나로 답하세요.
업무 참고값은 분류 모델의 예상입니다. 질문과 명백히 다르면 실제 category를 쓰세요.
review: 고객 후기·별점·답글·리뷰 연동. qsc: 본사 점검·심사·감점·개선조치.
manual: 매장 운영 절차·가이드·교육 자료 본문. recipe: 메뉴 제조법·재료·계량.
education: LMS 강의 등록·수강 현황. "NULL": 위 업무 밖. 업무 자체가 불명확하면 JSON null.

action:
open_screen: 메뉴 위치, 링크, 설정·등록 화면 문의. 이수율을 어디서 보는지, 점검 일정을 어디서 확인하는지도 여기에 해당합니다.
query_data: 조회·평균·랭킹·건수. '별점 낮은 매장이 어디야'는 위치 안내가 아니라 조회.
read_document: 운영 기준·방법·자료·레시피 본문. '위생 교육 자료'는 LMS 화면이 아니라 매뉴얼 본문.
compare_periods: 두 기간의 리뷰를 비교. list_documents: 매뉴얼이나 레시피 목록·신규 문서.
clarify: 업무 또는 꼭 필요한 정보가 불명확할 때. 범위 밖이면 clarify.
missing: 되묻기가 필요하면 shop, period, document, menu 중 해당하는 값만 적으세요.
대상 이름과 기간·채널·부정 등 조회 조건은 서버가 원문에서 처리하므로 생략하세요."""


class PlanningUnavailable(RuntimeError):
    """A validated action plan could not be obtained."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _complete(system, question, schema):
    try:
        provider = L.provider()
        if provider is not None:
            return provider.complete_json(system, (), question, schema=schema)
    except TimeoutError as error:
        raise PlanningUnavailable("planner_timeout") from error
    except json.JSONDecodeError as error:
        raise PlanningUnavailable("planner_invalid_json") from error
    except Exception as error:
        raise PlanningUnavailable("planner_unavailable") from error
    raise PlanningUnavailable("planner_unavailable")


def plan(question, category_hint):
    masked, _ = M.mask(question)
    if not M.is_safe(masked):
        raise PlanningUnavailable("unsafe_after_masking")
    raw = _complete(SYSTEM, f"{masked}\n업무 참고값: {category_hint}", SCHEMA)
    try:
        return ActionPlan.model_validate(raw), True
    except ValidationError as error:
        raise PlanningUnavailable("planner_invalid_json") from error


def plan_many(questions, categories):
    items = []
    for question, category in zip(questions, categories, strict=True):
        masked, _ = M.mask(question)
        if not M.is_safe(masked):
            raise PlanningUnavailable("unsafe_after_masking")
        items.append({"question": masked, "category_hint": category})
    raw = _complete(
        SYSTEM + "\n복합 질문입니다. 항목마다 위 기준으로 독립 판단해 입력 순서대로 steps에 하나씩 담으세요.",
        json.dumps(items, ensure_ascii=False), COMPOUND_SCHEMA,
    )
    try:
        steps = CompoundPlan.model_validate(raw).steps
    except ValidationError as error:
        raise PlanningUnavailable("planner_invalid_json") from error
    if len(steps) != len(questions):
        raise PlanningUnavailable("planner_invalid_json")
    return steps, True
