"""프랜솔 AI 에이전트.

답변은 항상 서버가 만든다 (규칙 + 임베딩 검색, tools.py의 데이터).
AI(LLM)를 켜면(llm.py, LLM_PROVIDER) 규칙이 질문을 이해하지 못했을 때만 AI에 '질문 문장'을 보내
질문 유형·매장·기간 같은 조건을 받아 오고, 그 조건으로 다시 서버가 답을 만든다.
AI에는 조회 결과(리뷰 본문·점수 등)를 보내지 않는다.
답변 속 [버튼 이름](/brand/...) 링크는 화면에서 '이동' 버튼으로 바뀐다.
"""
import os
import re

import embed as E
import llm as L
import normalize as N
import tools as T

# fallback: 규칙이 이해하지 못한 질문만 AI에 묻는다 (기본) / always: 모든 질문을 AI가 먼저 이해한다
LLM_ROUTE = os.environ.get("LLM_ROUTE", "fallback")
MODE = "rule" if L.PROVIDER_NAME == "none" else "llm"
# '어디서 봐?'와 같은 뜻으로 화면 사용법을 묻는 말 (띄어쓰기 없앤 기준)
HOWTO_WORDS = ("보는법", "보는방법", "확인하는법", "확인하는방법", "확인방법", "조회하는법", "조회하는방법", "조회방법")
UNSURE_PREFIXES = ("어떤 작업을 원하시는지", "질문을 이해하지 못했어요", "어떤 프랜솔 화면을 찾으시나요")


def reply(message, history=None, brand_id=298, role=T.DEFAULT_ROLE):
    """role: 로그인한 사용자 역할 (staff=본사직원, master=본부 마스터). 권한 없는 메뉴는 안내하지 않는다.
    history는 바로 앞 되묻기에 짧게 답한 경우('홍대점')에만 쓰고, AI에는 보내지 않는다 (질문 한 문장만 보냄)."""
    asked = message
    message = _follow_up(N.fix_typos(message), history or [])
    out = _answer(message, brand_id, role)
    if message != asked:
        out["understood_as"] = message
    return out


def _follow_up(message, history):
    """바로 앞 답이 매장 후보를 되물은 것이고 사용자가 후보 이름만 답했으면 앞 질문에 이어 붙인다.
    예) '홍대 리뷰 어때?' → (홍대입구점/홍대점 중 어느 매장?) → '홍대점'  ⇒  '홍대점 리뷰 어때?'"""
    if len(history) < 2 or history[-1].get("role") != "assistant" or history[-2].get("role") != "user":
        return message
    asked, answer = history[-2].get("content") or "", history[-1].get("content") or ""
    shop = re.search(r"^\*\*(.+?)\*\*의 무엇을 볼까요", answer)
    if shop and len(message.strip()) <= 12:   # '홍대점' → (리뷰·QSC 중?) → '리뷰'  ⇒  '홍대점 리뷰'
        return f"{shop.group(1)} {message.strip()}"
    if not any(p in answer for p in ("어느 매장을 찾으시나요", "이런 지점을 찾으시나요")):
        return message
    candidates = [line[2:].strip() for line in answer.splitlines() if line.startswith("- ")]
    pick = re.sub(r"(?:이요|요|으로|로|[?!.\s])+$", "", message.strip())
    if pick not in candidates:
        return message
    word = re.search(r"\*\*(.+?)\*\*", answer)
    if word and word.group(1) in asked:
        return asked.replace(word.group(1), pick, 1)
    return f"{pick} {asked}"


def _answer(message, brand_id, role):
    out = _rule(message, brand_id, role)
    if MODE == "rule" or out.get("intent") == "refusal (normalize)":
        return out
    unsure = out["answer"].startswith(UNSURE_PREFIXES)
    if LLM_ROUTE != "always" and not unsure:
        return out
    if N.find_unsupported_period(message):
        return out   # 미지원 기간은 AI가 '최근 7일' 등으로 바꾸지 않게 규칙 답변 그대로
    try:
        parsed, sent = L.understand(message)
    except Exception as e:  # AI 연결 실패 → 규칙 답변 그대로
        out["llm"] = {"provider": L.PROVIDER_NAME, "error": type(e).__name__}
        return out
    rewritten = _rewrite(parsed) if parsed else None
    if not rewritten:
        out["llm"] = {"provider": L.PROVIDER_NAME, "sent": sent, "parsed": parsed}
        return out
    out2 = _rule(rewritten, brand_id, role, intent=parsed["intent"])
    if out2["answer"].startswith(UNSURE_PREFIXES) and not unsure:
        return out   # AI 조건으로도 못 찾으면 원래 규칙 답변
    out2["mode"] = "llm"
    out2["llm"] = {"provider": L.PROVIDER_NAME, "model": L.model_name(), "sent": sent, "parsed": parsed, "rewritten": rewritten}
    return out2


