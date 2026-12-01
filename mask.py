"""AI에 보내기 전 질문 속 개인·매장 정보를 기호로 가린다 (마스킹).

    "강남역점 김민수 점장 010-1234-5678 연락처 리뷰"
  → "[매장1] [이름1] 점장 [전화1] 연락처 리뷰"   ← AI에는 이것만 간다

- 가리는 것 6가지: [매장N] [이름N] [전화N] [이메일N] [주소N] [번호N]
- 기호와 원래 글자의 짝(mapping)은 이 함수 안의 지역 변수로만 다루고, 파일·로그에 남기지 않는다.
- AI 답에 나온 기호는 unmask()로 서버 안에서 원래 글자로 되돌린다.
- 원칙 '애매하면 보내지 않음': 가린 뒤에도 7자리 이상 숫자(한글로 쓴 번호 포함)나 '@'가 남으면 is_safe()가 False → AI에 보내지 않는다.
"""
import re

import tools as T

SURNAMES = ("김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진나지엄채원천방공현함변염"
            "여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예경봉")
TITLES = r"(?:점장|점주|사장|매니저|팀장|과장|대리|주임|부장|실장|대표|이사|직원|알바생|알바|SV|슈퍼바이저|담당자|고객|손님)"
# '님·씨'가 붙지만 사람 이름이 아닌 말
NOT_NAMES = {"고객", "손님", "회원", "사장", "점장", "점주", "본사", "담당", "담당자", "관리자", "선생", "기사", "팀장", "부장",
             "이사", "대표", "직원", "매니저", "과장", "대리", "주임", "실장", "형님", "누님", "언니", "오빠", "이름", "연락처",
             "이번주", "지난주", "저번주", "이번달", "지난달", "저번달", "오늘", "어제", "주말", "야간", "오전", "오후", "신규", "신입",
             "정규직", "단기", "모든", "전체", "기존", "우리", "다른", "어느", "무슨", "어떤", "여러", "각각", "매장", "지점"}
# 직함 뒤에 와도 사람 이름이 아닌 말 (앞 두 글자로 확인: '고객 정보를', '손님 반응')
NOT_NAME_STARTS = {"정보", "반응", "문의", "불만", "만족", "응대", "관리", "이름", "연락", "전화", "번호", "주소", "명단", "목록",
                   "평가", "후기", "리뷰", "근무", "급여", "계정", "권한", "등록", "정산", "현황", "상태", "신규", "교육", "이번",
                   "지난", "전체", "목소", "서비", "장보", "구매", "주문", "방문", "유형", "성향", "성별", "연령", "나이", "안내"}
# 'OO점'이지만 매장 이름이 아닌 말
NOT_SHOPS = {"가맹점", "지점", "본점", "직영점", "매장점", "전체점", "우리점", "각점", "장점", "단점", "문제점", "개선점", "만점",
             "최저점", "최고점", "시점", "관점", "강점", "약점", "요점", "쟁점", "공통점", "차이점", "상점", "편의점", "백화점",
             "할인점", "대리점", "판매점", "음식점", "주점", "평균점", "기준점", "출발점", "중간점", "합격점", "감점", "벌점", "총점"}
JOSA = r"(?:은|는|이|가|을|를|의|에서|에게|에|한테|께서|께|이랑|랑|과|와|도|만|으로|로|부터|까지|하고)?"

DATE = re.compile(r"\d{4}\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}\s*일?")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<!\d)(?:\+?82[-\s]?)?0\d{1,2}[-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)")
SIDO = r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|충청북도|충청남도|전북|전남|전라북도|전라남도|경북|경남|경상북도|경상남도|제주)"
ADDRESS = re.compile(SIDO + r"[가-힣]*\s+[가-힣]+(?:시|군|구)(?:\s+[가-힣]+(?:구|읍|면))?\s+[가-힣0-9]+(?:로|길|동|리)\s*\d+(?:-\d+)?"
                     r"(?:\s*번?길\s*\d+(?:-\d+)?)?(?:\s*번지)?(?:\s*\d+\s*층)?(?:\s*\d+\s*호)?")
