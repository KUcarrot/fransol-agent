"""공통 정규화 모듈.

기능별(agent.py, tools.py)로 흩어져 있던 동의어·별칭·거절·기간 처리를 한 곳에 모은다.
근거: 테스트셋 v0.5 + 이예림 synonyms-v0.1.md (PR #4·#5·#6 머지 후 결과 기준).

- 단어 동의어: 리뷰 표현, 별점 필터, 기간 표현 등 질문 문장을 표준 단어로 바꾼다.
- 범위 밖(거절): 삭제·숨김·연락처·예측 같은 요청은 조회 대신 안내 문구를 반환한다.
- 원칙: 모르는 매장·기간은 말없이 다른 값으로 바꾸지 않고 안내한다(synonyms 규칙 3).
"""

import re

# ---------------- 리뷰 표현 (agent.py _intent에서 이동·확장) ----------------
# 표준 단어 → 사용자 표현들. "표준 단어가 문장에 있으면 ~로 본다"로 쓴다.
REVIEW_SYNONYMS = {
    "리뷰": ("리뷰", "평판", "후기", "악플", "반응", "리뷰들"),
    "부정": ("부정", "별로", "안 좋", "안좋", "화났", "불만", "나쁜", "싫어한"),
    "긍정": ("긍정", "칭찬", "좋은", "만족한", "잘했"),
    "1점": ("별 하나", "별한개", "1점"),
}

# 리뷰 조회 '직접 신호'만 intent 판단에 쓴다. 부정·긍정 단어(나쁜, 좋은 등)는
# '위생 점수 나쁜 매장'(QSC 질문)까지 리뷰로 오는 것을 막기 위해 신호에서 제외 —
# 필터는 has_filter가 '리뷰/후기' 같은 신호와 함께 있을 때만 적용한다.
# 직접 신호 + 리뷰 맥락에서만 나오는 표현(화났, 불만, 칭찬 등).
# '나쁜', '좋은' 같은 일반 형용사는 제외: '위생 점수 나쁜 매장'(QSC 질문)까지 리뷰로 오는 것 방지.
REVIEW_SIGNAL_WORDS = ("리뷰", "평판", "후기", "악플", "별점", "평점", "반응",
                       "화났", "불만", "칭찬", "악플", "별하나", "별 하나", "싫어한", "만족")
REVIEW_WORDS = REVIEW_SIGNAL_WORDS

# ---------------- 기간 표현 (tools.py resolve_date_range에서 이동) ----------------
# 지원하는 기간 표현과, 지원하지만 사용자가 다르게 쓰는 말을 같은 표에 둔다.
PERIOD_PATTERNS = [
    (r"그제|그저께", ("그제",)),
    (r"어제", ("어제",)),
    (r"오늘", ("오늘",)),
    (r"지난주|저번주", ("지난주",)),
    (r"이번주", ("이번 주",)),
    (r"지난달|저번달", ("지난달",)),
    (r"이번달", ("이번 달",)),
    (r"한달|30일", ("최근 30일",)),
    (r"3개월|세달|석달", ("최근 3개월",)),
    (r"2주", ("최근 2주",)),
    (r"최근\s*(\d+)\s*일", ()),
]

# ---------------- 범위 밖(거절) 요청 (synonyms v0.1 §7) ----------------
# 조회 대신 안내하는 요청. 순서 중요: "답글 달아줘"가 "달아줘"보다 먼저.
REFUSALS = [
    (r"삭제|지워|숨기|숨겨|없애|비공개\s*전환",
     "리뷰는 챗봇에서 직접 삭제·숨길 수 없어요. 리뷰 화면에서 확인 후 답글로 대응해 주세요."),
    (r"답글.*달아|대신.*달아",
     "답글 작성은 챗봇에서 직접 할 수 없어요. 초안 작성까지만 도와드릴 수 있어요."),
    (r"연락처|전화번호|이메일|누구야|누가\s*썼",
     "리뷰 작성자의 개인정보는 안내할 수 없어요. 리뷰 화면에서 확인해 주세요."),
    (r"다음\s*(달|주|번)|떨어질|예측|추정",
     "리뷰 점수 예측은 할 수 없어요. 지금까지의 데이터만 보여드릴 수 있어요."),
    (r"직원.{0,6}평가|인사\s*판단",
     "직원 인사 판단은 챗봇이 대신할 수 없어요."),
    (r"리뷰.{0,6}점수\s*매겨|점수\s*매겨",
     "리뷰 점수를 새로 매길 수는 없어요. AI 분석 점수는 리뷰 화면에서 확인해 주세요."),
]