def _rewrite(p):
    """AI가 돌려준 조건 → 서버 규칙이 확실히 알아듣는 표준 질문. 만들 수 없으면 None."""
    it, shops, query = p["intent"], p["shops"], p["query"]
    if it == "review":
        mood = {"부정": "불만", "긍정": "칭찬"}.get(p["sentiment"], "")
        where = "이랑 ".join(shops) or (f"{p['region']} 매장" if p["region"] else "")
        return " ".join(filter(None, (p["period"], where, mood, "리뷰")))
    if it == "qsc":
        return f"{shops[0]} QSC 결과" if shops else "QSC 점수 낮은 매장"
    if it == "recipe" and query:
        return f"{query} 레시피"
    if it == "manual" and query:
        return f"{query} 매뉴얼"
    if it == "screen" and query:
        return f"{query} 어디서 해?"
    return None


# =====================================================================
# rule 모드
# =====================================================================
REVIEW_GUIDE = {
    "대기": ("피크 시간 인력 배치를 점검하고, 대기 안내 문구를 사용하도록 안내하세요.", "배달·포장 매뉴얼"),
    "청결": ("즉시 매장 청결 점검을 요청하고, QSC 청결 항목 재점검을 권장합니다.", "위생 관리 매뉴얼"),
    "음식": ("레시피 계량 준수 여부를 확인하세요.", "에스프레소 머신 청소"),
    "서비스": ("응대 교육 재이수를 요청하세요.", "고객 클레임 응대"),
    "포장": ("포장 절차 준수 여부를 확인하세요.", "배달·포장 매뉴얼"),
}


def _link(label, path):
    return f"[{label}]({path})"


def _manual_path(title, brand_id):
    m = next((x for x in T.MANUALS if x["title"] == title), None)
    return T.path_for("manual", brand_id, id=m["id"]) if m else T.path_for("manual", brand_id)


INTENT_MIN_SIM = 0.5  # 임베딩 질문 유형 판단의 최소 유사도

_REVIEW_SCREEN_REQUEST = re.compile(
    r"(?:리뷰|후기).*(?:화면|메뉴|페이지|링크|위치|어디(?:에)?있어|어디(?:에)?서(?:봐|보|확인|찾|열))"
    r"|(?:리뷰|후기)(?:는|를)?어디(?:야|서)"
)


def _intent(msg, *, query_vector=None, use_embedding=True):
    """질문 유형: 키워드가 있으면 키워드로, 없으면 임베딩(뜻이 가까운 예시 문장)으로 판단."""
    n = T._norm(msg)
    if any(w in n for w in ("등록현황", "플레이스")) or _REVIEW_SCREEN_REQUEST.search(n):
        return "screen", "keyword"
    if kind := T.document_intent(msg):
        return kind, "document"
    if "매뉴얼" in n or "가이드" in n:
        return "manual", "keyword"
    if any(w in n for w in ("화내면", "클레임응대", "고객클레임")):
        return "manual", "keyword"
    if "레시피" in n or "렛시피" in n:
        return "recipe", "keyword"
    # 리뷰 신호 단어는 normalize.REVIEW_WORDS(공통 동의어 표)에서 온다.
    if any(w in n for w in N.REVIEW_WORDS):
        return "review", "keyword"
    if any(w in n for w in ["qsc", "점검", "심사"]) or N.qsc_score_question(msg):
        return "qsc", "keyword"
    if "만드는" in n or "만들어" in n:
        return "recipe", "keyword"
    if E.available():
        if not use_embedding:
            return None, "none"
        if query_vector is None:
            query_vector = E.encode_query(msg)
        it, sim, _ = E.classify_intent(query_vector)
        if sim >= INTENT_MIN_SIM:
            return it, f"embedding {sim:.2f}"
    return None, "none"


_REVIEW_LOOKUP = re.compile(
    r"^(?:(?:오늘|어제|그제)(?:들어온)?|이번주|지난주|이번달|지난달|지난일주일|최근(?:일주일|\d+일|\d+주|\d+개월)|"
    r"\d{1,2}월(?:\d{1,2}일)?(?:(?:~|-|부터)\d{1,2}월(?:까지)?)?(?:에)?|"
    r"(?:네이버|카카오(?:맵)?|긍정|부정(?:아닌)?|답글안단|답글없는))*"
    r"(?:리뷰|후기|(?:평균)?(?:별점|평점))(?!등록|관리화면)"
)


