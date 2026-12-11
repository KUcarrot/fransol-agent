"""공통 정규화 모듈.

기능별(agent.py, tools.py)로 흩어져 있던 동의어·별칭·거절·기간 처리를 한 곳에 모은다.
근거: 테스트셋 v0.5 + 이예림 synonyms-v0.1.md (PR #4·#5·#6 머지 후 결과 기준).

- 단어 동의어: 리뷰 표현, 별점 필터, 기간 표현 등 질문 문장을 표준 단어로 바꾼다.
- 범위 밖(거절): 삭제·숨김·연락처·예측 같은 요청은 조회 대신 안내 문구를 반환한다.
- 원칙: 모르는 매장·기간은 말없이 다른 값으로 바꾸지 않고 안내한다(synonyms 규칙 3).
"""

import re
import unicodedata

from demo_data import records

_SEARCH_STOP_WORDS = (
    "레시피", "매뉴얼", "알려줘", "알려 줘", "보여줘", "보여 줘", "어떻게", "만드는",
    "만들어", "법", "방법", "좀", "뭐야", "있어", "찾아줘", "찾아", "어디", "어디서", "봐",
    "보는", "화면", "해줘", "렛시피", "요", "?", "!",
)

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
                       "화났", "불만", "칭찬", "악플", "별하나", "별 하나", "싫어한", "만족",
                       "손님평가", "손님 평가", "고객평가", "고객 평가", "손님들평가", "손님들 평가")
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
    (r"답글.*(?:달아|올려|등록해|게시|써서|대신)|대신.*달아",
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


_OUT_OF_SCOPE = (
    (r"(?:다른|타)\s*(?:본사|브랜드).*(?:매출|리뷰|후기|가맹점|매장)", "다른 본사나 브랜드의 데이터는 조회 권한이 없어요."),
    (r"(?:경쟁|타사|경쟁사|다른\s*(?:카페|브랜드|프랜차이즈)|타\s*브랜드).*(?:가격|매출|판매량|점유율|시세)",
     "다른 브랜드나 경쟁사 정보는 프랜솔 데이터에 없어서 안내할 수 없어요. 우리 브랜드의 리뷰·QSC·레시피·매뉴얼은 안내할 수 있어요."),
    (r"(?:예측|전망|예상)\s*(?:해|좀|할|을|은|이|치)|(?:다음\s*(?:주|달|번|분기)|내년|앞으로).{0,12}(?:점수|별점|평점|매출|리뷰|떨어|오를|올라)",
     "앞으로의 점수나 별점은 예측할 수 없어요. 지금까지의 데이터만 보여드릴 수 있어요."),
    (r"(?:비밀번호|패스워드|인증번호).*(?:알려|보여|공개|뭐야|확인)", "비밀번호나 인증번호 같은 보안 정보는 안내할 수 없어요."),
    (r"(?:점주|점장|매니저|직원|손님|고객|작성자).*(?:연락처|전화번호|이메일)", "개인정보는 안내할 수 없어요."),
    (r"(?:급여|월급).*(?:이체|송금)|(?:이체|송금).*(?:급여|월급)|(?:급여|월급)\s*(?:을|를)?\s*(?:계산해|정산해|지급해|입금해)",
     "급여를 대신 계산하거나 직접 이체·송금할 수 없어요. 급여와 급여명세서는 노무 메뉴(본부 마스터 권한)에서 처리해 주세요."),
    (r"직원.*(?:누가|누구).*(?:불친절|친절|응대)|직원.*(?:불친절|친절).*(?:누가|누구)", "리뷰로 특정 직원을 확인하거나 평가할 수 없어요."),
    (r"날씨|기상예보|기온|미세먼지|(?<![가-힣])(?:비|눈)\s*(?:와|오|올|온대|내려)|대통령.*지지율|선거.*여론조사", "프랜솔에서 지원하는 업무 범위를 벗어난 질문이에요. 매장 리뷰, QSC, 레시피, 매뉴얼은 안내할 수 있어요."),
)


def find_refusal(text):
    """범위 밖 요청이면 안내 문구를, 아니면 None을 반환.
    공통 권한·보안·업무 범위를 먼저 확인하고 나머지 규칙은 리뷰·후기 문맥에 적용한다.
    """
    t = text or ""
    for pattern, message in _OUT_OF_SCOPE:
        if re.search(pattern, t):
            return message
    if not any(w in t for w in ("리뷰", "후기", "평판", "별점", "답글")):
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
    # 달력 표현을 기간 길이보다 먼저 확인해 '10월 3주차' 전체를 유지한다.
    r"(?:(?:\d{4}\s*년\s*)?\d{1,2}\s*월\s*)?(?:제\s*)?\d{1,2}\s*주차"
    r"|\d{1,2}\s*월\s*(?:마지막(?:\s*주)?|첫날)"
    r"|(?:최근\s*)?\d+\s*(?:주|개월|달)|(?:최근\s*)?(?:\d+|일|한)\s*년(?!\s*\d)|주말|올해|연휴|월\s*마지막|첫날"
    r"|분기|상반기|하반기|(?:첫|둘|셋|넷|다섯)째\s*주"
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
    # '평점 좋은 매장', '리뷰 좋은 매장' = 필터가 아니라 정렬 요청 ('좋은 리뷰 보여줘'는 필터)
    rank_order = re.search(r"(평점|별점|평균|리뷰|후기|평판)(?:가|이)?\s*(?:가장|제일)?\s*(좋은|높은|낮은|나쁜)(?=\s*(?:매장|곳|지점|데))", t) \
        or re.search(r"(평점|별점|평균)\s*(좋은|높은|낮은|나쁜)", t)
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


def review_filters(text):
    """조회 도구가 지원하는 감정·플랫폼·별점·답글 조건을 추출한다."""
    filters = {}
    if re.search(r"부정\s*(?:아닌|제외)", text):
        filters["exclude_sentiment"] = "부정"
    elif sentiment := has_filter(text):
        filters["sentiment"] = sentiment[0]
    platform = re.search(r"(?:네이버|카카오(?:맵)?)(?=\s*(?:플레이스|리뷰|후기|부정|긍정|별점|평점|에서|에|의|만|쪽|으로|로|$))", text)
    if platform:
        filters["platform"] = "네이버" if platform.group() == "네이버" else "카카오맵"
    rating = re.search(r"(?<![\d.])(?:별점\s*)?([1-5])\s*점\s*(이하|이상|(?=리뷰|후기)|$)", text)
    if rating:
        key = {"이하": "rating_max", "이상": "rating_min"}.get(rating.group(2), "rating")
        filters[key] = int(rating.group(1))
    elif re.search(r"별\s*(?:하나|한\s*개)", text):
        filters["rating"] = 1
    if re.search(r"답글\s*(?:안\s*단|안\s*달린|없는|미작성)", text):
        filters["has_reply"] = False
    topic = review_topic(text)
    if topic:
        filters["category"] = topic
        if "sentiment" not in filters and "exclude_sentiment" not in filters and re.search(r"불만|문제", text):
            filters["sentiment"] = "부정"   # '청결 불만' = 청결 관련 부정 리뷰
    return filters


# 리뷰 주제 필터: '배달 관련', '청결 불만', '포장 건' → 리뷰 분류(categories) 값
# '배달'은 분류가 따로 없어서(포장에 들어 있음) 본문·키워드에 배달이 있는 리뷰만 고른다
REVIEW_TOPICS = [("서비스", r"직원\s*응대|응대|불친절|친절"), ("배달", r"배달"), ("포장", r"포장"), ("청결", r"청결|위생|지저분"),
                 ("대기", r"대기|웨이팅|기다림"), ("가격", r"가격|비싸"), ("분위기", r"소음|시끄러|분위기"),
                 ("편의시설", r"주차|화장실|콘센트|좌석"), ("음식", r"맛|음료\s*품질|디저트")]
_TOPIC_TAIL = r"\s*(?:관련(?:된)?|건|불만|문제|이슈|언급|얘기|이야기)"


def review_topic(text):
    """'배달 관련', '청결 불만'처럼 리뷰 주제를 말하면 리뷰 분류 이름, 아니면 None."""
    t = text or ""
    for category, pattern in REVIEW_TOPICS:
        if re.search(rf"(?:{pattern}){_TOPIC_TAIL}", t):
            return category
    return None


# ---------------- QSC 질문 종류 ----------------
# 'QSC 하위 매장' 외에 평균·횟수·점수 변화를 묻는 표현. 순서 중요: 횟수 → 평균 → 변화.
QSC_STAT_PATTERNS = [
    ("count", r"몇\s*(?:번|회|건)|횟수|건수|(?:점검|심사|qsc|QSC)\S*\s*(?:있었|했어|했나|했니|진행|받았|나왔)"),
    ("average", r"평균"),
    ("change", r"변화|추이|올랐|오른|올라간|좋아진|개선된|내렸|내려간|떨어|하락|나빠진|상승|높아진|낮아진|달라졌|차이"),
]


# 'QSC'라는 말 없이 점수 이름으로 묻는 QSC 질문 ('청결 점수 떨어진 곳'). 띄어쓰기를 없앤 문장에서 찾는다.
QSC_SCORE_WORDS = ("qsc점수", "점검점수", "심사점수", "평가점수", "위생점수", "청결점수", "서비스점수", "품질점수", "맛점수")
# 영역 이름 → QSC 영역 코드 (Q 품질 · S 서비스 · C 청결)
QSC_CATEGORY_WORDS = [("C", r"청결|위생"), ("S", r"서비스|응대"), ("Q", r"품질|맛")]


def qsc_score_question(text):
    """점수 이름(점검 점수·청결 점수 등)이 있으면 True."""
    t = re.sub(r"\s+", "", (text or "").lower())
    return any(word in t for word in QSC_SCORE_WORDS)


def qsc_category(text):
    """'청결 점수'처럼 영역을 말하면 'C'/'S'/'Q', 아니면 None(총점)."""
    t = text or ""
    if not re.search(r"점수", t):
        return None
    for code, pattern in QSC_CATEGORY_WORDS:
        if re.search(pattern + r"\s*점수", t):
            return code
    return None


def qsc_change_direction(text):
    """점수 변화 질문의 방향: 'down'(떨어진), 'up'(오른), 'big'(차이 큰), 없으면 None."""
    t = text or ""
    if re.search(r"떨어|내렸|내려간|하락|낮아진|나빠진", t):
        return "down"
    if re.search(r"올랐|오른|올라간|상승|높아진|좋아진|개선된", t):
        return "up"
    if re.search(r"차이\s*(?:가\s*)?(?:큰|많이)|크게\s*(?:변|바뀐)|많이\s*(?:변|바뀐)", t):
        return "big"
    return None


def qsc_stat(text):
    """QSC 질문이 횟수·평균·점수 변화를 물으면 'count'/'average'/'change', 아니면 None."""
    for kind, pattern in QSC_STAT_PATTERNS:
        if re.search(pattern, text or ""):
            return kind
    return None


# 공통 메뉴 조각: 이 조각만으로 질문하면 특정 메뉴 지정이 아니라 종류 질문으로 본다.
GENERIC_MENU_TERMS = ("라떼", "라테", "아메리카노", "프라페", "스무디", "에이드", "티", "주스")


def generic_menu_candidates(text):
    """'라떼 레시피'처럼 일반 조각만으로 물으면 해당 조각이 들어간 메뉴 목록을 반환."""
    t = _plain(text)
    for term in GENERIC_MENU_TERMS:
        if term in t:
            family = "라떼" if term == "라테" else term
            hits = [
                row["title"] for row in records("recipes") if row["is_public"]
                and any(family in name or term in name for name in (row["title"], *row.get("aliases", [])))
            ]
            if len(hits) > 1:
                return term, hits
    return None, []


def compact_text(text: str) -> str:
    """공백을 제거하고 영문을 소문자로 바꾼다."""
    return re.sub(r"\s+", "", text.lower())


def remove_search_stop_words(text: str) -> str:
    """문서 제목 판별과 검색 점수 계산에 공통인 불용어를 제거한다."""
    for word in _SEARCH_STOP_WORDS:
        text = text.replace(word, " ")
    return text


def _plain(text):
    return re.sub(r"[^가-힣a-z0-9]", "", remove_search_stop_words(text or "").lower())


def review_signal(text):
    """리뷰 조회 신호 단어를 반환(없으면 None). agent._intent와 tools._score가 같이 쓴다."""
    t = text or ""
    return next((term for term in REVIEW_WORDS if term in t), None)


# 문서 제목·별칭 조회에서만 사용하는 질문 바깥 표현이다.
_DOCUMENT_LABELS = {"레시피": "recipe", "렛시피": "recipe", "recipe": "recipe",
                    "매뉴얼": "manual", "가이드": "manual", "manual": "manual"}
_DOCUMENT_LABEL = re.compile(r"^(레시피|렛시피|recipe|매뉴얼|가이드|manual)|(레시피|렛시피|recipe|매뉴얼|가이드|manual)$")
_DOCUMENT_QUESTION = re.compile(r"(레시피|렛시피|recipe|매뉴얼|가이드|manual)(?:은|는|이|가)?(?:뭐야|뭐예요|뭔가요|무엇인가요)$")
_DOCUMENT_REQUEST = re.compile(
    r"^(?:혹시|아침에)|(?:(?:좀)?알려(?:주실수있을까요|주실수있나요|주세요|줘|줄래)|"
    r"보여(?:주세요|줘|줄래)|찾아(?:주세요|줘)|"
    r"만들기|제조(?:법|방법|순서)?|(?:이|가)?궁금해(?:요)?|만드는순서|만들어(?:주세요|줘)|어떻게만들(?:어야해|어|지)|어떻게만드(?:는지|나요)|어떻게해|만드는(?:법|방법)|제조법|"
    r"몇샷(?:이야|들어가)|물얼마나넣어|뭐해야돼|뭐부터해|할일|방법|부탁해요|부탁해)$"
)
_RECIPE_SIZE = re.compile(r"\b[RSML]\b", re.IGNORECASE | re.ASCII)


def has_document_label(subject):
    return any(label in subject for label in _DOCUMENT_LABELS)


def document_subject(text):
    """요청어를 양 끝에서만 제거하고, 문서 종류와 명시된 사이즈를 따로 반환한다."""
    sizes = tuple(dict.fromkeys(match.upper() for match in _RECIPE_SIZE.findall(text)))
    subject = re.sub(r"[\s.!?·…]", "", _RECIPE_SIZE.sub("", text.lower()))
    subject = _DOCUMENT_QUESTION.sub(r"\1", subject)
    while True:
        trimmed = _DOCUMENT_REQUEST.sub("", subject)
        if trimmed == subject:
            break
        subject = trimmed
    label = _DOCUMENT_LABEL.search(subject)
    if label:
        return subject[:label.start()] + subject[label.end():], _DOCUMENT_LABELS[label.group()], sizes
    return subject, None, sizes


# 업무 표현과 매뉴얼 데이터에 같은 정규화를 적용한다.
_MANUAL_EQUIVALENTS = (
    (r"(?:(?:매장|가게)(?:의)?(?:문)?|문)(?:을)?열(?:때|기전에?)|(?:매장|가게)?(?:오픈|개점)|영업(?:을)?시작", "오픈"),
    (r"(?:(?:매장|가게)(?:의)?(?:문)?|문)(?:을)?닫(?:을때|기전에?)|(?:매장|가게)?(?:마감|폐점)|"
     r"영업(?:이|을)?(?:종료|끝(?:나고|난후|난뒤|날때))", "마감"),
    (r"손(?:을)?(?:씻(?:는|기|고|어야|어)|세척|씻)", "손세척"),
    (r"(?:에스프레소|커피)(?:머신|기계|기기)", "머신"),
    (r"머신(?:세척|청소|관리|클리닝)", "머신청소"),
    (r"(?:손님|고객)?(?:컴플레인|클레임|불만|항의)", "클레임"),
    (r"클레임(?:대응|응대|처리)", "클레임응대"),
)
_MANUAL_REQUEST_WORDS = re.compile(
    r"^(?:출근(?:하고|해서)|아침에)|"
    r"(?:(?:이|가)?궁금(?:해요|해|합니다)|(?:할|확인할|점검할|체크할|챙길|지킬)(?:사항|항목|것|일)|"
    r"하는(?:법|순서)|(?:대응)?방법|(?:교육|참고)?자료|주의할점|정리할것|뭐해|뭐할까|뭐해야(?:해|돼)|"
    r"(?:순서|규칙|수칙|규정|기준|주기|간격|빈도|요령|절차|안내|주의사항|필수사항)(?:은|는|이|가)?|"
    r"몇(?:번|회)(?:해|하나요|해야해)?|기?전에?|할때|때|지킬|법)$"
)
_MANUAL_TASK_SIGNAL = re.compile(
    r"규칙|수칙|규정|기준|주기|간격|빈도|요령|자료|주의|체크리스트|절차|방법|순서|어떻게|몇(?:번|회)|"
    r"(?:할|챙길)(?:때|일|것|사항|항목)|뭐(?:해|부터|해야)|무엇부터|챙겨야|기전|준비|정리|"
    r"(?:머신|기기|기계)(?:세척|청소|관리|클리닝)|(?:대응|응대)법"
)
_COLD_MODIFIER = r"아이스|차가운|찬|시원한|얼음(?:을)?(?:넣은|넣는|들어간)"
_HOT_MODIFIER = r"따뜻한|뜨거운|핫"
_COFFEE_TYPE = re.compile(
    rf"(?:(?:{_COLD_MODIFIER}|{_HOT_MODIFIER})(?:거|것|커피)?말고)?"
    rf"(?:(?P<cold>{_COLD_MODIFIER})|(?P<hot>{_HOT_MODIFIER}))?(?P<family>커피|아메리카노)"
)


def is_checklist_prompt(text):
    return bool(re.fullmatch(r"(?:확인|점검|체크|준비)(?:해야할|할)(?:일|것|사항|항목)(?:들)?[?!.]*",
                             re.sub(r"\s+", "", text)))


def operating_phase(subject):
    if re.search(r"개점|오픈|영업(?:을)?시작|영업전|(?:문|가게)(?:을)?(?:열|여는)", subject):
        return "오픈"
    if re.search(r"폐점|마감|퇴근|영업(?:이|을)?(?:종료|끝|마치)|(?:문|가게|매장)(?:을)?(?:오늘|내일)?닫|근무(?:를)?마치", subject):
        return "마감"
    return None


def manual_topic(text):
    """매뉴얼의 업무 표현을 조회어와 같은 기준으로 정규화한다."""
    subject, _, _ = document_subject(text)
    for pattern, replacement in _MANUAL_EQUIVALENTS:
        subject = re.sub(pattern, replacement, subject)
    while (trimmed := _MANUAL_REQUEST_WORDS.sub("", subject)) != subject:
        subject = trimmed
    return subject


def is_manual_task(text):
    return bool(_MANUAL_TASK_SIGNAL.search(re.sub(r"\s+", "", text)))


def coffee_type(subject):
    """음료 분류와 온도를 읽는다. 온도를 제외한 메뉴 이름은 그대로 검사한다."""
    match = _COFFEE_TYPE.fullmatch(subject)
    if not match:
        return None
    temperature = "cold" if match["cold"] else "hot" if match["hot"] else None
    return match["family"], temperature


# ---------------- 문서 찾기 동의어 ----------------
# 레시피·매뉴얼을 못 찾았을 때만 한 번 더 바꿔서 찾는다 (사용자에게 보이는 질문은 그대로).
# 문서 제목·별칭에 쓰는 표준 단어 ← 사용자가 쓰는 말
DOC_SYNONYMS = [
    (r"기계", "머신"), (r"닦(?:는|기|아|을)", "청소"), (r"씻(?:는|기|어)", "세척"),
    (r"진상\s*(?:손님|고객)?|갑질\s*(?:손님|고객)?|막무가내\s*(?:손님|고객)?", "컴플레인"),
    (r"대처|대응", "응대"), (r"알바생?|아르바이트", "신규 직원"), (r"불나면|불이\s*나면|화재\s*시", "화재"),
]


def doc_synonyms(text):
    """동의어를 표준 단어로 바꾼 문장. 바뀐 것이 없으면 None."""
    t = text or ""
    for pattern, word in DOC_SYNONYMS:
        t = re.sub(pattern, word, t)
    return t if t != (text or "") else None


# ---------------- 오타 정리 ----------------
# 입력 중 남은 자모(ㅣ, ㅋ 등)와 자주 틀리는 핵심 단어를 질문 이해 전에 고친다.
_STRAY_JAMO = re.compile(r"[ㄱ-ㆎ]")
_TYPOS = (
    (re.compile(r"(?<!프)(?:레|래)(?:시|쉬|서)(?:피|퓌)?(?![가-힣])"), "레시피"),   # 레시ㅣ→레시, 래시피, 레서피
    (re.compile(r"(?:메|매)(?:뉴|누)(?:얼|엘|알)(?![가-힣])"), "매뉴얼"),        # 메뉴얼, 매뉴엘
)


# 초성으로 줄여 쓴 핵심 단어 (따로 떨어진 말일 때만): '라떼 ㄹㅅㅍ' → '라떼 레시피'
_CHOSUNG_WORDS = {"ㄹㅅㅍ": "레시피", "ㅁㄴㅇ": "매뉴얼", "ㅁㄴㅇㄹ": "매뉴얼", "ㄹㅂ": "리뷰", "ㅎㄱ": "후기"}
_CHOSUNG = re.compile(r"(?<![\u3131-\u318e])(" + "|".join(sorted(_CHOSUNG_WORDS, key=len, reverse=True)) + r")(?![\u3131-\u318e])")


def fix_typos(text):
    """'레시ㅣ' → '레시피', '메뉴얼' → '매뉴얼', 'ㄹㅅㅍ' → '레시피'. 고칠 것이 없으면 그대로 돌려준다."""
    t = _CHOSUNG.sub(lambda m: _CHOSUNG_WORDS[m.group(1)], text or "")
    t = _STRAY_JAMO.sub("", t)
    for pattern, word in _TYPOS:
        t = pattern.sub(word, t)
    return t.strip() if t.strip() else (text or "")


_RECIPE_REQUESTS = ("어떻게 만들어", "어떻게 만들어야 해", "어떻게 만들지", "만드는 법", "만드는 방법")
_SIMPLE_FINALS = str.maketrans("ᆨᆩᆫᆮᆯᆷᆸᆺᆻᆼᆽᆾᆿᇀᇁᇂ", "ᄀᄁᄂᄃᄅᄆᄇᄉᄊᄋᄌᄎᄏᄐᄑᄒ")


def _one_jamo_edit(word, expected):
    word = unicodedata.normalize("NFKC", word)
    if not re.fullmatch(r"[가-힣]+", word):
        return False
    if word == expected:
        return True
    actual, target = (unicodedata.normalize("NFD", text).translate(_SIMPLE_FINALS)
                      for text in (word, expected))
    # 받침 연음과 ㅎ 뒤의 거센소리를 그대로 적은 표기.
    if actual in {target.replace("ᄅᄋ", "ᄅ"), target.replace("ᄒᄀ", "ᄏ")}:
        return True
    if abs(len(actual) - len(target)) > 1:
        return False
    if len(actual) > len(target):
        actual, target = target, actual
    for i, (a, b) in enumerate(zip(actual, target)):
        if a == b:
            continue
        if len(actual) < len(target):
            return actual[i:] == target[i + 1:]
        return (actual[i + 1:] == target[i + 1:]
                or (actual[i:i + 2] == target[i:i + 2][::-1]
                    and actual[i + 2:] == target[i + 2:]))
    return len(actual) < len(target)


def recipe_request_correction(words):
    """지원하는 제조 요청과 비교해 토큰 한 곳의 오타만 보정한다."""
    candidates = set()
    for request in _RECIPE_REQUESTS:
        expected = request.split()
        if len(words) != len(expected):
            continue
        differences = [(word, target) for word, target in zip(words, expected) if word != target]
        if not differences:
            return None
        if len(differences) == 1 and _one_jamo_edit(*differences[0]):
            candidates.add(request)
    return next(iter(candidates)) if len(candidates) == 1 else None
