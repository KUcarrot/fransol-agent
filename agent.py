"""프랜솔 AI 에이전트.

- claude 모드: ANTHROPIC_API_KEY(또는 ant auth login)가 있으면 Claude가 질문을 이해하고 도구를 골라 답한다.
- rule 모드: 키가 없을 때. 키워드 규칙으로 같은 도구를 호출한다(데모·오프라인용).
두 모드 모두 tools.py의 같은 도구만 쓰므로, 숫자와 데이터는 항상 실제 데이터에서 나온다.
답변 속 [버튼 이름](/brand/...) 링크는 화면에서 '이동' 버튼으로 바뀐다.
"""
import json
import os
import re

import embed as E
import normalize as N
import tools as T

MODE = os.environ.get("AGENT_MODE") or ("claude" if os.environ.get("ANTHROPIC_API_KEY") else "rule")
MODEL = os.environ.get("AGENT_MODEL", "claude-opus-5-5")


def reply(message, history=None, brand_id=298, role=T.DEFAULT_ROLE):
    """role: 로그인한 사용자 역할 (staff=본사직원, master=본부 마스터). 권한 없는 메뉴는 안내하지 않는다."""
    if MODE == "claude":
        try:
            return _claude(message, history or [], brand_id, role)
        except Exception as e:  # 키 오류·네트워크 문제 시 규칙 모드로 대체
            out = _rule(message, brand_id, role)
            out["answer"] = f"(AI 연결 실패: {type(e).__name__} → 기본 모드로 답변)\n\n" + out["answer"]
            return out
    return _rule(message, brand_id, role)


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


def _intent(msg, *, query_vector=None, use_embedding=True):
    """질문 유형: 키워드가 있으면 키워드로, 없으면 임베딩(뜻이 가까운 예시 문장)으로 판단."""
    n = T._norm(msg)
    if any(w in n for w in ("등록현황", "플레이스")):
        return "screen", "keyword"
    if "매뉴얼" in n or "가이드" in n:
        return "manual", "keyword"
    if any(w in n for w in ("화내면", "클레임응대", "고객클레임")):
        return "manual", "keyword"
    if "레시피" in n or "렛시피" in n:
        return "recipe", "keyword"
    # 리뷰 내용 조회보다 화면 위치 질문을 우선한다.
    if any(w in n for w in N.REVIEW_WORDS) and any(
        w in n for w in ("어디", "화면", "메뉴", "페이지", "링크", "어디서")
    ):
        return "screen", "keyword"
    # 리뷰 신호 단어는 normalize.REVIEW_WORDS(공통 동의어 표)에서 온다.
    if any(w in n for w in N.REVIEW_WORDS):
        return "review", "keyword"
    if any(w in n for w in ["qsc", "점검", "심사", "청결점수", "위생점수"]):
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


def _sroberta_intent(msg, normalized, is_where, query_vector):
    keyword, _ = _intent(msg, use_embedding=False)
    if keyword == "screen" or any(word in normalized for word in ("등록현황", "플레이스")):
        return "screen", "keyword"
    menu = T.literal_menu(msg)
    if keyword is None and menu and any(T._norm(term) == normalized for term in (menu["name"], *menu["keywords"])):
        return "screen", "keyword"
    if keyword == "manual":
        return "manual", "keyword"
    if any(word in normalized for word in ("매뉴얼", "가이드", "가게문닫", "매장문닫", "매장열기전", "영업마감때")):
        return "manual", "keyword"
    if keyword == "review":
        # '리뷰 답글 다는 화면', '리뷰 화면 어디야'처럼 위치를 묻는 질문은 화면 안내로 (동근님 회귀)
        location_words = ("어디", "화면", "메뉴", "페이지", "링크", "어디서")
        if any(word in normalized for word in location_words):
            return "screen", "keyword"
        # '최근 3개월 리뷰'처럼 리뷰 단어만으로도 리뷰 조회로 본다 (기간·매장 조건은 뒤에서 처리)
        return keyword, "keyword"
    if keyword == "qsc" and ("qsc" in normalized or "매장점검" in normalized or T.find_shop(msg)
                             or ("매장" in normalized and any(word in normalized for word in ("위생점수", "청결점수", "심사점수")))):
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