def _sroberta_intent(msg, normalized, is_where, query_vector):
    keyword, evidence = _intent(msg, use_embedding=False)
    if keyword == "screen" or any(word in normalized for word in ("등록현황", "플레이스")):
        return "screen", "keyword"
    menu = T.literal_menu(msg)
    if keyword is None and menu and any(T._norm(term) == normalized for term in (menu["name"], *menu["keywords"])):
        return "screen", "keyword"
    if evidence == "document":
        return keyword, "document"
    if keyword == "manual":
        return "manual", "keyword"
    if any(word in normalized for word in ("매뉴얼", "가이드", "가게문닫", "매장문닫", "매장열기전", "영업마감때")):
        return "manual", "keyword"
    if keyword == "review" and (_REVIEW_LOOKUP.match(normalized)
                                or any(word in normalized for word in ("매장", "지점", "고객", "손님", "프랜솔"))
                                or T.find_shop(msg) or T.find_unknown_shop(msg)):
        return keyword, "keyword"
    if keyword == "qsc" and ("qsc" in normalized or "매장점검" in normalized or T.find_shop(msg)
                             or ("매장" in normalized and any(word in normalized for word in ("위생점수", "청결점수", "심사점수")))
                             or (N.qsc_score_question(msg) and N.qsc_stat(msg))):
        return keyword, "keyword"
    if any(word in normalized for word in ("레시피", "렛시피")) or (keyword == "recipe" and any(
        T._score(msg, [recipe["title"], *recipe["aliases"]]) >= 6 for recipe in T.RECIPES
    )):
        return "recipe", "keyword"
    if is_where:
        return "screen", "location"
    if menu and menu.get("search_params") and any(word in normalized for word in T.CREATE_WORDS):
        return "screen", "create"
    intent, similarity, scores = E.classify_intent(query_vector)
    return (intent, f"embedding {similarity:.2f}") if E.passes_gate(scores, "intent") else (None, "clarify")


_TOPIC_WORDS = ("리뷰", "후기", "별점", "평점", "평판", "qsc", "점검", "점수", "레시피", "매뉴얼", "화면", "메뉴", "어디")


def _what_to_show(msg, n):
    """매장 이름만 쓰거나('홍대점') '우리 매장 상태 어때?'처럼 무엇을 볼지 없는 질문이면 되묻는 문장, 아니면 None."""
    if any(word in n for word in _TOPIC_WORDS):
        return None
    bare = re.sub(r"(?:은|는|이|가|요|이요|[?!.~])+$", "", n)
    shop = T.SHOP_TERMS.get(bare)
    if shop:
        return (f"**{shop}**의 무엇을 볼까요? 리뷰·QSC 점검 결과 중에서 말씀해 주세요.\n"
                f"- {shop} 리뷰\n- {shop} QSC 결과")
    if re.search(r"(?:우리|그|이|저)(?:매장|가게|지점).{0,4}(?:상태|어때|어떄|어떤가|왜그래|괜찮)", n):
        return "어떤 걸 볼까요? 리뷰·QSC 점검 결과 중에서 말씀해 주세요. (예: 최근 7일 리뷰, QSC 점수 낮은 매장)"
    return None


def _review_order(n):
    """리뷰 집계 정렬: 'most'(리뷰 많은 순), 'best'(별점 높은 순), None(기본: 나쁜 순)."""
    if re.search(r"(?:제일|가장)?많(?:이|은|았|던)", n):
        return "most"
    if "안좋" not in n and re.search(r"좋은|좋았던|높은|최고|잘하는|잘된", n):
        return "best"
    return None


