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
REVIEWS, QSC, SHOPS = _load("reviews"), _load("qsc"), _load("shops")
MOCK_REVIEWS = _load("mock_reviews")  # 팀원 제작 가상 리뷰 (store_id 형식)
SHOP_NAMES = [s["name"] for s in SHOPS]

# store_id(ST001) ↔ 매장 이름 매핑
# 근거: shops.json에 id 필드(1~12)가 있어 ST번호와 id가 동일 체계로 보이지만,
# 데이터에 직접 대조할 수 없어 '가정' 상태. STORE_ID_MAP_CONFIRMED로 상태 표시.
# → 지은님(데이터 제작자) 확인 후 확정. 확정 전에도 동작은 하되, 매핑 근거를 답변·문서에 '가정'으로 표기.
STORE_ID_MAP = {f"ST{s['id']:03d}": s["name"] for s in SHOPS}
STORE_ID_MAP_CONFIRMED = False


def _mock_to_row(r):
    """mock_reviews 형식 → 도구 내부 리뷰 형식 변환.
    - rating null은 임의 보정하지 않음: rating=None 유지 + rating_missing 표시.
      평균 별점 계산은 실제 별점이 있는 리뷰만 사용 (get_review_stats).
    """
    rating = r.get("rating")
    return {"id": r["review_id"], "date": r["visited_at"], "shop": STORE_ID_MAP.get(r["store_id"], r["store_id"]),
            "platform": {"naver": "네이버", "kakao": "카카오맵", "google": "구글"}.get(r["platform"], r["platform"]),
            "sentiment": "긍정" if r["sentiment"] == "positive" else "부정",
            "ai_score": round(r["ai_score"] * 20),  # 1~5점 → 0~100 스코어 변환
            "rating": rating, "rating_missing": rating is None,
            "category": (r.get("categories") or ["기타"])[0],
            "selected_keywords": r.get("selected_keywords", []),
            "text": r.get("content", ""), "has_reply": False}


MOCK_ROWS = [_mock_to_row(r) for r in MOCK_REVIEWS]

STOP = ["레시피", "매뉴얼", "알려줘", "알려 줘", "보여줘", "보여 줘", "어떻게", "만드는", "만들어", "법", "방법",
        "좀", "뭐야", "있어", "찾아줘", "찾아", "어디", "어디서", "봐", "보는", "화면", "해줘", "요", "?", "!"]


def _norm(s):
    return re.sub(r"\s+", "", s.lower())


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
    if "한달" in t or "30일" in t:
        return TODAY - timedelta(days=30), TODAY, "최근 30일"
    return TODAY - timedelta(days=7), TODAY, "최근 7일"


def find_shop(text):
    t = _norm(text or "")
    for name in SHOP_NAMES:
        if _norm(name) in t or _norm(name[:-1]) in t:
            return name
    # 접두사 매칭: "부산 매장" → 부산서면점 등 앞 2글자 이상 겹치는 유일한 매장
    hits = [name for name in SHOP_NAMES if len(name) >= 3 and _norm(name)[:2] in t and _norm(name)[:2] not in ("가맹", "직영")]
    if len(hits) == 1:
        return hits[0]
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
        for t in [m["title"], f'{m["category1"]} {m["category2"]} {m["title"]}', *m.get("aliases", []), *m["body"]]:
            keys.append(m["id"]); texts.append(t)
    return keys, texts


def _menu_texts():
    keys, texts = [], []
    for m in MENU:
        for t in [m["name"], m["desc"], *m["keywords"]]:
            keys.append(m["id"]); texts.append(t)
    return keys, texts