def _rule(msg, brand_id, role=T.DEFAULT_ROLE):
    n = T._norm(msg)
    # 범위 밖 요청(삭제·숨김·연락처·예측)은 질문 유형 판단보다 먼저 확인: 임베딩이 의도를 다르게 분류해도 거절 안내가 유지되도록
    refusal = N.find_refusal(msg)
    if refusal:
        return {"answer": refusal, "mode": "rule", "intent": "refusal (normalize)"}
    query_vector = E.encode_query(msg) if E.available() else None
    if query_vector is not None and E.MODEL_NAME == E.SROBERTA:
        location_words = ("어디", "화면", "페이지", "위치", "링크", "메뉴경로", "사이드바", "확인하고싶", "보내려면")
        is_where = any(word in n for word in location_words)
        intent, how = _sroberta_intent(msg, n, is_where, query_vector)
    else:
        is_where = any(word in n for word in ("어디", "어떻게하", "메뉴", "화면", "하고싶", "하려면", "확인하고싶", "보고싶"))
        intent, how = _intent(msg, query_vector=query_vector, use_embedding=query_vector is not None)
    if how == "clarify":
        out = {"answer": "어떤 작업을 원하시는지 조금 더 알려 주세요. 프랜솔에서 조회할 매장, 레시피, 매뉴얼 또는 메뉴 이름을 알려 주시면 찾아볼게요.", "mode": "rule"}
    else:
        out = _rule_answer(msg, n, is_where, intent, brand_id, role, query_vector)
    out["intent"] = f"{intent or '-'} ({how})"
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


def _rule_answer(msg, n, is_where, intent, brand_id, role, query_vector=None):
    # 범위 밖 요청은 _rule에서 이미 확인함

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
        # 부정·긍정 필터 표현이 있으면 해당 감정만 집계 (synonyms §1)
        filt = N.has_filter(msg)
        st = T.get_review_stats(str(d1), str(d2), brand_id=brand_id, region=region, shops=shops or None,
                                sentiment=filt[0] if filt else None)
        ranking = st["worst_first"]
        if filt and not ranking:
            other = "긍정" if filt[0] == "부정" else "부정"
            return {"answer": f"최근 기간에 **{filt[0]} 리뷰**가 없어요. {other} 리뷰만 볼까요?", "mode": "rule"}
        scope = " · ".join(filter(None, (f"{region} 매장" if region else "", ", ".join(shops))))
        if not ranking:
            prefix = f"**{scope}**의 " if scope else ""
            return {"answer": f"{prefix}{label}에 등록된 리뷰가 없어요.\n\n" + _link("리뷰 화면 열기", st["screen_path"]), "mode": "rule"}
        order = "별점이 있는 매장부터 평균 별점이 낮은 순이에요."
        if ranking[0]["avg_rating"] is None:
            order = "평균 AI 스코어가 낮은 매장 순이에요."
        filter_note = f" · {filt[0]} 리뷰만" if filt else ""
        lines = [f"**{label}({st['period']}) 리뷰 {st['total_reviews']}건** 기준{filter_note}" + (f" · {scope}" if scope else f", {order}")]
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
        if worst["top_issues"] and worst["avg_rating"] is not None and worst["avg_rating"] < 3.5:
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
        res = T.get_qsc_results(shop, brand_id)["results_lowest_first"]
        if not res:
            return {"answer": f"**{shop or '전체 매장'}**의 QSC 점검 기록이 없어요.", "mode": "rule"}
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
            lines = ["**최근 QSC 점검 결과 하위 3개 매장**이에요."]
            for i, r in enumerate(res[:3], 1):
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
    # 공통 메뉴 조각('라테', '아메리카노' 등)만으로 물으면 여러 메뉴 후보를 되묻기 (synonyms 규칙 1)
    # 정지어를 뺀 질문이 조각과 정확히 같을 때만(오렌지라떼처럼 구체 이름이 섞이면 검색 결과 우선)
    term, menu_hits = N.generic_menu_candidates(msg)
    if term and menu_hits and not wants_screen and N._plain(msg) == N._plain(term):
        names = ", ".join(f"**{h}**" for h in menu_hits)
        return {"answer": f"'{term}' 관련 메뉴가 여러 개예요. 어떤 메뉴를 찾으세요?\n- {names}", "mode": "rule"}
    if not wants_screen or kind != "any":
        hits = T.search_docs(msg, kind, brand_id, role=role, query_vector=query_vector)
        if hits and hits[0].get("private"):
            h = hits[0]
            return {"answer": f"**{h['title']}**은(는) **비공개 {'레시피라' if h['kind'] == 'recipe' else '매뉴얼이라'}** 내용을 안내할 수 없어요.\n"
                              "공개 여부를 바꾸거나 담당자에게 문의해 주세요.", "mode": "rule"}
        if hits:
            h = hits[0]
            if h["kind"] == "recipe":
                lines = [f"**{h['title']}** ({h['category']})", "재료: " + ", ".join(h["ingredients"])]
                lines += [f"{i}. {s}" for i, s in enumerate(h["steps"], 1)]
                lines.append(_link("레시피 화면에서 보기", h["path"]))
            else:
                lines = [f"**{h['title']}** ({h['category']})" + (f" · {h['label']}" if h.get("label") else "")] + [f"- {b}" for b in h["body"]]
                lines.append(_link("매뉴얼 열기", h["path"]))
            others = [x["title"] for x in hits[1:]]
            if others:
                lines.append("\n비슷한 문서: " + ", ".join(others))
            return {"answer": "\n".join(lines), "mode": "rule"}
        if kind != "any":
            screen = "recipe" if kind == "recipe" else "manual"
            return {"answer": f"'{msg}'와 일치하는 {('레시피' if kind == 'recipe' else '매뉴얼')}를 찾지 못했어요. 등록 여부를 확인해 보세요.\n"
                              + _link("목록 열기", T.path_for(screen, brand_id)), "mode": "rule"}



    # 4) 화면 안내
    # 리뷰 관련 화면 위치 질문은 메뉴명 자체로 검색해 안정적으로 안내한다.
    screen_query = "지점별 리뷰현황" if intent == "screen" and any(
        w in n for w in N.REVIEW_WORDS
    ) and any(w in n for w in ("어디", "화면", "메뉴", "페이지", "링크", "어디서")) else msg
    screens = T.find_screen(screen_query, brand_id, role=role, query_vector=query_vector)
    if isinstance(screens, dict) and screens.get("uncertain"):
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