def _rule(msg, brand_id, role=T.DEFAULT_ROLE, intent=None):
    """intent를 주면(AI가 판단한 질문 유형) 유형 판단을 건너뛰고 그 유형으로 답한다."""
    n = T._norm(msg)
    # 범위 밖 요청(삭제·숨김·연락처·예측)은 질문 유형 판단보다 먼저 확인: 임베딩이 의도를 다르게 분류해도 거절 안내가 유지되도록
    refusal = N.find_refusal(msg)
    if refusal:
        return {"answer": refusal, "mode": "rule", "intent": "refusal (normalize)"}
    choice = _what_to_show(msg, n)
    if choice:
        return {"answer": choice, "mode": "rule", "intent": "- (what to show)"}
    asked = N.find_unsupported_period(msg)
    if asked and N.review_signal(msg) and T.resolve_date_range(msg)[2] == "최근 7일":
        return {"answer": f"'{asked}' 기간 조회는 아직 지원하지 않아요. 어제·이번 주·이번 달·최근 30일 중에서 말씀해 주세요.",
                "mode": "rule", "intent": "review (unsupported period)"}
    query_vector = E.encode_query(msg) if E.available() else None
    if intent:
        is_where, how = intent == "screen", "llm"
    elif query_vector is not None and E.MODEL_NAME == E.SROBERTA:
        location_words = ("어디", "화면", "페이지", "위치", "링크", "메뉴경로", "사이드바", "확인하고싶", "보내려면", *HOWTO_WORDS)
        is_where = any(word in n for word in location_words)
        intent, how = _sroberta_intent(msg, n, is_where, query_vector)
    else:
        is_where = any(word in n for word in ("어디", "어떻게하", "메뉴", "화면", "하고싶", "하려면", "확인하고싶", "보고싶", *HOWTO_WORDS))
        intent, how = _intent(msg, query_vector=query_vector, use_embedding=query_vector is not None)
    if how == "clarify":
        hit = T.search_docs(msg, "manual", brand_id, role=role, query_vector=query_vector, allow_uncertain_intent=True)
        if hit and "id" in hit[0]:
            intent, how = "manual", "document semantic"
            return _rule_answer(msg, n, is_where, intent, brand_id, role, query_vector, document_hits=hit) | {
                "intent": f"{intent} ({how})", "search": "embedding", "role": role}
    if how == "clarify":
        out = {"answer": "어떤 작업을 원하시는지 조금 더 알려 주세요. 프랜솔에서 조회할 매장, 레시피, 매뉴얼 또는 메뉴 이름을 알려 주시면 찾아볼게요.", "mode": "rule"}
    else:
        out = _rule_answer(msg, n, is_where, intent, brand_id, role, query_vector)
    out.setdefault("intent", f"{intent or '-'} ({how})")
    out["search"] = "embedding" if query_vector is not None else "keyword"
    out["role"] = role
    return out


def _josa(word, with_final, without_final):
    """받침 유무에 맞는 조사. 예) 부산점'을' / 홍대'를'"""
    last = word[-1] if word else ""
    has_final = "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0
    return with_final if has_final else without_final


def _unknown_shop_answer(word, candidates):
    """등록되지 않은 매장명에 대한 안내(후보 2개 이상이면 되묻기, 0개면 매장명 확인 요청)."""
    if not candidates:
        return f"**{word}**{_josa(word, '은', '는')} 매장 목록에서 찾을 수 없어요. 조회할 매장명을 확인해 주세요."
    listed = "\n".join(f"- {name}" for name in candidates)
    if word.endswith("점"):
        return f"**{word}**{_josa(word, '을', '를')} 찾지 못했어요. 혹시 이런 지점을 찾으시나요?\n{listed}"
    return f"**{word}**{_josa(word, '이', '가')} 들어간 매장이 여러 곳이에요. 어느 매장을 찾으시나요?\n{listed}"


def _with_resolved_shop(msg, is_where, intent, brand_id, role, query_vector):
    """리뷰·QSC 질문의 매장 이름을 한 곳에서 처리한다.
    후보가 1곳이면 그 매장으로 바꿔 바로 답하고 앞에 안내를 붙인다. 2곳 이상·0곳이면 안내문을 돌려준다.
    문제가 없으면 None (원래 흐름대로 진행)."""
    unknown = T.find_unknown_shop(msg)
    if not unknown:
        return None
    word, candidates = unknown
    if len(candidates) != 1:
        return {"answer": _unknown_shop_answer(word, candidates), "mode": "rule"}
    shop = candidates[0]
    fixed = msg.replace(word, shop, 1)
    out = _rule_answer(fixed, T._norm(fixed), is_where, intent, brand_id, role, query_vector)
    out["answer"] = f"**{word}**{_josa(word, '은', '는')} 없어서 **{shop}** 기준으로 보여드려요.\n\n" + out["answer"]
    return out