LONG_NUMBER = re.compile(r"(?<![\d\[])\d(?:[\d\s-]*\d)?(?![\d\]])")   # 숫자 덩어리. 7자리 이상만 가린다
# 사람 이름: 성으로 시작하는 3글자(김민수, 김OO) + 직함·님·씨 / 2글자는 '님·씨'가 바로 붙을 때만 / 직함 뒤의 이름(SV 김OO)
NAME_AFTER = re.compile(rf"(?<![가-힣])([{SURNAMES}][가-힣O○*]{{2}}(?=\s*(?:(?:{TITLES})님?|님|씨){JOSA}(?![가-힣]))"
                        rf"|[{SURNAMES}][가-힣O○*](?=(?:님|씨){JOSA}(?![가-힣])))")
NAME_BEFORE = re.compile(rf"(?:SV|점장|점주|매니저|담당자|슈퍼바이저|직원|알바생|알바|고객|손님|사장님|사장|대표|팀장)\s([{SURNAMES}][가-힣O○*]{{1,2}})(?=\s|님|씨|$|[^가-힣])")
UNKNOWN_SHOP = re.compile(rf"(?<![가-힣])([가-힣]{{2,10}}?점){JOSA}(?![가-힣])")
PLACEHOLDER = re.compile(r"\[(매장|이름|전화|이메일|주소|번호)\d+\]")


def _shop_pattern():
    # 등록 매장 이름과 '점'을 뺀 이름(강남역점 → 강남역). 글자 사이 띄어쓰기도 허용.
    terms = sorted({*T.SHOP_NAMES, *[n[:-1] for n in T.SHOP_NAMES if n.endswith("점") and len(n) > 3]}, key=len, reverse=True)
    return re.compile("|".join(r"\s?".join(map(re.escape, t)) for t in terms))


SHOP = _shop_pattern()


def mask(text):
    """질문 → (가린 질문, {기호: 원래 글자}). 같은 글자는 같은 기호를 쓴다."""
    mapping, counts, text = {}, {}, text or ""

    def put(kind, value):
        for k, v in mapping.items():
            if v == value and k.startswith(f"[{kind}"):
                return k
        counts[kind] = counts.get(kind, 0) + 1
        key = f"[{kind}{counts[kind]}]"
        mapping[key] = value
        return key

    def sub(pattern, kind, keep=lambda v: True, group=0):
        nonlocal text
        def repl(m):
            value = m.group(group)
            if not keep(value):
                return m.group(0)
            return m.group(0).replace(value, put(kind, value), 1)
        text = pattern.sub(repl, text)

    dates = {}
    def hide_date(m):   # 날짜는 개인정보가 아니므로 숫자 가리기에서 빼 둔다
        key = f"\x00{len(dates)}\x00"
        dates[key] = m.group(0)
        return key
    text = DATE.sub(hide_date, text)

    sub(EMAIL, "이메일")
    sub(PHONE, "전화")
    sub(ADDRESS, "주소")
    sub(LONG_NUMBER, "번호", keep=lambda v: len(re.sub(r"\D", "", v)) >= 7)
    sub(SHOP, "매장")
    sub(UNKNOWN_SHOP, "매장", keep=lambda v: v not in NOT_SHOPS and not PLACEHOLDER.search(v), group=1)
    sub(NAME_AFTER, "이름", keep=lambda v: v not in NOT_NAMES and v[:2] not in NOT_NAME_STARTS, group=1)
    sub(NAME_BEFORE, "이름", keep=lambda v: v not in NOT_NAMES and v[:2] not in NOT_NAME_STARTS, group=1)

    for key, value in dates.items():
        text = text.replace(key, value)
    return text, mapping


def is_safe(masked):
    """가린 질문을 AI에 보내도 되는지. 애매하면 보내지 않는다 (7자리 이상 숫자, '@'가 남아 있으면 False)."""
    rest = DATE.sub(" ", PLACEHOLDER.sub(" ", masked or ""))
    if "@" in rest or "＠" in rest:
        return False
    if re.search(r"(?:[공영일이삼사오육칠팔구][\s-]*){7,}", rest):   # 한글로 쓴 번호 (공일공 일이삼사 …)
        return False
    return not any(len(re.sub(r"\D", "", m.group(0))) >= 7 for m in LONG_NUMBER.finditer(rest))


def unmask(value, mapping):
    """AI 답 속 기호를 원래 글자로 되돌린다. 모르는 기호(AI가 지어낸 것)는 지운다."""
    if isinstance(value, str):
        return PLACEHOLDER.sub(lambda m: mapping.get(m.group(0), ""), value).strip()
    if isinstance(value, list):
        return [x for x in (unmask(v, mapping) for v in value) if x]
    if isinstance(value, dict):
        return {k: unmask(v, mapping) for k, v in value.items()}
    return value