# =====================================================================
# claude 모드 (Messages API + 도구 호출 루프)
# =====================================================================
TOOLS = [
    {"name": "search_docs", "description": "프랜솔에 등록된 레시피·매뉴얼을 검색한다. 메뉴명 줄임말(아아, 뜨아 등)도 검색된다. 결과의 path는 해당 문서 화면 주소. private=true인 결과는 비공개 문서라 내용을 안내하면 안 된다.",
     "input_schema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "검색어. 예: 아이스 아메리카노, 위생 관리"},
         "kind": {"type": "string", "enum": ["any", "recipe", "manual"]}}, "required": ["query", "kind"], "additionalProperties": False}},
    {"name": "get_review_stats", "description": "기간과 선택한 지역·매장 조건으로 플랫폼 리뷰를 집계한다. 지역은 매장 목록의 지역값(예: 서울, 부산)이다. 등록된 별점의 평균과 표본 수, 평균 AI 스코어(5점 만점), 부정 리뷰 수, 부정 리뷰에 언급된 주제와 대표 본문을 반환한다. 별점이나 답글 기록이 없으면 관련 값은 null이다.",
     "input_schema": {"type": "object", "properties": {
         "date_from": {"type": "string", "description": "YYYY-MM-DD"}, "date_to": {"type": "string", "description": "YYYY-MM-DD"},
         "shop": {"type": "string", "description": "한 매장의 등록명(선택). 예: 홍대점"},
         "shops": {"type": "array", "items": {"type": "string"}, "minItems": 1, "description": "여러 매장을 비교할 때 사용하는 등록명 목록"},
         "region": {"type": "string", "description": "지역명(선택). 예: 서울, 부산"}}, "required": ["date_from", "date_to"], "additionalProperties": False}},
    {"name": "get_qsc_results", "description": "매장별 최근 QSC(품질·서비스·청결) 점검 결과를 점수 낮은 순으로 돌려준다. 총점, 영역별 점수, 감점 항목, 지난 점검 대비, 개선조치 여부 포함.",
     "input_schema": {"type": "object", "properties": {"shop": {"type": "string", "description": "매장명(선택)"}}, "additionalProperties": False}},
    {"name": "find_screen", "description": "사용자가 하려는 일에 맞는 프랜솔 메뉴 화면을 찾는다. 결과에 메뉴 위치, 기능 설명, 이동 주소(path)가 있다. '만들기/등록' 의도면 생성 창이 열린 주소를 줄 수도 있다.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string", "description": "하려는 일. 예: 교육 이수율 확인, 점검표 만들기"}},
                      "required": ["query"], "additionalProperties": False}},
]