def _qsc_stat_answer(msg, region, brand_id):
    """QSC 평균·점검 횟수·점수 변화 질문에 답한다. 해당 질문이 아니면 None."""
    stat = N.qsc_stat(msg)
    if not stat:
        return None
    if re.search(r"올해|금년|올\s*한\s*해", msg):
        d1, d2, label = T.TODAY.replace(month=1, day=1), T.TODAY, f"올해({T.TODAY.year}년)"
    elif stat == "change" and not N.find_period(msg) and "지난주" not in T._norm(msg):
        d1 = d2 = None
        label = "최근 점검"
    else:
        d1, d2, label = T.resolve_date_range(msg)
        if label == "최근 7일" and not re.search(r"최근|일주일|7일", msg):
            d1 = d2 = None
            label = "전체 기간"
    st = T.get_qsc_stats(str(d1) if d1 else None, str(d2) if d2 else None, region=region, brand_id=brand_id)
    scope = f"{region} 매장" if region else "전체 매장"
    cat = N.qsc_category(msg)  # '청결 점수'면 청결(C) 점수로, 아니면 총점으로
    score_name = f"{T.CAT_NAME[cat]} 점수" if cat else "총점"
    short = lambda d: f"{d.month}/{d.day}"
    period = f"{label.split('(')[0]}({short(d1)}~{short(d2)})" if d1 else label
    note = f"\n\n**{scope}** 기준이에요. 점검 데이터는 {st['data_from']}부터 있어요."
    link = "\n" + _link("QSC 대시보드 열기", st["screen_path"])
    if not st["count"]:
        return {"answer": f"**{period}** {scope} QSC 점검 기록이 없어요." + note + link, "mode": "rule"}
    if stat == "count":
        body = f"**{period}** {scope} QSC 점검은 **{st['count']}건**이에요 ({st['shop_count']}개 매장)."
    elif stat == "average":
        average = st["category_average"][cat] if cat else st["average"]
        body = f"**{period}** {scope} QSC 점검 {st['count']}건의 평균 {score_name}{_josa(score_name, '은', '는')} **{average}점**이에요."
    else:
        if d1 is None:  # 기간 언급이 없으면 매장별 가장 최근 점검만
            latest = {}
            for c in st["changes"]:
                latest[c["shop"]] = c
            changes = list(latest.values())
        else:
            changes = st["changes"]
        if cat:  # 영역 점수로 바꿔서 비교
            changes = [dict(c, total=c["by_category"][cat],
                            previous_total=c["previous_by_category"][cat] if c["previous_by_category"] else None)
                       for c in changes]
        diff_of = lambda c: c["total"] - c["previous_total"] if c["previous_total"] is not None else 0
        # '떨어진'은 떨어진 매장만, '오른'은 오른 매장만, '차이 큰'은 변화가 큰 순으로
        direction = N.qsc_change_direction(msg)
        if direction == "down":
            changes = sorted((c for c in changes if diff_of(c) < 0), key=diff_of)
        elif direction == "up":
            changes = sorted((c for c in changes if diff_of(c) > 0), key=diff_of, reverse=True)
        elif direction == "big":
            changes = sorted(changes, key=lambda c: abs(diff_of(c)), reverse=True)
        else:
            changes = sorted(changes, key=diff_of)
        head = (f"**{scope}별 최근 점검**" if d1 is None else f"**{period}** {scope} 점검")
        name = f"{T.CAT_NAME[cat]} 점수" if cat else "점수"
        label_of = {"down": f"{name}가 떨어진 매장", "up": f"{name}가 오른 매장", "big": f"{name} 변화가 큰 순"}
        if direction in ("down", "up") and not changes:
            return {"answer": f"{head}에서 {label_of[direction]}은 없어요." + note + link, "mode": "rule"}
        what = f"{label_of[direction]}이에요" if direction else f"지난 점검 대비 {name} 변화예요"
        lines = [f"{head} 기준 {what} ({len(changes)}건)."]
        for c in changes:
            if c["previous_total"] is None:
                lines.append(f"- **{c['shop']}** {c['total']}점 ({c['date']}, 이전 점검 없음)")
            else:
                diff = c["total"] - c["previous_total"]
                lines.append(f"- **{c['shop']}** {c['previous_total']}점 → {c['total']}점 ("
                             + (f"**{diff:+d}**" if diff else "변화 없음") + f") · {c['previous_date']} → {c['date']}")
        body = "\n".join(lines)
    return {"answer": body + note + link, "mode": "rule"}