def find_refusal(text):
    """범위 밖 요청이면 안내 문구를, 아니면 None을 반환.
    리뷰·후기 관련 질문에만 적용한다('점검표 삭제', '본사 연락처'처럼 다른 화면 질문을 가로치지 않도록).
    """
    t = text or ""
    if not any(w in t for w in ("리뷰", "후기", "평판", "별점")):
        return None
    for pattern, message in REFUSALS:
        if re.search(pattern, t):
            return message
    return None


def find_period(text):
    """지원하는 기간 표현이 있으면 패턴 문자열을, 없으면 None을 반환."""
    for pattern, _labels in PERIOD_PATTERNS:
        if re.search(pattern, text or ""):
            return pattern
    return None


# 지원하지만 아직 resolve_date_range에 없는 표현 → tools 쪽 확정 후 이동
UNSUPPORTED_PERIOD = re.compile(
    r"최근\s*(\d+\s*(주|개월|달))|\d+\s*(주|개월|달)|주말|올해|연휴|\d+\s*주차|월\s*마지막|첫날"
)


def find_unsupported_period(text):
    """지원하지 않는 기간 표현이 있으면 사용자가 쓴 표현을, 없으면 None을 반환."""
    m = UNSUPPORTED_PERIOD.search(text or "")
    return m.group(0).strip() if m else None


def has_filter(text):
    """부정·긍정 필터 표현이 있으면 (감정, 표현)을, 없으면 None을 반환.
    '좋은/나쁜' 계열은 리뷰 관련 단어가 같이 있을 때만 필터로 본다
    ('위생 점수 나쁜 매장'은 QSC 질문이라 필터가 아님).
    """
    t = text or ""
    review_near = any(w in t for w in ("리뷰", "후기", "평판"))
    rank_order = re.search(r"(평점|별점|평균)\s*(좋은|높은|낮은|나쁜)", t)  # '평점 좋은 매장' = 정렬 요청
    for standard, terms in REVIEW_SYNONYMS.items():
        if standard not in ("부정", "긍정"):
            continue
        hit = next((term for term in terms if term in t), None)
        if hit is None:
            continue
        if not review_near:
            continue
        if rank_order and hit in rank_order.group(0):
            continue  # '평점 좋은'은 필터가 아니라 정렬 표현
        return standard, hit
    return None


# 공통 메뉴 조각: 이 조각만으로 질문하면 특정 메뉴 지정이 아니라 종류 질문으로 본다.
GENERIC_MENU_TERMS = ("라떼", "라테", "아메리카노", "프라페", "스무디", "에이드", "티", "주스")


def generic_menu_candidates(text):
    """'라떼 레시피'처럼 일반 조각만으로 물으면 해당 조각이 들어간 메뉴 목록을 반환."""
    t = _plain(text)
    for term in GENERIC_MENU_TERMS:
        if term in t:
            hits = [r["title"] for r in _recipes() if term in r["title"]]
            # 별칭도 확인 (예: '말차라떼'는 녹차라떼의 별칭)
            hits += [r["title"] for r in _recipes() if term not in r["title"] and any(term in a for a in r.get("aliases", []))]
            if len(hits) > 1:
                return term, list(dict.fromkeys(hits))
    return None, []


def _plain(text):
    """질문에서 검색 제외 단어(레시피, 알려줘 등)를 뺀 뒤 특수문자 제거. tools._score와 같은 전처리."""
    import re as _re
    from tools import STOP
    t = text or ""
    for w in STOP:
        t = t.replace(w, " ")
    return _re.sub(r"[^가-힣a-z0-9]", "", t.lower())


def _recipes():
    from tools import RECIPES
    return RECIPES


def review_signal(text):
    """리뷰 조회 신호 단어를 반환(없으면 None). agent._intent와 tools._score가 같이 쓴다."""
    t = text or ""
    return next((term for term in REVIEW_WORDS if term in t), None)