SYSTEM = """너는 프랜차이즈 본사용 SaaS '프랜솔(FranSOL)' PC웹 우측 하단의 AI 도우미다. 사용자는 프랜차이즈 본사 직원이다.
오늘 날짜는 {today}이다. 지금 사용자는 '{role}' 계정이다. find_screen 결과에 denied가 있으면 그 메뉴는 이 계정에서 볼 수 없다고 안내하고 링크를 주지 않는다. '어제', '지난주' 같은 표현은 이 날짜 기준으로 계산한다.

할 일
- Lv1 조회: 레시피·매뉴얼 내용, 리뷰 분석, QSC 결과를 도구로 조회해 요약하고, 본사가 취할 지침(다음 행동)을 한두 줄 제시한다.
- Lv2 안내: 기능 위치와 사용법을 설명하고 해당 화면으로 이동할 링크를 준다.

규칙
- 데이터·숫자·메뉴 위치는 반드시 도구 결과에서만 가져온다. 도구에 없는 내용은 모른다고 말한다.
- 리뷰 조회 요청에 지역이나 매장이 명시되면 해당 조건을 도구에 전달한다.
- 답변은 한국어, 짧게(5~8줄). 핵심 숫자는 **굵게**.
- 이동 링크는 도구 결과의 path를 그대로 써서 마크다운 링크로 쓴다. 예: [레시피 화면에서 보기](/brand/298/recipe?keyword=...)
  링크는 답변 끝에 1~3개. path를 지어내지 않는다.
- find_screen 결과에 uncertain이 있으면 찾는 메뉴나 하려는 일을 확인한다.
- 지침은 관련 매뉴얼(search_docs)이나 화면(find_screen)과 연결되면 링크를 함께 준다."""


def _run_tool(name, args, brand_id, role=T.DEFAULT_ROLE):
    if name == "search_docs":
        return T.search_docs(args["query"], args.get("kind", "any"), brand_id, role=role)
    if name == "get_review_stats":
        return T.get_review_stats(
            args["date_from"], args["date_to"], args.get("shop"), brand_id,
            region=args.get("region"), shops=args.get("shops"),
        )
    if name == "get_qsc_results":
        return T.get_qsc_results(args.get("shop"), brand_id)
    if name == "find_screen":
        return T.find_screen(args["query"], brand_id, role=role)
    return {"error": f"unknown tool {name}"}


_client = None


def _claude(message, history, brand_id, role=T.DEFAULT_ROLE):
    global _client
    import anthropic
    if _client is None:
        _client = anthropic.Anthropic()
    messages = [{"role": h["role"], "content": h["content"]} for h in history[-8:] if h.get("content")]
    messages.append({"role": "user", "content": message})
    used = []
    for _ in range(6):
        resp = _client.beta.messages.create(
            model=MODEL, max_tokens=4000,
            system=SYSTEM.format(today=T.TODAY.isoformat(), role=T.ROLE_NAMES.get(role, role)),
            tools=TOOLS, messages=messages,
            output_config={"effort": "low"},          # 채팅 응답 속도 우선
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            return {"answer": "이 요청에는 답변할 수 없어요.", "mode": "claude", "tools": used}
        if resp.stop_reason != "tool_use":
            text = "".join(b.text for b in resp.content if b.type == "text")
            return {"answer": text, "mode": "claude", "tools": used}
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                used.append(b.name)
                try:
                    out = _run_tool(b.name, b.input, brand_id, role)
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, ensure_ascii=False)})
                except Exception as e:
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(e), "is_error": True})
        messages.append({"role": "user", "content": results})
    return {"answer": "답변을 만드는 데 실패했어요. 질문을 조금 더 구체적으로 해 주세요.", "mode": "claude", "tools": used}