def _rule_answer(msg, n, is_where, intent, brand_id, role, query_vector=None, *, document_hits=None):
    # 1) 리뷰
    if intent == "review":
        d1, d2, label = T.resolve_date_range(msg)
        resolved = _with_resolved_shop(msg, is_where, intent, brand_id, role, query_vector)
        if resolved:
            return resolved
        # 미지원 기간(예: '최근 3개월')은 말없이 최근 7일로 바꾸지 않고 안내 (synonyms 규칙 3)
        asked = N.find_unsupported_period(msg)
        if asked and label == "최근 7일":
            return {"answer": f"'{asked}' 기간 조회는 아직 지원하지 않아요. 어제·이번 주·이번 달·최근 30일 중에서 말씀해 주세요.", "mode": "rule"}
        shops = T.find_shops(msg)
        regions = T.find_review_regions(msg)
        if len(regions) > 1:
            return {"answer": f"**{' 또는 '.join(regions)}** 중 어느 지역의 리뷰를 조회할까요?", "mode": "rule"}
        region = next(iter(regions), None)
        if region and region not in T.REVIEW_REGIONS:
            return {"answer": f"**{region}** 지역에 등록된 매장을 찾을 수 없어요. 조회할 지역이나 매장명을 확인해 주세요.", "mode": "rule"}
        filters = N.review_filters(msg)
        if "칭찬" in n and "sentiment" not in filters and "exclude_sentiment" not in filters:
            filters["sentiment"] = "긍정"   # '칭찬 많이 받은 매장' = 긍정 리뷰 기준 ('리뷰' 단어가 없어도)
        st = T.get_review_stats(str(d1), str(d2), brand_id=brand_id, region=region, shops=shops or None,
                                **filters)
        ranking = st["worst_first"]
        order_by = _review_order(n)
        if order_by == "most":
            ranking = sorted(ranking, key=lambda r: -r["reviews"])
        elif order_by == "best":
            ranking = sorted(ranking, key=lambda r: (r["avg_rating"] is None, -(r["avg_rating"] or 0), -r["avg_ai_score"]))
        scope = " · ".join(filter(None, (f"{region} 매장" if region else "", ", ".join(shops))))
        descriptions = {"sentiment": "{} 리뷰만", "exclude_sentiment": "{} 리뷰 제외", "platform": "{}만",
                        "rating": "별점 {}점", "rating_min": "별점 {}점 이상", "rating_max": "별점 {}점 이하",
                        "has_reply": "답글 미작성", "category": "{} 관련"}
        filter_note = " · ".join(descriptions[key].format(value) for key, value in filters.items())
        if not ranking:
            prefix = f"**{scope}**의 " if scope else ""
            condition = f" {filter_note} 조건으로" if filter_note else ""
            return {"answer": f"{prefix}{label}{condition}에 등록된 리뷰가 없어요.\n\n" + _link("리뷰 화면 열기", st["screen_path"]), "mode": "rule"}
        order = "별점이 있는 매장부터 평균 별점이 낮은 순이에요."
        if ranking[0]["avg_rating"] is None:
            order = "평균 AI 스코어가 낮은 매장 순이에요."
        if order_by == "most":
            order = "리뷰가 많은 매장 순이에요."
        elif order_by == "best":
            order = "별점이 있는 매장부터 평균 별점이 높은 순이에요."
        heading = " · ".join(filter(None, (f"**{label}({st['period']}) 리뷰 {st['total_reviews']}건** 기준", filter_note, scope)))
        if re.search(r"(?:별점|평점)평균|평균(?:별점|평점)", n) and not re.search(r"비교|높|낮|순위|가장|각각|순으로", n):
            average = (f"평균 별점 **★{st['avg_rating']:.2f}** ({st['rated_count']}건)"
                       if st["avg_rating"] is not None else "별점이 등록된 리뷰가 없어요.")
            return {"answer": "\n".join((heading, average, _link("지점별 리뷰현황 열기", st["screen_path"]))), "mode": "rule"}
        lines = [heading if scope else f"{heading}, {order}"]
        shown = ranking if shops else ranking[:3]
        for i, r in enumerate(shown, 1):
            rating = (f"평균 ★{r['avg_rating']} ({r['rated_count']}건)"
                      if r["avg_rating"] is not None else "별점 미등록")
            missing = f" · 별점 누락 {r['rating_missing']}건" if r["rating_missing"] else ""
            lines.append(f"{i}. **{r['shop']}** {rating} · AI 스코어 {r['avg_ai_score']}/5 · 부정 {r['negative']}/{r['reviews']}건"
                         + missing
                         + (f" (답글 미작성 {r['unanswered_negative']})" if r["unanswered_negative"] else ""))
            if r["issue_counts"]:
                issues = ", ".join(f"{k} {v}건" for k, v in r["issue_counts"].items())
                lines.append(f"   - 부정 리뷰에 언급된 주제: {issues}")
            if r["sample_negative"]:
                lines.append(f"   - \"{r['sample_negative'][0]}\"")
        worst = ranking[0]
        if order_by != "best" and worst["top_issues"] and worst["avg_rating"] is not None and worst["avg_rating"] < 3.5:
            guide = REVIEW_GUIDE.get(worst["top_issues"][0])
            if guide:
                advice, manual = guide
                lines.append(f"\n**확인할 항목** · {worst['shop']}: {advice}")
                lines.append(_link(f"{manual} 보기", _manual_path(manual, brand_id)))
        lines.append(_link(f"{worst['shop']} 리뷰 보기", worst["path"]))
        lines.append(_link("지점별 리뷰현황 열기", st["screen_path"]))
        return {"answer": "\n".join(lines), "mode": "rule"}

    # 2) QSC 결과 (만들기·등록 같은 '하는 법' 질문은 화면 안내로)
    if intent == "qsc" and not any(w in n for w in T.CREATE_WORDS) and not is_where:
        resolved = _with_resolved_shop(msg, is_where, intent, brand_id, role, query_vector)
        if resolved:
            return resolved
        shop = T.find_shop(msg)
        region = None if shop else next(iter(T.find_review_regions(msg)), None)
        if not shop:
            stat_answer = _qsc_stat_answer(msg, region, brand_id)
            if stat_answer:
                return stat_answer
        res = T.get_qsc_results(shop, brand_id, region=region)["results_lowest_first"]
        if not res:
            return {"answer": f"**{shop or (region + ' 매장' if region else '전체 매장')}**의 QSC 점검 기록이 없어요.", "mode": "rule"}
        if shop:
            r = res[0]
            diff = f" (지난 점검 {r['previous_total']}점 → {r['total'] - r['previous_total']:+d})" if r["previous_total"] else ""
            cats = " / ".join(f"{k} {v}" for k, v in r["by_category"].items())
            lines = [f"**{shop} 최근 QSC ({r['date']}, {r['inspector']})**: 총점 **{r['total']}점**{diff}", f"- {cats}"]
            if r["weak_items"]:
                lines.append("- 감점 항목: " + "; ".join(r["weak_items"]))
                lines.append(f"\n**지침** · 개선조치 {'완료' if r['improvement_done'] else '**미완료**'} 상태예요. "
                             + ("개선조치 등록을 요청하고 재점검 일정을 잡으세요." if not r["improvement_done"] else "다음 정기 점검에서 재확인하세요."))
                lines.append(_link("개선조치 조회", T.path_for("qsc_feedback", brand_id)))
            lines.append(_link("점검 상세 보기", r["path"]))
        else:
            shown = res if region else res[:3]
            lines = [f"**{region} 매장 최근 QSC 점검 결과** {len(res)}곳이에요(점수 낮은 순)." if region
                     else "**최근 QSC 점검 결과 하위 3개 매장**이에요."]
            for i, r in enumerate(shown, 1):
                weakest = min(r["by_category"], key=r["by_category"].get)
                lines.append(f"{i}. **{r['shop']}** {r['total']}점 · 가장 약한 영역 {weakest} {r['by_category'][weakest]}점"
                             + ("" if r["improvement_done"] else " · 개선조치 미완료"))
            lines.append(f"\n**지침** · {res[0]['shop']}은(는) 재점검 우선 대상이에요.")
            lines.append(_link(f"{res[0]['shop']} 점검 상세", res[0]["path"]))
            lines.append(_link("QSC 대시보드 열기", T.get_qsc_results(None, brand_id)["screen_path"]))
        return {"answer": "\n".join(lines), "mode": "rule"}

    # 3) 레시피·매뉴얼 검색
    kind = intent if intent in ("recipe", "manual") else "any"
    wants_screen = intent == "screen" or any(w in n for w in T.CREATE_WORDS) or is_where
    if not wants_screen or kind != "any":
        hits = document_hits if document_hits is not None else T.search_docs(
            msg, kind, brand_id, role=role, query_vector=query_vector)
        if hits and hits[0].get("out_of_scope"):
            return {"answer": "이 브랜드에 등록된 레시피와 매뉴얼만 안내할 수 있어요.", "mode": "rule"}
        if hits and hits[0].get("edit_unavailable"):
            return {"answer": "챗봇에서는 등록된 문서의 내용을 조회할 수 있어요. 문서를 수정하려면 관리 화면을 이용해 주세요.", "mode": "rule"}
        if hits and hits[0].get("matched_ingredient"):
            h = hits[0]
            names = ", ".join(f"**{name}**" for name in h["candidates"])
            ingredient = h["matched_ingredient"]
            return {"answer": f"재료 목록에 {ingredient}{_josa(ingredient, '이', '가')} 있는 음료예요.\n- {names}", "mode": "rule"}
        if hits and hits[0].get("uncertain"):
            names = ", ".join(f"**{name}**" for name in hits[0]["candidates"])
            prefix = "관련 메뉴가 여러 개예요. " if names else ""
            suffix = f"\n- {names}" if names else ""
            return {"answer": f"{prefix}어떤 메뉴나 문서를 찾으세요?{suffix}", "mode": "rule"}
        if hits and hits[0].get("variant_unavailable"):
            h = hits[0]
            sizes = ", ".join(h.get("sizes_unavailable", []))
            size_note = f" {sizes} 사이즈별 기준도 확인할 수 없어요." if sizes else ""
            lines = [f"**{h['title']}**의 {h['variant_unavailable']} 제조법은 등록된 자료에서 찾지 못했어요.{size_note}"]
            base = next((r for r in T.RECIPES if r["title"] == h["title"] and r["is_public"]), None)
            if base:   # 등록된 기본 레시피는 같이 보여준다 (사용자가 바로 참고할 수 있게)
                lines += ["", f"등록된 **{base['title']}** 기본 레시피예요.", "재료: " + ", ".join(base["ingredients"])]
                lines += [f"{i}. {step}" for i, step in enumerate(base["steps"], 1)]
                lines.append(_link("레시피 화면에서 보기", T.path_for("recipe", brand_id, keyword=base["title"], id=base["id"])))
            return {"answer": "\n".join(lines), "mode": "rule"}
        if hits and hits[0].get("private"):
            h = hits[0]
            return {"answer": f"**{h['title']}**은(는) **비공개 {'레시피라' if h['kind'] == 'recipe' else '매뉴얼이라'}** 내용을 안내할 수 없어요.\n"
                              "공개 여부를 바꾸거나 담당자에게 문의해 주세요.", "mode": "rule"}
        if hits:
            h = hits[0]
            if h["kind"] == "recipe":
                lines = [f"**{h['title']}** ({h['category']})", "재료: " + ", ".join(h["ingredients"])]
                if h.get("sizes_unavailable"):
                    sizes = ", ".join(h["sizes_unavailable"])
                    lines.append(f"{sizes} 사이즈별 기준은 등록돼 있지 않아 기본 레시피를 안내해요.")
                lines += [f"{i}. {s}" for i, s in enumerate(h["steps"], 1)]
                lines.append(_link("레시피 화면에서 보기", h["path"]))
            else:
                lines = [f"**{h['title']}** ({h['category']})" + (f" · {h['label']}" if h.get("label") else "")]
                detail = T.manual_detail(msg, h, query_vector)
                if detail:
                    label, evidence = detail
                    if evidence:
                        lines.extend(f"**근거 항목** · {item}" for item in evidence)
                    else:
                        lines.append(f"요청하신 **{label}**에 바로 대응하는 항목을 특정하지 못했어요. 아래는 등록된 매뉴얼 본문 전체예요.")
                        lines.extend(f"- {item}" for item in h["body"])
                else:
                    if h.get("body_evidence"):
                        lines.append(f"**관련 항목** · {h['body_evidence']}")
                    lines.extend(f"- {item}" for item in h["body"])
                lines.append(_link("매뉴얼 열기", h["path"]))
            others = [x["title"] for x in hits[1:]]
            if others:
                lines.append("\n비슷한 문서: " + ", ".join(others))
            return {"answer": "\n".join(lines), "mode": "rule"}
        if kind != "any":
            screen = "recipe" if kind == "recipe" else "manual"
            return {"answer": f"'{msg}'와 일치하는 {('레시피를' if kind == 'recipe' else '매뉴얼을')} 찾지 못했어요. 등록 여부를 확인해 보세요.\n"
                              + _link("목록 열기", T.path_for(screen, brand_id)), "mode": "rule"}



    # 4) 화면 안내
    if intent == "screen" and _REVIEW_SCREEN_REQUEST.search(n):
        screens = T.find_screen(T.menu_by_id("review_by_shop")["name"], brand_id, role=role)
    else:
        screens = T.find_screen(msg, brand_id, role=role, query_vector=query_vector)
    if isinstance(screens, dict) and screens.get("uncertain"):
        if query_vector is not None and intent == "screen":
            hits = T.search_docs(msg, "manual", brand_id, role=role, query_vector=query_vector)
            if hits and hits[0].get("body_evidence"):
                return _rule_answer(msg, n, False, "manual", brand_id, role, query_vector, document_hits=hits) | {
                    "intent": "manual (body evidence)"}
        return {"answer": "어떤 프랜솔 화면을 찾으시나요? 메뉴 이름이나 하려는 작업을 조금 더 구체적으로 알려 주세요.", "mode": "rule"}
    if isinstance(screens, dict):  # 가장 잘 맞는 메뉴가 권한 밖
        d = screens["denied"]
        lines = [f"**{d['name']}**({d['location']}) 메뉴는 **{screens['role']} 계정에서는 볼 수 없어요.**",
                 "필요하면 본부 마스터 계정 관리자에게 요청해 주세요."]
        return {"answer": "\n".join(lines), "mode": "rule"}
    if screens:
        s = screens[0]
        lines = [f"**{s['name']}** 화면에서 할 수 있어요.", f"- 위치: {s['location']} > {s['name']}", f"- {s['desc']}"]
        if s["opens_create_form"]:
            lines.append("- 버튼을 누르면 **새로 만들기 창이 열린 상태**로 이동해요.")
        lines.append(_link(f"{s['name']}(으)로 이동", s["path"]))
        if len(screens) > 1:
            lines.append("\n관련 화면: " + " · ".join(_link(x["name"], x["path"]) for x in screens[1:]))
        return {"answer": "\n".join(lines), "mode": "rule"}

    return {"answer": "질문을 이해하지 못했어요. 이렇게 물어보세요.\n- 아이스 아메리카노 레시피 알려줘\n- 어제 리뷰 안 좋았던 매장은?\n"
                      "- 부산서면점 QSC 결과 어때?\n- 교육 이수율 어디서 봐?", "mode": "rule"}
