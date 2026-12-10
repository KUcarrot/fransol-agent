"""에이전트가 쓰는 도구(데이터 조회 함수).

실제 프랜솔에 붙일 때는 이 파일의 함수 내부만 프랜솔 API/DB 호출로 바꾸면 된다.
에이전트(agent.py)와 화면(web/)은 그대로 둔다.
"""
import json
import re
from urllib.parse import quote
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import embed as E
import normalize as N

DATA = Path(__file__).parent / "data"
TODAY = date(2026, 11, 26)  # 더미 데이터 기준일 (gen_data.py와 동일)


def _load(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


MENU = _load("menu_map")["menus"]
ROLE_NAMES = {"master": "본부 마스터", "staff": "본사직원"}
DEFAULT_ROLE = "staff"   # 본사직원 계정 기준으로 동작


def can_see(menu, role):
    return role in menu.get("roles", ["master"])


def menu_by_id(menu_id):
    return next(x for x in MENU if x["id"] == menu_id)
RECIPES, MANUALS = _load("recipes"), _load("manuals")
QSC, SHOPS = _load("qsc"), _load("shops")
SHOP_NAMES = [s["name"] for s in SHOPS]
REVIEW_REGIONS = tuple(dict.fromkeys(s["region"] for s in SHOPS if s.get("region")))


def _load_reviews():
    # 가상 매장 목록의 숫자 ID를 리뷰의 ST 표기로 변환한다.
    shops_by_id = {f"ST{shop['id']:03d}": shop for shop in SHOPS}
    platforms = {"naver": "네이버", "kakao": "카카오맵", "google": "구글"}
    sentiments = {"positive": "긍정", "neutral": "중립", "negative": "부정"}
    rows = []
    for review in _load("mock_reviews"):
        shop = shops_by_id.get(review["store_id"], {})
        categories = review.get("categories") or ["기타"]
        rating = review.get("rating")
        rows.append({
            **review,
            "id": int(review["review_id"].removeprefix("REV")),
            "shop": shop.get("name", review["store_id"]),
            "region": shop.get("region"),
            "date": review["visited_at"][:10],
            "platform": platforms.get(review["platform"], review["platform"]),
            "sentiment": sentiments.get(review["sentiment"], review["sentiment"]),
            "categories": categories,
            "category": ", ".join(categories),
            "review_keywords": review.get("review_keywords") or [],
            "text": review.get("content", ""),
            "rating": rating,
            "rating_missing": rating is None,
            "has_reply": review.get("has_reply"),
        })
    return rows


REVIEWS = _load_reviews()
REVIEW_START = min(r["date"] for r in REVIEWS)   # 리뷰 데이터가 있는 첫날

STOP = ["레시피", "매뉴얼", "알려줘", "알려 줘", "보여줘", "보여 줘", "어떻게", "만드는", "만들어", "법", "방법",
        "좀", "뭐야", "있어", "찾아줘", "찾아", "어디", "어디서", "봐", "보는", "화면", "해줘", "렛시피", "요", "?", "!"]


def _norm(s):
    return re.sub(r"\s+", "", s.lower())


# 여러 메뉴에 공통으로 쓰이는 별칭: 단독 히트는 되묾 대상 (synonyms 규칙 1)
_alias_count = {}
for _r in RECIPES:
    for _a in set(_r.get("aliases", [])):
        _frag = _norm(_a)
        if len(_frag) >= 2:
            _alias_count[_frag] = _alias_count.get(_frag, 0) + 1
            if len(_frag) > 2:
                _alias_count[_frag[:-1]] = _alias_count.get(_frag[:-1], 0) + 1
COMMON_ALIAS_TERMS = {frag for frag, n in _alias_count.items() if n >= 2 and len(frag) >= 2}


def _bigrams(s):
    s = _norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def _score(query, candidates):
    """간단한 한국어 검색: 별칭 정확 일치 > 제목 포함 > 글자 2개 단위 겹침."""
    q = query
    for w in STOP:
        q = q.replace(w, " ")
    qn, qb = _norm(q), _bigrams(q)
    if not qn:
        return 0
    best = 0
    for c in candidates:
        cn = _norm(c)
        if not cn:
            continue
        if cn == qn:
            s = 10
        elif cn in qn and (len(cn) >= 3 or cn == qn):
            # 짧은 부분명(2자)은 검색어와 완전 일치할 때만 인정: '초코'가 민트초코프라페에 우연히 포함되는 무관 매칭 방지
            s = 6 + len(cn) / 20
        elif len(qn) >= 4 and qn in cn:
            s = 6
        else:
            cb = _bigrams(c)
            # 2자 후보는 bigram 집합이 1개라 100% 일치로 왜곡됨 → bigram 경로 제외 (별칭·제목 일치로만 인정)
            # bigram 1개 겹침(예: 민트초코↔초코라떼)은 무관 매칭일 수 있어 임계(1.5) 미만인 1.4로 고정
            overlap = len(qb & cb)
            s = 0 if len(cb) <= 1 else (1.4 if overlap == 1 else 5 * overlap / len(cb))
        # 별칭(후보 2번째 이후)은 검색어에 포함될 때 우선 인정: '라테'→카페라떼['라떼','라테'], '아아'→아이스 아메리카노['아아']
        # 2자 별칭은 검색어의 접두/접미일 때만 인정(아아·라테 등 줄임말), 부분 포함(민트초코 안의 초코)은 무시
        for c2 in candidates[1:]:
            c2n = _norm(c2)
            if c2n and c2n in qn and (len(c2n) >= 3 or qn.startswith(c2n) or qn.endswith(c2n)):
                # 공통 별칭(여러 메뉴에 같이 쓰는 '라떼' 등)은 확실한 지정이 아님 → 낮은 점수(2점).
                # 별칭을 뺀 나머지가 2자 이상 남으면(예: '오렌지라떼'에서 '라떼' 히트) 구체 요청이므로 별칭 히트 무효:
                # 없는 메뉴(오렌지라떼)를 기존 메뉴(카페라떼)로 대신 답하는 문제 방지 (synonyms 규칙 1)
                leftover = qn.replace(c2n, "")
                if len(leftover) >= 2 and c2n in qn[:len(c2n) + 0] or (c2n in qn and leftover.strip() and len(leftover) >= 2):
                    continue
                s = max(s, 7)
        best = max(best, s)
    return best


def path_for(menu_id, brand_id, **params):
    m = next(x for x in MENU if x["id"] == menu_id)
    p = m["path"].replace("{brandId}", str(brand_id))
    q = "&".join(f"{k}={quote(str(v))}" for k, v in params.items() if v not in (None, ""))
    return p + ("?" + q if q else "")


def resolve_date_range(text):
    """'어제', '지난주', '이번 달' 같은 말을 날짜 범위로."""
    t = _norm(text or "")
    special = _special_range(t)   # '지난주말'·'이번주말'은 '지난주'·'이번주'보다 먼저 본다
    if special:
        return special
    if "그제" in t or "그저께" in t:
        d = TODAY - timedelta(days=2); return d, d, "그제"
    if "어제" in t:
        d = TODAY - timedelta(days=1); return d, d, "어제"
    if "오늘" in t:
        return TODAY, TODAY, "오늘"
    if "지난주" in t or "저번주" in t:
        start = TODAY - timedelta(days=TODAY.weekday() + 7); return start, start + timedelta(days=6), "지난주"
    if "이번주" in t:
        return TODAY - timedelta(days=TODAY.weekday()), TODAY, "이번 주"
    if "지난달" in t or "저번달" in t:
        end = TODAY.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end, f"지난달({end.month}월)"
    if "이번달" in t:
        return TODAY.replace(day=1), TODAY, f"이번 달({TODAY.month}월)"
    # '최근 N일' = 오늘을 포함해 N일 (시작일·종료일 모두 포함이라 시작은 오늘 - (N-1)일)
    if "한달" in t or "30일" in t:
        return TODAY - timedelta(days=29), TODAY, "최근 30일"
    m = _RECENT_DAYS.search(t)
    if m and 1 <= int(m.group(1)) <= 366:
        days = int(m.group(1))
        return TODAY - timedelta(days=days - 1), TODAY, f"최근 {days}일"
    months = _month_range(t)
    if months:
        return months
    return TODAY - timedelta(days=6), TODAY, "최근 7일"   # '최근 일주일'·기간 언급 없음


# '9월', '10~11월', '10월부터 11월까지' (띄어쓰기 없앤 문장 기준).
# '10월 3주차', '10월 마지막 날', '11월 25일'처럼 달 안의 특정 날짜는 여기서 다루지 않는다(미지원 기간 안내).
_MONTH_RANGE = re.compile(r"(\d{1,2})월?(?:~|-|부터)(\d{1,2})월(?:까지)?")
_MONTH_ONE = re.compile(r"(?<!\d)(\d{1,2})월(?!(?:제)?\d|마지막|첫|둘째|셋째|넷째|다섯째|말|초|중순)")


def _month_start(month):
    year = TODAY.year if month <= TODAY.month else TODAY.year - 1
    return date(year, month, 1)


def _month_end(month):
    start = _month_start(month)
    nxt = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return min(nxt - timedelta(days=1), TODAY)


_MONTH_DAY = re.compile(r"(?<!\d)(\d{1,2})월(\d{1,2})일")
_MONTH_LAST = re.compile(r"(?<!\d)(\d{1,2})월(?:의)?(?:마지막날|마지막일|말일)")
_MONTH_FIRST = re.compile(r"(?<!\d)(\d{1,2})월(?:의)?(?:첫날|첫째날)")
_MONTH_WEEK = re.compile(r"(?<!\d)(\d{1,2})월(?:의)?(?:제)?(\d|첫|둘|셋|넷|다섯|마지막)(?:주차|째주|번째주|째주차|주)(?!년)")
_WEEK_ORDINAL = {"첫": 1, "둘": 2, "셋": 3, "넷": 4, "다섯": 5}
_RECENT_DAYS = re.compile(r"(?:최근|지난)(\d{1,3})일(?!차)")
_RECENT_WEEKS = re.compile(r"(?:최근|지난)(\d{1,2})주(?!차|째)")
_RECENT_YEARS = re.compile(r"최근(?:(\d)|일|한)년")
# 공휴일 연휴 (더미 데이터 연도 기준)
HOLIDAYS = {"추석": (date(2026, 9, 24), date(2026, 9, 26)), "설날": (date(2026, 2, 16), date(2026, 2, 18)),
            "설연휴": (date(2026, 2, 16), date(2026, 2, 18))}


def _special_range(t):
    """주말·연휴·'N월 마지막 날'·'N월 첫날'·'N월 N주차'·'최근 N주'·'최근 1년'."""
    if "주말" in t:
        last_sunday = TODAY - timedelta(days=(TODAY.weekday() + 1) % 7)
        if "지난주말" in t or "저번주말" in t:
            last_sunday = TODAY - timedelta(days=TODAY.weekday() + 1)
        start = last_sunday - timedelta(days=1)
        label = "지난 주말" if "지난주말" in t or "저번주말" in t else "주말"
        return start, last_sunday, label
    for name, (start, end) in HOLIDAYS.items():
        if name in t:
            return start, min(end, TODAY), f"{name.replace('연휴', '')} 연휴"
    m = _MONTH_LAST.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        start = _month_start(int(m.group(1)))
        nxt = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        day = nxt - timedelta(days=1)
        return day, day, f"{day.month}월 마지막 날"
    m = _MONTH_FIRST.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        day = _month_start(int(m.group(1)))
        return day, day, f"{day.month}월 첫날"
    m = _MONTH_WEEK.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        first = _month_start(int(m.group(1)))   # 1주차 = 1일이 들어 있는 주 (월~일), 달 안으로 자름
        last_day = date(first.year + (first.month == 12), first.month % 12 + 1, 1) - timedelta(days=1)
        if m.group(2) == "마지막":
            start = max(last_day - timedelta(days=last_day.weekday()), first)
            return start, min(last_day, TODAY), f"{first.month}월 마지막 주"
        week = _WEEK_ORDINAL.get(m.group(2)) or int(m.group(2))
        start = max(first - timedelta(days=first.weekday()) + timedelta(weeks=week - 1), first)
        end = min(start + timedelta(days=6 - start.weekday()), _month_end(first.month))
        if 1 <= week <= 6 and start.month == first.month and start <= end:
            return start, end, f"{first.month}월 {week}주차"
    m = _RECENT_WEEKS.search(t)
    if m and 1 <= int(m.group(1)) <= 52:
        weeks = int(m.group(1))
        return TODAY - timedelta(days=7 * weeks - 1), TODAY, f"최근 {weeks}주"
    m = _RECENT_YEARS.search(t)
    if m:
        years = int(m.group(1) or 1)
        return TODAY - timedelta(days=365 * years - 1), TODAY, f"최근 {years}년"
    return None


def _month_range(t):
    m = _MONTH_DAY.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        try:
            day = _month_start(int(m.group(1))).replace(day=int(m.group(2)))
            return day, day, f"{day.month}월 {day.day}일"
        except ValueError:
            pass
    m = _MONTH_RANGE.search(t)
    if m and 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 12:
        a, b = int(m.group(1)), int(m.group(2))
        return _month_start(a), _month_end(b), f"{a}~{b}월"
    m = _MONTH_ONE.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        month = int(m.group(1))
        return _month_start(month), _month_end(month), f"{month}월"
    return None


SHOP_TERMS = {_norm(name): name for name in SHOP_NAMES}
for _name in SHOP_NAMES:
    if _name.endswith("점") and len(_name) > 3:
        SHOP_TERMS.setdefault(_norm(_name[:-1]), _name)
    # '판교 지점', '신촌 매장' → 판교점·신촌점 (다른 매장 이름의 앞부분이면 제외: '홍대 매장'은 홍대점·홍대입구점 중 되묻기)
    _stem = _norm(_name[:-1]) if _name.endswith("점") else ""
    if _stem and not any(other != _name and _norm(other).startswith(_stem) for other in SHOP_NAMES):
        for _suffix in ("지점", "매장", "가게"):
            SHOP_TERMS.setdefault(_stem + _suffix, _name)
SHOP_PATTERN = re.compile("|".join(re.escape(term) for term in sorted(SHOP_TERMS, key=len, reverse=True)))
REGION_ALIASES = {
    **{region: region for region in REVIEW_REGIONS},
    **{region: region for region in ("서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "제주")},
    "충남": "충남", "충청남도": "충남", "충북": "충북", "충청북도": "충북",
    "전남": "전남", "전라남도": "전남", "전북": "전북", "전라북도": "전북", "전북특별자치도": "전북",
    "경남": "경남", "경상남도": "경남", "경북": "경북", "경상북도": "경북",
}
REGION_LABELS = "|".join(re.escape(label) for label in sorted(REGION_ALIASES, key=len, reverse=True))
REGION_CONTEXT = r"(?:매장|지점|가맹점|리뷰|후기|별점|평점|평판)"
REGION_SUFFIX = r"(?:특별자치도|특별자치시|특별시|광역시|시|도)?"
# '부산에서 지난달 리뷰'처럼 지역과 리뷰 사이에 기간이 끼어도 지역으로 본다 (띄어쓰기 없앤 문장 기준)
REGION_PERIODS = r"(?:어제|오늘|그제|지난주|이번주|저번주|지난달|이번달|저번달|최근\d+일|최근일주일|최근한달)"
REGION_PATTERN = re.compile(
    rf"({REGION_LABELS}){REGION_SUFFIX}"
    rf"(?=(?:지역|권역|에있는|에서|의)?{REGION_PERIODS}?{REGION_CONTEXT}|(?:과|와|이랑|랑|및|또는|[·/,])(?:{REGION_LABELS}))"
)


def find_shops(text):
    matches = SHOP_PATTERN.finditer(_norm(text or ""))
    return list(dict.fromkeys(SHOP_TERMS[match.group()] for match in matches))


def find_shop(text):
    matches = find_shops(text)
    if matches:
        return matches[0]
    # QSC 질문은 기존의 유일한 부분명 검색도 지원한다.
    normalized = _norm(text or "")
    prefixes = [name for name in SHOP_NAMES if _norm(name)[:2] in normalized and _norm(name)[:2] not in ("가맹", "직영")]
    return prefixes[0] if len(prefixes) == 1 else None


def find_review_regions(text):
    regions = list(dict.fromkeys(REGION_ALIASES[m.group(1)] for m in REGION_PATTERN.finditer(_norm(text or ""))))
    if regions:
        return regions
    return re.findall(rf"(?<![가-힣])([가-힣]{{2,8}})\s*(?:지역|권역)\s*{REGION_CONTEXT}", text or "")


def unrecognized_review_shop(text):
    candidates = re.findall(
        r"(?<![가-힣])([가-힣]{2,}점)(?:의|에서)?\s*(?=매장|지점|리뷰|후기|별점|평점)",
        text,
    )
    return next((candidate for candidate in candidates if not find_shops(candidate)), None)


# ---------------- 없는 매장명 → 후보 안내 ----------------
# 말한 매장명이 등록돼 있지 않으면, 이름이 겹치는 매장을 후보로 보여주고 되묻는다.
# 예) '부산점' → 부산서면점 / '홍대'(점 없이) → 홍대입구점·홍대점
SHOP_GENERIC_WORDS = ("가맹", "직영", "매장", "지점", "본점", "전체", "우리")
SHOP_CANDIDATE_LIMIT = 5   # 후보는 최대 5개까지만 보여준다


def _matching_shops(word):
    stem = _norm(word or "")
    if stem.endswith("점"):
        stem = stem[:-1]
    if len(stem) < 2 or stem in SHOP_GENERIC_WORDS:
        return []
    names = [name for name in SHOP_NAMES if stem in _norm(name)]
    return sorted(names, key=lambda name: not _norm(name).startswith(stem))   # 앞부분이 같은 매장 먼저


def shop_candidates(word):
    """등록되지 않은 매장명과 이름이 겹치는 등록 매장 목록(최대 5개). 겹치는 게 없으면 []."""
    return _matching_shops(word)[:SHOP_CANDIDATE_LIMIT]


def find_unknown_shop(text):
    """질문 속 매장 이름이 등록 매장과 맞지 않으면 (말한 이름, 후보 목록)을, 문제가 없으면 None을 돌려준다.
    리뷰·QSC 질문이 같이 쓴다. 후보 1개 → 그 매장으로 바로 조회 / 2개 이상 → 되묻기 / 0개 → 매장명 확인 요청.
    1) 'OO점'인데 등록 매장이 아님 → 이름이 겹치는 매장이 후보
    2) '홍대'처럼 '점' 없이 썼는데 2곳 이상에 걸림 → 그 매장들이 후보 (지역 이름은 제외: '부산 매장'은 지역 필터)
    """
    text = text or ""
    if find_shops(text):
        return None
    for match in re.finditer(r"(?<![가-힣])([가-힣]{2,}점)(?![가-힣])", text):
        candidates = shop_candidates(match.group(1))
        if candidates:
            return match.group(1), candidates
    unknown = unrecognized_review_shop(text)
    if unknown:
        return unknown, []
    for match in re.finditer(r"(?<![가-힣])([가-힣]{2,}?)(?=\s|$|매장|지점|리뷰|후기|별점|평점|의\s|에서)", text):
        word = match.group(1)
        if word in REGION_ALIASES:
            continue
        if len(_matching_shops(word)) >= 2:
            return word, shop_candidates(word)
    return None


# ---------------- 임베딩 점수 (뜻이 비슷한지) ----------------
# 임베딩 점수: 후보들 중 '상대적으로' 얼마나 가까운지를 0~6점으로 바꾼다.
# (모델마다 유사도 값의 범위가 달라서 절대값 대신 1등과 중간값 사이 위치를 쓴다.)
# 최종 점수 = 키워드 점수 + 임베딩 점수. 이름이 정확히 맞으면 키워드(10점)가 이기고,
# 단어가 달라도 뜻이 가장 가까운 후보는 임베딩 점수로 살아난다.
def _emb_scores(name, build, query, query_vector=None):
    if not E.available():
        return {}
    if query_vector is None:
        query_vector = E.encode_query(query)
    raw = E.index(name, build).scores(query_vector)
    vals = sorted(raw.values())
    top, mid = vals[-1], vals[len(vals) // 2]
    if top - mid < 1e-6:
        return {}
    return {k: max(0.0, (v - mid) / (top - mid)) ** 2 * 6 for k, v in raw.items()}


def _kw(score, emb):
    """임베딩을 쓸 때 키워드 점수 조정: 약한 겹침(3점 미만)은 잡음이라 버리고, 강한 일치는 절반 무게로 더한다."""
    if not emb:
        return score
    return score * 0.5 if score >= 3 else 0.0


def _recipe_texts():
    keys, texts = [], []
    for r in RECIPES:
        for t in [r["title"], *r["aliases"], f'{r["title"]} 재료: {", ".join(r["ingredients"])}',
                  f'{r["category1"]} {r["category2"]} {r["title"]}']:
            keys.append(r["id"]); texts.append(t)
    return keys, texts


def _manual_texts():
    keys, texts = [], []
    for m in MANUALS:
        fields = [m["title"], f'{m["category1"]} {m["category2"]} {m["title"]}',
                  *m.get("aliases", []), *m["body"]]
        if description := m.get("search_description"):
            fields.extend(text.strip() for text in description.split('·') if text.strip())
        for text in fields:
            keys.append(m["id"])
            texts.append(text)
    return keys, texts


def _menu_texts():
    keys, texts = [], []
    for m in MENU:
        for t in [m["name"], m["desc"], *m["keywords"]]:
            keys.append(m["id"]); texts.append(t)
    return keys, texts


# ---------------- 도구 1: 매뉴얼·레시피 검색 ----------------
_DOCUMENT_ROWS = {"recipe": RECIPES, "manual": MANUALS}
_DOCUMENT_INDEX_BUILDERS = {"recipe": _recipe_texts, "manual": _manual_texts}
_DOCUMENT_DESCRIPTION = re.compile(r"할때|하기전|기전에|들어[가간]|어떻게|해야|순서|말고|대신|하는절차|뭐있")
_NEGATED_DOCUMENT = re.compile(r"말고|대신|에없는|외에")
_OTHER_BRAND = re.compile(r"(?:다른|타)\s*(?:브랜드|본사)")
_DOCUMENT_EDIT = re.compile(r"(?:레시피|매뉴얼).*(?:바꿔|수정해|삭제해|등록해)")
_MISSING_RECIPE_VARIANTS = {"차가운라떼", "아이스라떼", "아이스카페라떼", "카페라떼ice"}
_INGREDIENT_QUESTION = re.compile(r"^([가-힣]{1,12}?)(?:이|가)?들어간음료(?:뭐있어|뭐가있어)?$")


def is_recipe_ingredient_query(query):
    return bool(_INGREDIENT_QUESTION.fullmatch(N.document_subject(query)[0]))


def _build_document_names():
    names = defaultdict(list)
    for kind, rows in _DOCUMENT_ROWS.items():
        for row in rows:
            title = re.sub(r"\s*\((?:내부|출시 예정)\)$", "", row["title"])
            terms = (title, row["title"], *row.get("aliases", []))
            if kind == "recipe" and row["label"] == "신메뉴":
                terms += (row["label"],)
            keys = {N.document_subject(term)[0] for term in terms}
            for key in keys - {""}:
                names[key].append((kind, row))
    return names


_DOCUMENT_NAMES = _build_document_names()


def has_exact_public_document(query, kind):
    subject, requested_kind, _ = N.document_subject(query)
    if not subject or (requested_kind and requested_kind != kind):
        return False
    if _OTHER_BRAND.search(query) or _DOCUMENT_EDIT.search(query):
        return False
    matches = [(category, row) for category, row in _DOCUMENT_NAMES.get(subject, ()) if category == kind]
    return len(matches) == 1 and matches[0][1]["is_public"]


def correct_recipe_request(query):
    """등록명이 단일 공개 레시피를 가리킬 때 제조 요청어만 교정한다."""
    words = query.split()
    for i in range(len(words) - 1, 0, -1):
        name = "".join(words[:i]).lower()
        matches = _DOCUMENT_NAMES.get(name)
        if not matches:
            continue
        kind, row = matches[0]
        if len(matches) != 1 or kind != "recipe" or not row["is_public"] or name in N.GENERIC_MENU_TERMS:
            return query
        request = N.recipe_request_correction(" ".join(words[i:]).rstrip("?.!…").split())
        return " ".join([*words[:i], request]) if request else query
    return query


_DOCUMENT_ANCHORS = [
    (re.compile(r"(?<![가-힣a-z0-9])" + r"\s*".join(map(re.escape, name))
                + r"(?:에서|에는|에|은|는|이|가|을|를|의|도)?(?![가-힣a-z0-9])", re.IGNORECASE), matches)
    for name, matches in _DOCUMENT_NAMES.items()
    if len(name) >= 3 and name not in N.GENERIC_MENU_TERMS
]


def _document_anchors(query, subject):
    if (not _DOCUMENT_DESCRIPTION.search(subject) or _NEGATED_DOCUMENT.search(subject)
            or N.has_document_label(subject)):
        return set()
    return {(kind, row["id"]) for pattern, matches in _DOCUMENT_ANCHORS if pattern.search(query)
            for kind, row in matches if row["is_public"]}


_MANUAL_TOPICS = {
    row["id"]: (
        {N.manual_topic(t) for t in (row["title"], row["category2"], *row.get("aliases", []))},
        {N.manual_topic(t) for t in row["body"]},
    )
    for row in MANUALS if row["is_public"]
}


def _manual_topic_matches(query, requested_kind, subject):
    """제목이 아닌 업무 질문은 매뉴얼의 분류·별칭·본문으로 근거를 찾는다."""
    if requested_kind or not N.is_manual_task(query) or _NEGATED_DOCUMENT.search(subject):
        return {}
    topic = N.manual_topic(query)
    if len(topic) < 2:
        return {}
    matches = {}
    for id_, (titles, body) in _MANUAL_TOPICS.items():
        if topic in titles:
            matches[id_] = 2
        elif any(topic in term for term in titles | body):
            matches[id_] = 1
    return matches


def document_intent(query):
    subject, requested_kind, _ = N.document_subject(query)
    if requested_kind and subject:
        return requested_kind
    matches = _DOCUMENT_NAMES.get(subject, ())
    kinds = {kind for kind, _ in matches}
    if len(kinds) == 1:
        return next(iter(kinds))
    if subject in _MISSING_RECIPE_VARIANTS or N.coffee_type(subject) or _INGREDIENT_QUESTION.fullmatch(subject):
        return "recipe"
    if _manual_topic_matches(query, requested_kind, subject):
        return "manual"
    anchored_kinds = {kind for kind, _ in _document_anchors(query, subject)}
    if len(anchored_kinds) == 1:
        return next(iter(anchored_kinds))
    return None


def _document_hit(kind, row, brand_id, sizes=()):
    title = row["title"]
    if not row["is_public"]:
        return {"kind": kind, "title": title, "private": True}
    result = {"kind": kind, "id": row["id"], "title": title,
              "category": f'{row["category1"]} > {row["category2"]}', "label": row["label"]}
    if kind == "recipe":
        result.update(ingredients=row["ingredients"], steps=row["steps"], sizes_unavailable=list(sizes),
                      path=path_for(kind, brand_id, keyword=title, id=row["id"]))
    else:
        result.update(body=row["body"], path=path_for(kind, brand_id, id=row["id"]))
    return result


def document_scores(query_vector, kind):
    """공개 문서 ID별 원본 코사인 유사도. 평가 스크립트와 검색에서 같은 점수를 쓴다."""
    rows = _DOCUMENT_ROWS[kind]
    raw = E.index(kind, _DOCUMENT_INDEX_BUILDERS[kind]).scores(query_vector)
    return {row["id"]: raw[row["id"]] for row in rows if row["is_public"]}


_BODY_GENERIC_WORDS = {"가게", "매장", "업무", "마감", "오픈", "관리", "확인", "청소", "세척", "절차", "처리", "기준"}


_MANUAL_DETAIL_TYPES = (
    ("희석 비율·농도", r"희석|희석비|배합비|농도|몇\s*배|비율|\d\s*%", r"\d+(?:\.\d+)?\s*%|\d+\s*[:：]\s*\d+"),
    ("횟수·주기", r"몇\s*(?:번|회)|얼마나\s*자주|주기|빈도|며칠에\s*한\s*번", r"(?:일|주|월|년)\s*\d+\s*회|\d+\s*(?:일|주|개월)마다"),
    ("온도", r"몇\s*도|온도.{0,10}(?:기준|얼마|몇)|\d\s*(?:℃|°C)", r"\d\s*(?:℃|°C)"),
    ("시간", r"얼마\s*동안|얼마나\s*(?:오래|담가|예열)|몇\s*(?:초|분|시간)|소요\s*시간|\d+\s*(?:초|분|시간)(?![가-힣])",
     r"\d+(?:\.\d+)?\s*(?:초|분|시간)(?![가-힣])"),
)
_MANUAL_MATERIAL = re.compile(r"소독액|소독제|락스|알코올|찬물|냉수|뜨거운\s*물|열탕")


# 같은 단위라도 다른 작업에 적힌 값은 근거로 사용하지 않는다.
_MANUAL_ACTIONS = (
    r"예열", r"소독", r"세척|청소|닦", r"기록|기입", r"보관", r"희석", r"대기", r"분해|분리",
)


def _body_common_words(query_words, item):
    words = set(re.findall(r"[가-힣]{2,}", item)) - _BODY_GENERIC_WORDS
    return {word for word in words if any(query_word.startswith(word) for query_word in query_words)}


def manual_detail(query, hit, query_vector=None):
    """관련 매뉴얼을 찾은 뒤, 요청한 종류의 기준을 뒷받침하는 본문 항목을 찾는다."""
    details = [(label, value) for label, question, value in _MANUAL_DETAIL_TYPES if re.search(question, query)]
    materials = _MANUAL_MATERIAL.findall(query)
    if not details and not materials:
        return None

    label = "·".join([name for name, _ in details] + (["사용 조건"] if materials else []))
    subject_words = re.findall(r"[가-힣]{2,}", query)
    actions = [action for action in _MANUAL_ACTIONS if re.search(action, query)]
    title_matches = {
        word for word in re.findall(r"[가-힣]{2,}", hit["title"])
        if any(query_word.startswith(word) for query_word in subject_words)
    }
    candidates = []
    for index, item in enumerate(hit["body"]):
        common = _body_common_words(subject_words, item)
        if not all(re.search(value, item) for _, value in details):
            continue
        if not all(re.search(action, item) for action in actions):
            continue
        # 본문에 작업 대상이 생략된 경우 제목으로 보완하되 같은 작업이 본문에도 있어야 한다.
        if not common and not (title_matches and actions):
            continue
        if not all(_norm(material) in _norm(item) for material in materials):
            continue
        candidates.append((len(common), index, item))
    if not candidates:
        return label, []
    if not any(candidate[0] for candidate in candidates):
        return label, [candidate[2] for candidate in candidates]

    if query_vector is not None and E.MODEL_NAME == E.SROBERTA:
        scores = _manual_body_index().scores(query_vector)
        candidates.sort(key=lambda candidate: (candidate[0], scores.get((hit["id"], candidate[1]), -1)), reverse=True)
    else:
        candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    return label, [candidates[0][2]]


def _manual_body_index():
    return E.index("manual_body", lambda: tuple(zip(*(
        ((row["id"], i), item)
        for row in MANUALS if row["is_public"]
        for i, item in enumerate(row["body"])
    ))))


def _manual_body_hit(query, subject, query_vector, brand_id):
    phase = N.operating_phase(subject)
    _, separator, task = query.rpartition("때 ")
    focus = task if separator and len(task.split()) >= 3 and not N.is_checklist_prompt(task) else query
    if focus != query and not phase:
        query_vector = E.encode_query(focus)
    query_words = re.findall(r"[가-힣]{2,}", focus)
    requested_operations = set(re.findall(r"(?<![가-힣])(?:분해|분리|배선|기판|수리|교체|희석)", focus))
    manuals = {
        row["id"]: row for row in MANUALS if row["is_public"]
        and (not phase or row["category2"] != "오픈·마감" or phase in row["title"])
    }

    matches = {}
    for (id_, index), score in _manual_body_index().scores(query_vector).items():
        if id_ not in manuals:
            continue
        item = manuals[id_]["body"][index]
        if any(operation not in item for operation in requested_operations):
            continue
        # 일반적인 절차 표현만 겹치면 본문이 실제 작업을 뒷받침한다고 볼 수 없다.
        common = _body_common_words(query_words, item)
        gate = "manual_body_multiple" if len(common) >= 2 else "manual_body"
        if phase and manuals[id_]["category2"] == "오픈·마감" and focus != query:
            gate = "manual_body_phased"
        if not common or not E.passes_gate({id_: score}, gate):
            continue
        if id_ not in matches or score > matches[id_][0]:
            matches[id_] = score, item

    scores = {id_: match[0] for id_, match in matches.items()}
    if not E.passes_gate(scores, "manual_body_multiple"):
        return None
    id_ = max(scores, key=scores.get)
    return {**_document_hit("manual", manuals[id_], brand_id), "body_evidence": matches[id_][1]}


def _ingredient_names(ingredient):
    word = ingredient.partition(" ")[0]
    base = re.sub(r"(?:청|시럽|퓨레|퓌레|파우더|원액|분말|소스)$", "", word)
    return {word, base} - {""}


_RECIPE_FLAVOR_TERMS = {
    name for row in RECIPES for ingredient in row["ingredients"] for name in _ingredient_names(ingredient)
    if len(name) >= 2 and not ingredient.startswith(("얼음", "뜨거운 물"))
}


def _recipe_group_result(subject, brand_id, sizes):
    """재료 또는 온도로 요청한 범위에 맞는 등록 음료를 찾는다."""
    ingredient = _INGREDIENT_QUESTION.fullmatch(subject)
    if ingredient:
        name = ingredient.group(1)
        titles = [
            row["title"] for row in RECIPES
            if row["is_public"] and row["category1"] == "음료"
            and any(name in _ingredient_names(item) for item in row["ingredients"])
        ]
        return {"kind": "recipe", "matched_ingredient": name, "candidates": titles} if titles else None

    coffee = N.coffee_type(subject)
    if not coffee:
        return None
    family, temperature = coffee
    rows = [
        row for row in RECIPES if row["is_public"] and row["category2"] == "커피"
        and (family == "커피" or family in row["title"])
        and (temperature is None or any(item.startswith("얼음") for item in row["ingredients"]) == (temperature == "cold"))
    ]
    return _coffee_result(rows, brand_id, sizes)


def _coffee_result(rows, brand_id, sizes):
    if len(rows) == 1:
        return _document_hit("recipe", rows[0], brand_id, sizes)
    if rows:
        return {"kind": "recipe", "uncertain": True, "candidates": [row["title"] for row in rows]}
    return None


_TEMPERATURE_MODIFIERS = {
    "cold": ("차가운", "얼음을 넣어 차게 내는", "시원한 상태", "찬 상태", "얼음을 넣은", "냉장 상태"),
    "hot": ("뜨거운", "따뜻한 온도", "따뜻한 상태", "뜨거운 물로 만드는", "보온 상태", "온기가 남아 있는", "온"),
}
_TEMPERATURE_LABELS = [label for label, phrases in _TEMPERATURE_MODIFIERS.items() for _ in phrases]
_TEMPERATURE_TEXTS = [phrase for phrases in _TEMPERATURE_MODIFIERS.values() for phrase in phrases]


def _semantic_coffee_result(modifier, query_vector, brand_id, sizes):
    """한정된 커피 분류의 온도 수식어와 전체 질문을 각기 비교한다."""
    index = E.index("coffee_temperature", lambda: (
        _TEMPERATURE_LABELS, [f"{phrase} 커피" for phrase in _TEMPERATURE_TEXTS],
    ))
    scores = index.scores(query_vector)
    if not E.passes_gate(scores, "coffee_temperature"):
        scores = index.scores(E.encode_query(f"{modifier} 커피"))
    if max(scores.values()) < 0.70:
        return None
    temperature = max(scores, key=scores.get)

    modifier_scores = E.index("temperature_modifier", lambda: (_TEMPERATURE_LABELS, _TEMPERATURE_TEXTS)).scores(
        E.encode_query(modifier)
    )
    short = len(modifier.split()) == 1 and len(modifier) <= 3
    # 복합 수식어는 뒤에서 커피를 꾸미는 용언형이고 온도 근거가 뚜렷해야 한다.
    terminal = modifier[-1]
    attributive = "가" <= terminal <= "힣" and ((ord(terminal) - ord("가")) % 28 == 4
        or modifier.endswith(("을", "할", "실")))
    if (max(modifier_scores, key=modifier_scores.get) != temperature
            or not E.passes_gate(modifier_scores, "temperature_modifier" if short else "temperature_phrase")
            or (not short and not attributive)
            or (not E.passes_gate(scores, "coffee_temperature")
                and not (short and scores[temperature] >= 0.80
                         and E.passes_gate(modifier_scores, "temperature_phrase")))):
        return None
    ingredient_prefix = "얼음" if temperature == "cold" else "뜨거운 물"
    rows = [
        row for row in RECIPES if row["is_public"] and row["category2"] == "커피"
        and any(ingredient.startswith(ingredient_prefix) for ingredient in row["ingredients"])
    ]
    return _coffee_result(rows, brand_id, sizes)


# 메뉴 이름 일부로 찾을 때 함께 와도 되는 말 ('시원한 레몬 음료' → 레몬 + 꾸미는 말)
_MENU_FILLER = re.compile(r"시원한|차가운|따뜻한|뜨거운|아이스|핫|달달한|달콤한|상큼한|새콤한|진한|음료|메뉴|마실것|마실거|"
                          r"들어간|들어가는|종류|제조법|만드는법|만드는방법|만들기|레시피|좀|거|것|[는은을를의]")


def _menu_term_hit(query, brand_id, sizes=()):
    """'시원한 레몬 음료'처럼 메뉴 이름·별칭 일부와 꾸미는 말만 있으면 그 메뉴.
    다른 낱말이 남으면('민트초코 프라페', '오렌지라떼') 비슷한 메뉴로 대신 답하지 않는다."""
    subject = _norm(query)
    found = []
    for row in RECIPES:
        if not row["is_public"]:
            continue
        for term in {_norm(row["title"]), *(_norm(a) for a in row.get("aliases", []))}:
            if len(term) >= 2 and term in subject and not _MENU_FILLER.sub("", subject.replace(term, "", 1)):
                found.append((len(term), row))
    if not found:
        return None
    best = max(length for length, _ in found)
    rows = list({row["id"]: row for length, row in found if length == best}.values())
    if len(rows) == 1:
        return _document_hit("recipe", rows[0], brand_id, sizes)
    return {"kind": "recipe", "uncertain": True, "candidates": [row["title"] for row in rows]}


def search_docs(query, kind="any", brand_id=298, limit=3, role=DEFAULT_ROLE, query_vector=None, *, allow_uncertain_intent=False):
    """등록 이름으로 찾고, 못 찾으면 동의어로 한 번 더, 그래도 없으면 메뉴 이름 일부로 찾는다."""
    hits = _search_docs_once(query, kind, brand_id, limit, role, query_vector, allow_uncertain_intent=allow_uncertain_intent)
    if hits:
        return hits
    alt = N.doc_synonyms(query)
    if alt:
        hits = _search_docs_once(alt, kind, brand_id, limit, role, None, allow_uncertain_intent=allow_uncertain_intent)
        if hits:
            return hits
    if kind in ("any", "recipe"):
        hit = _menu_term_hit(query, brand_id, N.document_subject(query)[2])
        if hit:
            return [hit]
    return []


def _search_docs_once(query, kind="any", brand_id=298, limit=3, role=DEFAULT_ROLE, query_vector=None, *, allow_uncertain_intent=False):
    """등록 이름을 확인하고, 설명형 질문에만 원본 유사도 기준을 적용한다."""
    if limit <= 0:
        return []
    subject, requested_kind, sizes = N.document_subject(query)
    if requested_kind and kind not in ("any", requested_kind):
        return []
    kind = requested_kind or kind
    if _OTHER_BRAND.search(query):
        return [{"kind": kind, "out_of_scope": True}]
    if _DOCUMENT_EDIT.search(query):
        return [{"kind": kind, "edit_unavailable": True}]
    if kind in ("any", "recipe") and subject in _MISSING_RECIPE_VARIANTS:
        return [{"kind": "recipe", "title": "카페라떼", "variant_unavailable": "아이스", "sizes_unavailable": list(sizes)}]
    matches = [(name, row) for name, row in _DOCUMENT_NAMES.get(subject, ()) if kind in ("any", name)]
    term, candidates = N.generic_menu_candidates(query) if kind != "manual" else (None, [])
    if term == subject:
        return [{"kind": "recipe", "uncertain": True, "title": subject, "candidates": candidates}]
    if len(matches) == 1:
        name, row = matches[0]
        return [_document_hit(name, row, brand_id, sizes)]
    if len(matches) > 1:
        return [{"kind": kind, "uncertain": True, "title": subject,
                 "candidates": [row["title"] for _, row in matches if row["is_public"]]}]
    if requested_kind and len(subject) >= 2:   # 제목 일부만 말한 경우: '머신 청소 매뉴얼' → 에스프레소 머신 청소
        partial = [row for row in _DOCUMENT_ROWS[requested_kind] if row["is_public"] and (
            (len(subject) >= 3 and subject in N.document_subject(row["title"])[0])
            or subject in re.split(r"[\s·]+", row["title"]))]
        if len(partial) == 1:
            return [_document_hit(requested_kind, partial[0], brand_id, sizes)]
    if requested_kind == "manual" and subject:
        category_matches = [
            row for row in MANUALS if row["is_public"]
            and any(subject == N.document_subject(row[field])[0] for field in ("category1", "category2"))
        ]
        # 같은 대분류 안에서는 제목의 독립된 단어와 일치하는 후보를 우선한다.
        title_matches = [row for row in category_matches if subject in {
            N.document_subject(word)[0] for word in row["title"].split()
        }]
        category_matches = title_matches or category_matches
        if len(category_matches) == 1:
            return [_document_hit("manual", category_matches[0], brand_id)]
        if category_matches:
            return [{"kind": "manual", "uncertain": True, "title": subject,
                     "candidates": [row["title"] for row in category_matches]}]
    if kind in ("any", "recipe") and (group := _recipe_group_result(subject, brand_id, sizes)):
        return [group]

    anchors = _document_anchors(query, subject)
    manual_topics = _manual_topic_matches(query, requested_kind, subject) if kind != "recipe" else {}
    semantic_manual = kind in ("any", "manual") and requested_kind is None and not N.has_document_label(subject)
    coffee_subject = subject.removesuffix("제조").removesuffix("는").removesuffix("를")
    coffee_modifier = coffee_subject[:-len("커피")] if coffee_subject.endswith("커피") else ""
    # 일반 커피의 수식어를 비교한다. 추가 재료가 붙은 요청은 등록 이름 확인을 따른다.
    modifier_words = query.rpartition("커피")[0].split()
    semantic_coffee = (
        kind in ("any", "recipe") and bool(coffee_modifier) and subject.endswith(("커피", "커피는", "커피를"))
        and bool(modifier_words)
        and not any(term in coffee_modifier for term in _RECIPE_FLAVOR_TERMS)
    )
    if _NEGATED_DOCUMENT.search(subject):
        semantic_manual = semantic_coffee = False
    if (anchors or manual_topics or semantic_manual or semantic_coffee) and E.MODEL_NAME == E.SROBERTA and E.available():
        if query_vector is None:
            query_vector = E.encode_query(query)
        modifier = " ".join(modifier_words) if len(modifier_words) > 1 else coffee_modifier
        if semantic_coffee and (group := _semantic_coffee_result(modifier, query_vector, brand_id, sizes)):
            return [group]
        if anchors or manual_topics or semantic_manual:
            scores = {
                (name, id_): score for name in _DOCUMENT_ROWS if kind in ("any", name)
                for id_, score in document_scores(query_vector, name).items()
            }
            phase = N.operating_phase(subject)
            if phase:
                scores = {key: score for key, score in scores.items() if key[0] != "manual" or any(
                    row["id"] == key[1] and (row["category2"] != "오픈·마감" or phase in row["title"])
                    for row in MANUALS)}
            if scores:
                best_kind, best_id = max(scores, key=scores.get)
                has_evidence = (best_kind, best_id) in anchors or (best_kind == "manual" and best_id in manual_topics)
                accepted = has_evidence and E.passes_gate(scores, best_kind)
                if not accepted and semantic_manual and best_kind == "manual" and E.passes_gate(scores, "manual_semantic"):
                    intent, _, intent_scores = E.classify_intent(query_vector)
                    accepted = intent == "manual" and (
                        E.passes_gate(intent_scores, "intent") or (
                            allow_uncertain_intent and E.passes_gate(intent_scores, "manual_intent_recovery")
                            and E.passes_gate(scores, "manual_recovery")))
                    if allow_uncertain_intent and E.passes_gate(scores, "manual_recovery"):
                        accepted = accepted or (intent_scores["manual"] >= 0.49
                                                and intent_scores[intent] - intent_scores["manual"] <= 0.10)
                if not accepted and semantic_manual and phase and best_kind == "manual":
                    row = next(row for row in MANUALS if row["id"] == best_id)
                    accepted = (row["category2"] == "오픈·마감" and phase in row["title"]
                                and N.is_manual_task(query) and E.passes_gate(scores, "manual_phase"))
                if accepted and best_kind == "manual":
                    _, separator, task = query.rpartition("때 ")
                    # 상황과 작업을 함께 물으면 작업 내용도 매뉴얼 범위에 맞아야 한다.
                    if separator and len(task.split()) >= 3 and not N.is_checklist_prompt(task):
                        task_vector = E.encode_query(task)
                        task_scores = document_scores(task_vector, best_kind)
                        accepted = task_scores[best_id] >= E.MANUAL_TASK_MIN_SIM
                        if allow_uncertain_intent or not has_evidence:
                            accepted = (max(task_scores, key=task_scores.get) == best_id
                                        and E.passes_gate(task_scores, "manual_task_recovery"))
                if accepted:
                    row = next(row for row in _DOCUMENT_ROWS[best_kind] if row["id"] == best_id)
                    return [_document_hit(best_kind, row, brand_id, sizes)]
    if manual_topics:
        best = max(manual_topics.values())
        ids = [id_ for id_, score in manual_topics.items() if score == best]
        if len(ids) == 1:
            row = next(row for row in MANUALS if row["id"] == ids[0])
            return [_document_hit("manual", row, brand_id)]
    if semantic_manual and query_vector is not None:
        hit = _manual_body_hit(query, subject, query_vector, brand_id)
        if hit:
            return [hit]
    return []


_PRIVATE_GENERIC = re.compile(r"\(.*?\)|\d+|가맹점|매장|매뉴얼|레시피|가이드|문서|관리")


def private_document(query):
    """비공개 문서 이름(일부)을 말하면 그 문서, 아니면 None. '원가 정책 문서 열어줘' → 2027 가맹점 원가 정책 (내부)"""
    q = _norm(query)
    for kind, rows in _DOCUMENT_ROWS.items():
        for row in rows:
            if row["is_public"]:
                continue
            core = _norm(_PRIVATE_GENERIC.sub(" ", row["title"]))
            if len(core) >= 3 and core in q:
                return {"kind": kind, "title": row["title"]}
    return None


# ---------------- 도구 2: 리뷰 집계 ----------------
_TOPIC_TEXT = {category: re.compile(pattern) for category, pattern in N.REVIEW_TOPICS}


def _mentions(category, review):
    """리뷰 분류에 없어도 본문·키워드에 주제 단어가 있으면 그 주제 리뷰로 본다 ('포장 주문 한 잔 받기까지 18분')."""
    pattern = _TOPIC_TEXT.get(category)
    words = " ".join([review.get("text") or "", *review.get("selected_keywords", []), *review.get("review_keywords", [])])
    return bool(pattern and pattern.search(words))

def get_review_stats(date_from, date_to, shop=None, brand_id=298, *, region=None, shops=None,
                     sentiment=None, exclude_sentiment=None, platform=None, rating=None,
                     rating_min=None, rating_max=None, has_reply=None, category=None):
    targets = None
    if shop or shops is not None:
        targets = list(dict.fromkeys(([shop] if shop else []) + (shops or [])))
    scope = {"region": region, "shops": (",".join(targets) or ",") if targets is not None else None,
             "sentiment": sentiment, "exclude_sentiment": exclude_sentiment, "platform": platform,
             "rating": rating, "rating_min": rating_min, "rating_max": rating_max, "category": category,
             "has_reply": str(has_reply).lower() if has_reply is not None else None}
    rows = [
        r for r in REVIEWS
        if date_from <= r["date"] <= date_to
        and (region is None or region == r["region"])
        and (targets is None or r["shop"] in targets)
        and (sentiment is None or r["sentiment"] == sentiment)
        and (exclude_sentiment is None or r["sentiment"] != exclude_sentiment)
        and (platform is None or r["platform"] == platform)
        and (rating is None or r["rating"] == rating)
        and (rating_min is None or (r["rating"] is not None and r["rating"] >= rating_min))
        and (rating_max is None or (r["rating"] is not None and r["rating"] <= rating_max))
        and (has_reply is None or r["has_reply"] is has_reply)
        and (category is None or category in r["categories"] or _mentions(category, r))
    ]
    by_shop = defaultdict(list)
    for r in rows:
        by_shop[r["shop"]].append(r)
    ranking = []
    for s, rs in by_shop.items():
        neg = [r for r in rs if r["sentiment"] == "부정"]
        ratings = [r["rating"] for r in rs if r["rating"] is not None]
        issues = Counter(category for r in neg for category in r["categories"]).most_common(3)
        reply_statuses = [r["has_reply"] for r in neg if r["has_reply"] is not None]
        ranking.append({
            "shop": s, "store_id": rs[0]["store_id"], "reviews": len(rs),
            "rated_count": len(ratings), "rating_missing": len(rs) - len(ratings),
            "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "avg_ai_score": round(sum(r["ai_score"] for r in rs) / len(rs), 2),
            "negative": len(neg), "top_issues": [category for category, _ in issues[:2]],
            "issue_counts": dict(issues),
            "unanswered_negative": reply_statuses.count(False) if reply_statuses else None,
            "sample_negative": [r["text"] for r in neg[:3]],
            "path": path_for("review_by_shop", brand_id, start=date_from, end=date_to, shop=s, **scope),
        })
    ranking.sort(key=lambda r: (
        r["avg_rating"] is None,
        r["avg_rating"] if r["avg_rating"] is not None else r["avg_ai_score"],
        -r["negative"],
    ))
    # 등록되지 않은 매장명이 들어오면 후보를 함께 돌려줘서 AI 모드도 되물을 수 있게 한다.
    unknown_shops = [{"name": name, "candidates": shop_candidates(name)}
                     for name in (targets or []) if name not in SHOP_NAMES]
    ratings = [row["rating"] for row in rows if row["rating"] is not None]
    return {"period": f"{date_from} ~ {date_to}", "total_reviews": len(rows), "worst_first": ranking,
            "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None, "rated_count": len(ratings),
            "unknown_shops": unknown_shops,
            "latest_rows": [{"shop": r["shop"], "date": r["date"], "rating": r["rating"], "text": r["text"],
                             "sentiment": r["sentiment"]}
                            for r in sorted(rows, key=lambda r: r["date"], reverse=True)[:10]],
            "filters": {**scope, "shops": targets, "has_reply": has_reply},
            "screen_path": path_for("review_by_shop", brand_id, start=date_from, end=date_to, **scope)}


# ---------------- 도구 3: QSC 결과 ----------------
CAT_NAME = {"Q": "품질(Q)", "S": "서비스(S)", "C": "청결(C)"}


SHOP_REGION = {s["name"]: s.get("region") for s in SHOPS}


def get_qsc_results(shop=None, brand_id=298, region=None):
    latest = {}
    for q in sorted(QSC, key=lambda x: x["date"]):
        if region is None or SHOP_REGION.get(q["shop"]) == region:
            latest[q["shop"]] = q
    rows = [latest[shop]] if shop in latest else [] if shop else list(latest.values())
    out = []
    for q in sorted(rows, key=lambda x: x["total"]):
        prev = sorted((p for p in QSC if p["shop"] == q["shop"] and p["date"] < q["date"]), key=lambda p: p["date"])
        weak = [i for i in q["items"] if i["score"] <= 3]
        out.append({"shop": q["shop"], "date": q["date"], "inspector": q["inspector"], "total": q["total"],
                    "previous_total": prev[-1]["total"] if prev else None,
                    "by_category": {CAT_NAME[k]: v for k, v in q["by_category"].items()},
                    "weak_items": [f'{CAT_NAME[i["category"]]} {i["item"]} {i["score"]}/5 ({i["note"]})' for i in weak],
                    "deductions": [(i["category"], f'{CAT_NAME[i["category"]]} {i["item"]} {i["score"]}/{i["max"]}'
                                    + (f' ({i["note"]})' if i["note"] else "")) for i in q["items"] if i["score"] < i["max"]],
                    "improvement_done": q["improved"],
                    "path": path_for("qsc_detail", brand_id, shop=q["shop"])})
    return {"results_lowest_first": out, "screen_path": path_for("qsc_dashboard", brand_id)}


def get_qsc_stats(date_from=None, date_to=None, region=None, brand_id=298):
    """기간·지역 안의 QSC 점검 건수, 평균 총점, 매장별 지난 점검 대비 변화. 날짜가 없으면 전체 기간."""
    rows = sorted(
        (q for q in QSC
         if (date_from is None or date_from <= q["date"] <= date_to)
         and (region is None or SHOP_REGION.get(q["shop"]) == region)),
        key=lambda x: x["date"])
    changes = []
    for q in rows:
        prev = sorted((p for p in QSC if p["shop"] == q["shop"] and p["date"] < q["date"]), key=lambda p: p["date"])
        changes.append({"shop": q["shop"], "date": q["date"], "total": q["total"],
                        "by_category": q["by_category"],
                        "previous_date": prev[-1]["date"] if prev else None,
                        "previous_total": prev[-1]["total"] if prev else None,
                        "previous_by_category": prev[-1]["by_category"] if prev else None})
    all_dates = sorted(q["date"] for q in QSC)
    return {"count": len(rows), "shop_count": len({q["shop"] for q in rows}),
            "average": round(sum(q["total"] for q in rows) / len(rows), 1) if rows else None,
            "category_average": {k: round(sum(q["by_category"][k] for q in rows) / len(rows), 1)
                                 for k in CAT_NAME} if rows else {},
            "changes": changes, "data_from": all_dates[0] if all_dates else None,
            "screen_path": path_for("qsc_dashboard", brand_id)}


# ---------------- 도구 4: 화면 찾기 ----------------
CREATE_WORDS = ["만들", "생성", "새로", "추가", "등록"]


def literal_menu(query, *, menus=None):
    """메뉴명과 구체적인 키워드가 질문에 직접 들어간 경우 찾는다."""
    n = _norm(query)
    matches = []
    for menu in MENU if menus is None else menus:
        name = re.sub(r"^\[\d단계\]\s*", "", menu["name"])
        names = [_norm(word) for word in (name, *menu["keywords"])]
        hits = [(n.rfind(word) + len(word), len(word)) for word in names
                if word == n or (len(word) >= 3 and not word.isascii() and word in n)]
        title_words = [_norm(word) for word in name.split()]
        if len(title_words) > 1 and all(word in n for word in title_words):
            hits.append((max(n.rfind(word) + len(word) for word in title_words), len(_norm(name))))
        if hits:
            end, length = max(hits, key=lambda h: (h[1], h[0]))
            matches.append((length, end, menu))
    matches.sort(key=lambda item: (-item[0], -item[1]))
    if len(matches) > 1:
        # 겹치지 않는 두 낱말이면 뒤에 오는 말이 찾는 대상 ('가맹 계약서 템플릿' → 템플릿)
        later = max(matches, key=lambda item: item[1])
        first = matches[0]
        if later is not first and later[1] - later[0] >= first[1]:
            return later[2]
    if matches and (len(matches) == 1 or matches[0][0] > matches[1][0]):
        return matches[0][2]
    return None


def _menu_result(menu, query, brand_id):
    params = {}
    if any(word in query for word in CREATE_WORDS) and menu.get("search_params"):
        params = {key: "true" for key in menu["search_params"]}
    return {
        "name": menu["name"], "location": menu["group"], "desc": menu["desc"],
        "path": path_for(menu["id"], brand_id, **params), "opens_create_form": bool(params),
    }


def find_screen(query, brand_id=298, limit=3, role=DEFAULT_ROLE, query_vector=None, *, group=None, menu_ids=None):
    """권한 있는 메뉴만 돌려준다. 가장 잘 맞는 메뉴가 권한 밖이면 denied에 담아 '볼 수 없는 메뉴'라고 안내하게 한다.
    메뉴 이름·구체적인 키워드가 질문에 그대로 있으면 두 모드 모두 그 메뉴 ('QSC 점검표 만들기' → 점검표, QSC 대시보드 아님)."""
    menus = MENU if group is None else [
        menu for menu in MENU if menu["group"].split(" > ", 1)[0] == group
    ]
    if menu_ids is not None:
        menus = [menu for menu in menus if menu["id"] in menu_ids]
    direct = literal_menu(query, menus=menus)
    if direct is not None:
        if can_see(direct, role):
            return [_menu_result(direct, query, brand_id)][:limit]
        return {
            "denied": {"name": direct["name"], "location": direct["group"], "desc": direct["desc"]},
            "role": ROLE_NAMES.get(role, role), "alternatives": [],
        }
    if E.MODEL_NAME == E.SROBERTA and E.available():
        if query_vector is None:
            query_vector = E.encode_query(query)
        raw = E.index("menu", _menu_texts).scores(query_vector)
        allowed = {menu["id"]: menu for menu in menus if can_see(menu, role)}
        scores = {key: value for key, value in raw.items() if key in allowed}
        if not E.passes_gate(scores, "menu"):
            # 뜻으로는 확신이 없어도 메뉴 이름·키워드가 질문에 분명히 있으면 그 메뉴로 답한다 ('노무 화면 어디야?')
            words = _keyword_screens(query, brand_id, limit, role, emb={}, minimum=MENU_KEYWORD_FALLBACK, menus=menus)
            return words or {"uncertain": True}
        best = max(scores, key=scores.get)
        return [_menu_result(allowed[best], query, brand_id)][:limit]
    return _keyword_screens(query, brand_id, limit, role, emb=_emb_scores("menu", _menu_texts, query, query_vector), menus=menus)


MENU_KEYWORD_FALLBACK = 2.0   # 임베딩이 확신하지 못할 때 키워드만으로 답할 최소 점수


def _keyword_screens(query, brand_id, limit, role, emb, minimum=1.5, *, menus):
    scored = []
    for m in menus:
        s = _kw(_score(query, [m["name"], *m["keywords"]]) + 0.5 * _score(query, [m["desc"]]), emb) + emb.get(m["id"], 0)
        if s > minimum:
            scored.append((s, m))
    scored.sort(key=lambda x: -x[0])
    denied = None
    if scored and not can_see(scored[0][1], role):
        m = scored[0][1]
        denied = {"name": m["name"], "location": m["group"], "desc": m["desc"]}
    allowed = [(sc, m) for sc, m in scored if can_see(m, role)]
    out = [_menu_result(m, query, brand_id) for _, m in allowed[:limit]]
    if denied:
        return {"denied": denied, "role": ROLE_NAMES.get(role, role), "alternatives": out}
    return out