# ---------------- 도구 1: 매뉴얼·레시피 검색 ----------------
# 비공개 문서(공개 여부 = 비공개)는 내용을 돌려주지 않는다.
# 가장 잘 맞는 문서가 비공개면 {"private": True, 제목만}을 1등으로 돌려줘 '비공개 문서'라고 안내하게 한다.
def search_docs(query, kind="any", brand_id=298, limit=3, role=DEFAULT_ROLE, query_vector=None):
    hits = []
    if kind in ("any", "recipe"):
        emb = _emb_scores("recipe", _recipe_texts, query, query_vector)
        for r in RECIPES:
            s = _kw(_score(query, [r["title"], *r["aliases"]]), emb) + emb.get(r["id"], 0)
            if s >= 1.5:
                hits.append((s, {"kind": "recipe", "id": r["id"], "title": r["title"],
                                 "category": f'{r["category1"]} > {r["category2"]}', "label": r["label"],
                                 "ingredients": r["ingredients"], "steps": r["steps"],
                                 "path": path_for("recipe", brand_id, keyword=r["title"], id=r["id"])}))
    if kind in ("any", "manual"):
        emb = _emb_scores("manual", _manual_texts, query, query_vector)
        for m in MANUALS:
            s = _kw(_score(query, [m["title"], *m.get("aliases", []), m["category1"], m["category2"]] + m["body"]), emb) + emb.get(m["id"], 0)
            if s >= 1.5:
                hits.append((s, {"kind": "manual", "id": m["id"], "title": m["title"], "category": f'{m["category1"]} > {m["category2"]}', "label": m["label"],
                                 "body": m["body"], "path": path_for("manual", brand_id, id=m["id"])}))
    hits.sort(key=lambda x: -x[0])
    src = {("recipe", r["id"]): r for r in RECIPES} | {("manual", m["id"]): m for m in MANUALS}
    out = []
    for i, (_, h) in enumerate(hits):
        if src[(h["kind"], h["id"])]["is_public"]:
            out.append(h)
        elif i == 0:
            out.append({"kind": h["kind"], "title": h["title"], "private": True})
        if len(out) >= limit:
            break
    return out


# ---------------- 도구 2: 리뷰 집계 ----------------
def get_review_stats(date_from, date_to, shop=None, brand_id=298, use_mock=True):
    """가상 리뷰(mock_reviews, 200건) 기준 집계. use_mock=False면 구 gen_data 리뷰 사용."""
    source = MOCK_ROWS if use_mock else REVIEWS
    rows = [r for r in source if date_from <= r["date"] <= date_to and (not shop or r["shop"] == shop)]
    by_shop = defaultdict(list)
    for r in rows:
        by_shop[r["shop"]].append(r)
    ranking = []
    for s, rs in by_shop.items():
        neg = [r for r in rs if r["sentiment"] == "부정"]
        # 평균 별점: 실제 별점이 있는 리뷰만 사용 (null 임의 보정 금지)
        rated = [r for r in rs if r["rating"] is not None]
        avg_rating = round(sum(r["rating"] for r in rated) / len(rated), 2) if rated else None
        ranking.append({"shop": s, "reviews": len(rs), "avg_rating": avg_rating,
                        "rated_count": len(rated), "rating_missing": len(rs) - len(rated),
                        "avg_ai_score": round(sum(r["ai_score"] for r in rs) / len(rs)),
                        "negative": len(neg), "top_issues": [t for t, _ in Counter(r["category"] for r in neg).most_common(2)],
                        "issue_counts": dict(Counter(r["category"] for r in neg).most_common(3)),
                        "unanswered_negative": sum(1 for r in neg if not r["has_reply"]),
                        "sample_negative": [r["text"] for r in neg[:3]],
                        "path": path_for("review_by_shop", brand_id, start=date_from, end=date_to, shop=s)})
    # 별점 미제공 매장은 목록 맨 뒤로, 동순위는 부정 많은 순
    ranking.sort(key=lambda x: ((x["avg_rating"] is None, x["avg_rating"] if x["avg_rating"] is not None else 0), -x["negative"]))
    return {"period": f"{date_from} ~ {date_to}", "total_reviews": len(rows), "worst_first": ranking,
            "screen_path": path_for("review_by_shop", brand_id, start=date_from, end=date_to)}


# ---------------- 도구 3: QSC 결과 ----------------
CAT_NAME = {"Q": "품질(Q)", "S": "서비스(S)", "C": "청결(C)"}


def get_qsc_results(shop=None, brand_id=298):
    latest = {}
    for q in sorted(QSC, key=lambda x: x["date"]):
        latest[q["shop"]] = q
    rows = [latest[shop]] if shop and shop in latest else list(latest.values())
    out = []
    for q in sorted(rows, key=lambda x: x["total"]):
        prev = [p for p in QSC if p["shop"] == q["shop"] and p["date"] < q["date"]]
        weak = [i for i in q["items"] if i["score"] <= 3]
        out.append({"shop": q["shop"], "date": q["date"], "inspector": q["inspector"], "total": q["total"],
                    "previous_total": prev[-1]["total"] if prev else None,
                    "by_category": {CAT_NAME[k]: v for k, v in q["by_category"].items()},
                    "weak_items": [f'{CAT_NAME[i["category"]]} {i["item"]} {i["score"]}/5 ({i["note"]})' for i in weak],
                    "improvement_done": q["improved"],
                    "path": path_for("qsc_detail", brand_id, shop=q["shop"])})
    return {"results_lowest_first": out, "screen_path": path_for("qsc_dashboard", brand_id)}


# ---------------- 도구 4: 화면 찾기 ----------------
CREATE_WORDS = ["만들", "생성", "새로", "추가", "등록"]


def literal_menu(query):
    """메뉴명과 구체적인 키워드가 질문에 직접 들어간 경우 찾는다."""
    n = _norm(query)
    matches = []
    for menu in MENU:
        name = re.sub(r"^\[\d단계\]\s*", "", menu["name"])
        names = [_norm(word) for word in (name, *menu["keywords"])]
        length = max(
            (len(word) for word in names if word == n or (len(word) >= 3 and not word.isascii() and word in n)),
            default=0,
        )
        title_words = [_norm(word) for word in name.split()]
        if len(title_words) > 1 and all(word in n for word in title_words):
            length = max(length, len(_norm(name)))
        if length:
            matches.append((length, menu))
    matches.sort(key=lambda item: -item[0])
    if matches and (len(matches) == 1 or matches[0][0] > matches[1][0]):
        return matches[0][1]
    return None


def _menu_result(menu, query, brand_id):
    params = {}
    if any(word in query for word in CREATE_WORDS) and menu.get("search_params"):
        params = {key: "true" for key in menu["search_params"]}
    return {
        "name": menu["name"], "location": menu["group"], "desc": menu["desc"],
        "path": path_for(menu["id"], brand_id, **params), "opens_create_form": bool(params),
    }


def find_screen(query, brand_id=298, limit=3, role=DEFAULT_ROLE, query_vector=None):
    """권한 있는 메뉴만 돌려준다. 가장 잘 맞는 메뉴가 권한 밖이면 denied에 담아 '볼 수 없는 메뉴'라고 안내하게 한다."""
    if E.MODEL_NAME == E.SROBERTA and E.available():
        direct = literal_menu(query)
        if direct is not None:
            if can_see(direct, role):
                return [_menu_result(direct, query, brand_id)][:limit]
            return {
                "denied": {"name": direct["name"], "location": direct["group"], "desc": direct["desc"]},
                "role": ROLE_NAMES.get(role, role), "alternatives": [],
            }
        if query_vector is None:
            query_vector = E.encode_query(query)
        raw = E.index("menu", _menu_texts).scores(query_vector)
        allowed = {menu["id"]: menu for menu in MENU if can_see(menu, role)}
        scores = {key: value for key, value in raw.items() if key in allowed}
        if not E.passes_gate(scores, "menu"):
            return {"uncertain": True}
        best = max(scores, key=scores.get)
        return [_menu_result(allowed[best], query, brand_id)][:limit]

    scored = []
    emb = _emb_scores("menu", _menu_texts, query, query_vector)
    for m in MENU:
        s = _kw(_score(query, [m["name"], *m["keywords"]]) + 0.5 * _score(query, [m["desc"]]), emb) + emb.get(m["id"], 0)
        if s > 1.5:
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
