"""프랜솔 AI 에이전트.

답변은 항상 서버가 만든다 (규칙 + 임베딩 검색, tools.py의 데이터).
AI(LLM)를 켜면(llm.py, LLM_PROVIDER) 규칙이 질문을 이해하지 못했을 때만 AI에 '질문 문장'을 보내
질문 유형·매장·기간 같은 조건을 받아 오고, 그 조건으로 다시 서버가 답을 만든다.
AI에는 조회 결과(리뷰 본문·점수 등)를 보내지 않는다.
답변 속 [버튼 이름](/brand/...) 링크는 화면에서 '이동' 버튼으로 바뀐다.
"""
import os
import re

import chat_planner as P
import embed as E
import intent_classifier as C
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
    provider = C.provider_name()
    planned = provider in {"jeff", "jev"}
    pointed = None if planned else _pointing(message, history or [])
    if pointed:
        return {"answer": pointed, "mode": "rule", "intent": "- (previous answer link)", "role": role, "routing": "legacy"}
    message = N.fix_typos(T.correct_recipe_request(message))
    if planned:
        routing = provider
        if _only_pointer(message):
            out = _planned_pointer(message, history or [], brand_id, role)
        else:
            query, message = _planned_follow_up(message, history or [])
            try:
                out = _planned_answer(message, query, brand_id, role, provider)
            except (C.ClassificationUnavailable, P.PlanningUnavailable) as error:
                # The rule-only path keeps the chat usable without calling the unavailable models.
                out = _rule(query, brand_id, role)
                out["fallback_reason"] = "classifier_unavailable" if isinstance(error, C.ClassificationUnavailable) else "planner_unavailable"
                routing = "legacy"
    else:
        message = _follow_up(message, history or [])
        out = _answer(message, brand_id, role)
        routing = "legacy"
    out["routing"] = routing
    if message != asked:
        out["understood_as"] = message
    return out


_POINTER = re.compile(r"^\s*(?:그거|그것|그건|이거|이것|저거|거기|그\s*화면|그\s*내용)")
_PREVIOUS_LINK = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])+)\]\((/[^)\s]+)\)")


def _pointing(message, history):
    """앞 답이 있을 때 '그거 어디서 봐?', '그거 더 자세히' → 앞 답의 화면 링크를 다시 보여준다.
    앞 대화가 없거나 앞 답에 링크가 없으면 None (그냥 '그거'만으로는 알 수 없어 되묻게 둔다)."""
    if not history or history[-1].get("role") != "assistant" or not _POINTER.search(message):
        return None
    links = _PREVIOUS_LINK.findall(history[-1].get("content") or "")
    t = T._norm(message)
    if not links or not re.search(r"어디|화면|자세히|자세한|더보|상세|열어", t):
        return None
    head = "자세한 내용은 아래 화면에서 볼 수 있어요." if re.search(r"자세|더보|상세", t) else "앞에서 안내한 내용은 아래 화면에서 볼 수 있어요."
    return head + "\n" + "\n".join(_link(label, path) for label, path in links)


_YES = re.compile(r"^(?:응|네|넵|넹|예|어|ㅇㅇ|ㅇ|좋아|그래|그거|보여줘|알려줘)(?:요)?[.!~]*$")


def _follow_up(message, history):
    """바로 앞 답이 매장 후보를 되물은 것이고 사용자가 후보 이름만 답했으면 앞 질문에 이어 붙인다.
    예) '홍대 리뷰 어때?' → (홍대입구점/홍대점 중 어느 매장?) → '홍대점'  ⇒  '홍대점 리뷰 어때?'"""
    if len(history) < 2 or history[-1].get("role") != "assistant" or history[-2].get("role") != "user":
        return message
    asked, answer = history[-2].get("content") or "", history[-1].get("content") or ""
    if "궁금하신가요" in answer:   # '요즘 어때?' → (리뷰가 궁금하신가요?) → '응' / '부정 리뷰'
        options = [line[2:].strip() for line in answer.splitlines() if line.startswith("- ")]
        if options and _YES.match(message.strip()):
            return options[0]
    narrow_first = re.match(r"^(?:그\s*중|거기서|여기서|이\s*중)", message.strip())
    shop_named = T.find_shop(asked) or next(iter(re.findall(r"\*\*([^*]+점)\*\*", answer)), None)
    if not narrow_first and shop_named in T.SHOP_NAMES and _THAT_SHOP.search(T._norm(message)):
        # '그 매장 왜 그래?' → 앞에서 본 매장 이름으로 바꾼다
        return re.sub(r"(?:그|이|저)\s*(?:매장|가게|지점|곳)|거기", shop_named, message, count=1)
    narrow = re.match(r"^(?:그\s*중(?:에)?(?:서)?|거기서|여기서|이\s*중(?:에)?(?:서)?)\s*(.+)", message.strip())
    if narrow and not answer.startswith(UNSURE_PREFIXES):   # '홍대점 리뷰 보여줘' → '그중 안 좋은 것만'
        base = _REQUEST_TAIL.sub("", re.sub(r"\s*(?:어때|어땠어|있어)\??$", "", asked.strip()))
        return f"{base} {narrow.group(1)}"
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
    if _only_pointer(message):
        return out   # '그거 어디서 봐?'처럼 가리키는 말뿐이면 AI가 대상을 지어내므로 보내지 않고 되묻는다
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


_BUSINESS_NAMES = {
    "review": "매장 리뷰", "qsc": "QSC 점검", "manual": "매뉴얼",
    "recipe": "레시피", "education": "LMS 교육",
}
_CLARIFY = "어떤 작업을 원하시는지 조금 더 알려 주세요."
_OUTSIDE = "프랜솔에서 지원하는 업무 범위를 벗어난 질문이에요. 매장 리뷰, QSC, 매뉴얼, 레시피, LMS 교육을 안내할 수 있어요."
_MISSING_CONDITION = {
    "shop": "어느 매장을 조회할까요?", "period": "어느 기간을 조회할까요?",
    "document": "어떤 메뉴의 레시피나 어떤 문서를 찾으시나요?", "menu": "어떤 프랜솔 화면을 찾으시나요?",
}


def _planned_pointer(message, history, brand_id, role):
    # Client history supplies candidate paths only. Rebuild links from authorized menu IDs.
    links = {}
    previous = history[-1].get("content") if history and history[-1].get("role") == "assistant" else None
    if isinstance(previous, str):
        allowed = {
            T.path_for(key, brand_id): T.menu_by_id(key)["name"]
            for keys in P.MENUS.values() for key in keys if T.can_see(T.menu_by_id(key), role)
        }
        for _, path in _PREVIOUS_LINK.findall(previous):
            base = path.partition("?")[0]
            if base in allowed:
                links[base] = allowed[base]
    if not links:
        return {"answer": "어떤 프랜솔 화면을 찾으시나요? 메뉴 이름을 알려 주세요.",
                "mode": "rule", "intent": "- (clarify pointer)", "role": role}
    detail = re.search(r"자세|더보|상세", T._norm(message))
    head = "자세한 내용은 아래 화면에서 볼 수 있어요." if detail else "앞에서 안내한 내용은 아래 화면에서 볼 수 있어요."
    return {"answer": head + "\n" + "\n".join(_link(name, path) for path, name in links.items()),
            "mode": "rule", "intent": "- (previous answer link)", "role": role}


def _planned_follow_up(message, history):
    if len(history) >= 2 and history[-1].get("role") == "assistant" and history[-2].get("role") == "user":
        previous = history[-1].get("content", "")
        asked = history[-2].get("content", "")
        if isinstance(previous, str) and isinstance(asked, str) and asked:
            selection = re.sub(r"(?:이요|요|[?!.\s])+$", "", message.strip())
            choices = set(previous.split("**")[1::2]) & set(_BUSINESS_NAMES.values())
            if previous.startswith(_CLARIFY) and selection in choices:
                return asked, f"{asked}\n사용자가 선택한 업무: {selection}"
            if previous == _MISSING_CONDITION["shop"] and selection in T.SHOP_NAMES:
                query = f"{asked} {selection}"
                return query, query
            if previous == _MISSING_CONDITION["period"] and N.find_period(selection):
                query = f"{asked} {selection}"
                return query, query
            n = T._norm(message)
            if _THAT_SHOP.search(n) and _WHY.search(n) and N.review_signal(asked):
                shop = T.find_shop(asked)
                if shop in T.SHOP_NAMES:
                    query = f"{shop} 부정 리뷰"
                    return query, query
    query = _follow_up(message, history)
    return query, query


def _planned_answer(message, query, brand_id, role, provider):
    if guarded := _guard(query, role):
        return guarded
    result = {"mode": "rule", "role": role, "search": "planned"}
    n = T._norm(query)
    if clarification := _what_to_show(query, n) or _vague_answer(query, n, brand_id):
        text = _PREVIOUS_LINK.sub("", clarification).strip()
        return result | {"answer": text, "intent": "- (clarify topic)"}
    if split := _compound_parts(query, n):
        parts, tail = split
        return _planned_compound([f"{part} {tail}" for part in parts], brand_id, role, provider, result)
    try:
        category = C.classify(message)
    except C.QuestionRejected as error:
        return result | {"answer": str(error), "intent": "- (question rejected)"}
    candidate = _second_category(category, query, n)
    if provider == "jeff" and candidate:
        try:
            expanded = f"{message} 레시피 목록" if candidate == "recipe" else message
            category = C.classify(expanded, alternatives=(candidate, category))
            if candidate == "recipe" and category == candidate:
                message = expanded
        except (C.QuestionRejected, C.ClassificationUnavailable):
            pass
    result["classification"] = {"provider": provider, "category": category}
    plan, sent = P.plan(message, category)
    if plan is None:
        result["llm"] = {"provider": L.PROVIDER_NAME, "sent": {"sent": sent}}
        return result | {"answer": "질문의 동작을 확인하지 못했어요. 잠시 후 다시 시도해 주세요.",
                         "intent": "- (planner unavailable)"}
    result["llm"] = {"provider": L.PROVIDER_NAME, "model": L.model_name(), "sent": {"sent": sent},
                     "category": plan.category, "action": plan.action}
    if plan.category != category:
        options = [_BUSINESS_NAMES[label] for label in (category, plan.category) if label in _BUSINESS_NAMES]
        answer = _CLARIFY
        if len(options) == 2:
            answer += f" **{options[0]}**, **{options[1]}** 중 어느 쪽을 찾으시나요?"
        elif options:
            answer += f" **{options[0]}**에서 어떤 내용을 보고 싶으신가요?"
        return result | {"answer": answer, "intent": "- (category mismatch)"}
    if category == "NULL":
        if _NAVIGATION.search(n) or re.search(r"어디서|보내려면|발송하려면", n):
            screens = T.find_screen(query, brand_id, role=role)
            if screen_answer := _screen_answer(screens):
                return result | screen_answer | {"intent": "NULL (registered screen)"}
        return result | {"answer": _OUTSIDE, "intent": "NULL (out of scope)"}
    if category in {"review", "qsc"} and all(
        T.can_see(T.menu_by_id(menu), role) for menu in ("review_by_shop", "qsc_dashboard")
    ):
        if overview := _shop_why(query, n, brand_id, role):
            return result | overview
    plan = _resolve_plan_action(plan, query)
    out = _execute_plan(plan, query, brand_id, role)
    if out is None:
        clarification = _MISSING_CONDITION.get(plan.missing, _CLARIFY)
        if category == "education" and plan.action == "read_document" and "교육자료" in n:
            clarification = "LMS의 **교육 관리**·**교육 현황** 중 하나를 찾으시나요, **신규 직원 교육** 매뉴얼을 찾으시나요?"
        return result | {"answer": clarification,
                         "intent": f"{category} (clarify)"}
    return result | out | {"mode": "llm", "intent": f"{category} ({plan.action})"}


_NAVIGATION = re.compile(r"화면|페이지|링크|메뉴경로|메뉴위치|어디(?:에)?서(?:봐|보|확인|조회|찾|열)")


def _second_category(category, message, normalized):
    """Ask Jeff to resolve a conflicting category when existing query parsers supply evidence."""
    if category == "review" and N.qsc_score_question(message):
        return "qsc"
    if (category == "manual" and re.search(r"몇건|건수", normalized)
            and T.find_shops(message) and N.review_filters(message).get("sentiment")):
        return "review"
    if category == "NULL":
        if _LIST_WORDS.search(normalized) and any(word in normalized for word, _ in _RECIPE_GROUPS):
            return "recipe"
        if N.operating_phase(normalized) and re.search(r"할일|해야할|뭐해|체크리스트", normalized):
            return "manual"
    return None


def _resolve_plan_action(plan, message):
    n = T._norm(message)
    if (plan.category == "review" and plan.action in {"open_screen", "clarify"}
            and not _NAVIGATION.search(n) and not _REVIEW_SCREEN_REQUEST.search(n)
            and N.review_signal(message) and T.find_shops(message)
            and T.resolve_date_range(message)[2] != "최근 7일"):
        return plan.model_copy(update={"action": "query_data"})
    if (plan.category == "education" and plan.action in {"query_data", "clarify"}
            and re.search(r"이수율|수강현황|교육현황|교육.*다들었|미이수|미수강", n)):
        return plan.model_copy(update={"action": "open_screen"})
    if (plan.category in {"review", "qsc"} and plan.action == "compare_periods"
            and len(T.find_shops(message)) >= 2 and len(set(_PERIOD_WORD.findall(n))) < 2):
        return plan.model_copy(update={"action": "query_data"})
    if plan.category == "recipe" and plan.action in {"query_data", "clarify"}:
        if T.is_recipe_ingredient_query(message):
            return plan.model_copy(update={"action": "read_document"})
        if (_NEW_DOCUMENT.search(n) and re.search(r"레시피|메뉴", n)
                or _LIST_WORDS.search(n) and any(word in n for word, _ in _RECIPE_GROUPS)):
            return plan.model_copy(update={"action": "list_documents"})
    if (plan.category in {"manual", "recipe"} and plan.action in {"open_screen", "clarify"}
            and "어디" not in n and not _NAVIGATION.search(n)
            and T.has_exact_public_document(message, plan.category)):
        return plan.model_copy(update={"action": "read_document"})
    if plan.action not in {"clarify", "query_data", "read_document"} or plan.category not in {"review", "qsc", "education"}:
        return plan
    explicit = _NAVIGATION.search(n) or (plan.category == "education" and any(word in n for word in HOWTO_WORDS))
    if not explicit:
        return plan
    menus = [T.menu_by_id(key) for key in P.MENUS[plan.category]]
    if T.literal_menu(message, menus=menus) or plan.category == "review" and _REVIEW_SCREEN_REQUEST.search(n):
        return plan.model_copy(update={"action": "open_screen"})
    return plan


def _planned_compound(parts, brand_id, role, provider, result):
    clarification = {"answer": "여러 요청 중에서 어떤 화면이나 자료를 먼저 찾으시나요?",
                     "intent": "- (compound clarify)"}
    try:
        categories = [C.classify(part) for part in parts]
    except C.QuestionRejected:
        return result | clarification
    result["classifications"] = [
        {"provider": provider, "category": category} for category in dict.fromkeys(categories)
    ]
    plans, sent = P.plan_many(parts, categories)
    result["llm"] = {"provider": L.PROVIDER_NAME, "model": L.model_name(), "sent": {"sent": sent}, "action": "compound"}
    if not plans or any(plan.category != category or category == "NULL"
                        for plan, category in zip(plans, categories, strict=True)):
        return result | clarification
    answers = []
    for part, plan in zip(parts, plans, strict=True):
        plan = _resolve_plan_action(plan, part)
        out = _execute_plan(plan, part, brand_id, role, compound=True)
        if not out:
            return result | clarification
        answers.append(out["answer"])
    return result | {"answer": "\n\n".join(answers), "mode": "llm", "intent": "multi (planned)"}


def _execute_plan(plan, message, brand_id, role, *, compound=False):
    category = plan.category
    if plan.action in {"clarify", "query_data"} and category == "manual" and not _NAVIGATION.search(T._norm(message)):
        if not T.can_see(T.menu_by_id("manual"), role):
            return None
        vector = E.encode_query(message) if E.available() else None
        hits = T.search_docs(message, "manual", brand_id, role=role, query_vector=vector)
        if hits and "id" in hits[0]:
            return _rule_answer(message, T._norm(message), False, "manual", brand_id, role,
                                query_vector=vector, document_hits=hits)
    if plan.action == "clarify":
        return None
    n = T._norm(message)
    menu_ids = P.MENUS[category]
    if plan.action == "open_screen":
        query = message
        if category == "education" and re.search(r"이수율|수강현황|교육현황|교육.*다들었|미이수|미수강", n):
            query = T.menu_by_id("education_status")["name"]
        if category == "review" and _REVIEW_SCREEN_REQUEST.search(n):
            menu = T.literal_menu(message, menus=[T.menu_by_id(key) for key in menu_ids])
            if menu is None:
                query = T.menu_by_id("review_by_shop")["name"]
        screens = T.find_screen(query, brand_id, role=role, menu_ids=menu_ids)
        return _screen_answer(screens)
    if plan.action in {"read_document", "list_documents"} and category in {"manual", "recipe"}:
        if T._OTHER_BRAND.search(message):
            return {"answer": "이 브랜드에 등록된 레시피와 매뉴얼만 안내할 수 있어요."}
        if not T.can_see(T.menu_by_id(category), role):
            return None
        if listed := _document_list(message, n, brand_id, role, category=category):
            return listed
        if plan.action == "list_documents":
            return None
        vector = E.encode_query(message) if E.available() else None
        if compound and category == "recipe":
            hits = T.search_docs(message, category, brand_id, role=role, query_vector=vector)
            variants = hits[0].get("candidates", []) if hits and hits[0].get("uncertain") else []
            if len(variants) == 2:
                answers = [_rule_answer(f"{name} 레시피", "", False, category, brand_id, role)["answer"]
                           for name in variants]
                return {"answer": "\n\n".join(answers)}
            return _rule_answer(message, n, False, category, brand_id, role, query_vector=vector, document_hits=hits)
        return _rule_answer(message, n, False, category, brand_id, role, query_vector=vector)
    if plan.action in {"query_data", "compare_periods"} and category in {"review", "qsc"}:
        if not T.can_see(T.menu_by_id(P.MENUS[category][0]), role):
            return {"answer": "이 계정에서는 해당 업무 데이터를 볼 수 없어요."}
        original_period = N.find_unsupported_period(message)
        supported_qsc_year = (category == "qsc" and _QSC_YEAR.search(message)
                              and N.qsc_stat(message) and not T.find_shops(message))
        if original_period and not supported_qsc_year and T.resolve_date_range(message)[2] == "최근 7일":
            return {"answer": f"'{original_period}' 기간 조회는 아직 지원하지 않아요. 어제·이번 주·이번 달·최근 30일 중에서 말씀해 주세요."}
        if category == "review":
            if compared := _period_compare(message, n, brand_id, role):
                return compared
        if plan.action != "compare_periods":
            return _rule_answer(message, n, False, category, brand_id, role)
    return None


_POINTER_WORDS = re.compile(r"그거|그것|그건|그게|이거|이것|이건|저거|저것|거기|여기|그|이|저")
_POINTER_ASK = re.compile(r"어디서|어디|더|자세히|자세하게|좀|다시|봐|보여|알려|설명|해|줘|주세요|요|야|[?!.~]")


def _only_pointer(message):
    """'그거 어디서 봐?', '그거 더 자세히 알려줘'처럼 가리키는 말 말고는 내용이 없으면 True."""
    n = T._norm(message)
    return bool(_POINTER_WORDS.search(n)) and not _POINTER_ASK.sub("", _POINTER_WORDS.sub("", n))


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
                                or T.find_shop(msg) or T.find_unknown_shop(msg) or N.review_topic(msg)
                                or T.resolve_date_range(msg)[2] != "최근 7일"   # 기간을 말한 리뷰 질문
                                or N.review_filters(msg)):   # 플랫폼·별점·답글 같은 리뷰 조건을 말한 질문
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


# ---------------- 모호한 질문: 무엇이 궁금한지 되묻고, 바로 갈 수 있는 화면을 같이 보여준다 ----------------
_FILLER = re.compile(r"좀|한번|혹시|요즘|요새|최근엔|최근|그냥|전체적으로|지금|우리")
_ASK_END = re.compile(r"(?:(?:보여|알려|봐|찾아)(?:줘|주세요|줄래요?|주실래요)?|어때요?|어떤가요?|어떻게돼|괜찮아|뭐있어|있어|[?!.~])+$")


def _vague_answer(msg, n, brand_id):
    """'요즘 어때?', '점수 좀 봐줘', '안 좋은 거 보여줘' → 되묻기 + 화면 링크. 해당 없으면 None."""
    core = _ASK_END.sub("", _FILLER.sub("", n))
    week = {"start": str(T.TODAY - T.timedelta(days=6)), "end": str(T.TODAY)}
    reviews = _link("지점별 리뷰 보기", T.path_for("review_by_shop", brand_id, **week))
    qsc = _link("QSC 대시보드 보기", T.path_for("qsc_dashboard", brand_id))
    asks_help = re.search(r"(?:뭐|무엇|뭘|무슨)(?:을|를)?(?:할수|할줄|도와|해줄|물어볼수)|사용법|도움말|쓰는법|기능(?:이|은)?(?:뭐|뭐야|알려)|뭐하는(?:애|거)", n)
    if asks_help and not any(w in n for w in _TOPIC_WORDS):
        return ("이런 걸 도와드릴 수 있어요.\n- 레시피·매뉴얼 찾기 (예: 바닐라라떼 레시피, 마감 체크리스트)\n"
                "- 리뷰 요약 (예: 어제 리뷰 안 좋았던 매장, 홍대입구점 지난주 리뷰)\n"
                "- QSC 점검 결과 (예: QSC 점수 낮은 매장, 부산서면점 QSC 결과)\n"
                "- 프랜솔 화면 위치 안내 (예: 교육 이수율 어디서 봐?)\n"
                "사람 상담이 필요하면 채널톡 상담원 연결을 이용해 주세요.")
    if (core == "" and re.search(r"어때|어떤가|괜찮", n)) or re.fullmatch(r"(?:분위기|상태|현황|상황|돌아가는거)(?:가|는|이)?", core):
        return ("리뷰가 궁금하신가요? 아래처럼 물어보시면 바로 보여 드려요.\n- 최근 7일 리뷰 요약\n- 최근 7일 부정 리뷰\n"
                "- QSC 점수 낮은 매장\n" + reviews + "\n" + qsc)
    if re.fullmatch(r"(?:점검)?점수|성적", core):
        return ("어떤 점수가 궁금하신가요? QSC 점검 점수와 리뷰 별점을 볼 수 있어요.\n- QSC 점수 낮은 매장\n"
                "- 최근 7일 별점 낮은 매장\n" + qsc + "\n" + reviews)
    if re.fullmatch(r"(?:안좋은|나쁜|별로인|문제있는|문제인)(?:거|것|게|곳|데|매장)?", core):
        bad = _link("부정 리뷰 보기", T.path_for("review_by_shop", brand_id, **week, sentiment="부정"))
        return ("안 좋은 리뷰가 궁금하신가요? 아래처럼 물어보시면 바로 보여 드려요.\n- 최근 7일 부정 리뷰\n"
                "- QSC 점수 낮은 매장\n" + bad + "\n" + qsc)
    return None


_WHY = re.compile(r"왜그래|왜그런|왜이래|무슨일|뭐가문제|문제야|왜안좋|왜나빠|왜그럼")
_THAT_SHOP = re.compile(r"(?:그|이|저)(?:매장|가게|지점|곳)|거기")


def _shop_why(msg, n, brand_id, role):
    """'그 매장 왜 그래?', '홍대입구점 왜 그래?' → 그 매장의 부정 리뷰 + 최근 QSC.
    매장을 모르면 최근 7일 부정 리뷰가 가장 많은 매장 기준으로 보여 주고 다른 매장이면 알려 달라고 한다."""
    exact = next(iter(T.find_shops(msg)), None)
    # '홍대입구점 상태 어때?'처럼 매장 + 상태만 물으면 리뷰 전체 + QSC (부정만 보지 않음)
    overview = (exact and not _WHY.search(n) and re.search(r"상태|어때|어떤가|괜찮|분위기|요즘", n)
                and not any(w in n for w in _TOPIC_WORDS) and not N.review_signal(msg))
    if not _WHY.search(n) and not overview:
        return None
    shop = exact or T.find_shop(msg)
    if not shop and not _THAT_SHOP.search(n):
        return None
    note = ""
    if not shop:
        week = T.get_review_stats(str(T.TODAY - T.timedelta(days=6)), str(T.TODAY), brand_id=brand_id, sentiment="부정")
        if not week["worst_first"]:
            return None
        shop = max(week["worst_first"], key=lambda r: r["reviews"])["shop"]
        note = (f"어느 매장인지 몰라서 최근 7일 부정 리뷰가 가장 많은 **{shop}** 기준으로 보여드려요. "
                "다른 매장이면 매장 이름을 알려 주세요.\n\n")
    period, mood = "최근 7일", "" if overview else "부정"
    recent = T.get_review_stats(str(T.TODAY - T.timedelta(days=6)), str(T.TODAY), shops=[shop], brand_id=brand_id,
                                sentiment=mood or None)
    if not recent["total_reviews"]:
        period = "최근 30일"
    parts = [_rule(f"{shop} {period} {mood} 리뷰".replace("  ", " "), brand_id, role)["answer"]]
    qsc = T.get_qsc_results(shop, brand_id)["results_lowest_first"]
    if qsc:
        r = qsc[0]
        weakest = min(r["by_category"], key=r["by_category"].get)
        items = "; ".join(text for _, text in r["deductions"]) or "없음"
        parts.append(f"**{shop} 최근 QSC** ({r['date']}) 총점 {r['total']}점 · 가장 약한 영역 {weakest} {r['by_category'][weakest]}점\n"
                     f"- 감점 항목: {items}\n" + _link(f"{shop} 점검 상세", r["path"]))
    else:
        parts.append(f"**{shop}**의 QSC 점검 기록은 없어요.")
    return {"answer": note + "\n\n".join(parts), "intent": "review+qsc (shop why)"}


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
    if re.search(r"우리(?:매장|가게|지점).{0,4}(?:상태|어때|어떄|어떤가|괜찮)", n):   # 로그인 매장 정보가 없어서 되묻는다
        return "어떤 걸 볼까요? 리뷰·QSC 점검 결과 중에서 말씀해 주세요. (예: 최근 7일 리뷰, QSC 점수 낮은 매장)"
    return None


def _review_order(n):
    """리뷰 집계 정렬: 'most'(리뷰 많은 순), 'best'(별점 높은 순), None(기본: 나쁜 순)."""
    if re.search(r"(?:제일|가장)?많(?:이|은|았|던)", n):
        return "most"
    if "안좋" not in n and re.search(r"좋은|좋았던|높은|최고|잘하는|잘된", n):
        return "best"
    return None


# ---------------- 한 질문에 여러 요청 ('A랑 B 같이 보여줘', 'A 알려주고 B도 보여줘') ----------------
_TOGETHER = re.compile(r"\s*도?\s*(?:같이|함께|각각|둘\s*다)\s*")
_CLAUSE = re.compile(r"(?:알려|보여|찾아)\s*주고\s*")
_JOIN = re.compile(r"\s*(?:이랑|랑|하고|그리고|,)\s+|(?<=[가-힣A-Za-z])(?:이랑|랑)\s*")
_REQUEST_TAIL = re.compile(r"\s*(?:좀\s*)?(?:보여|알려|찾아)\s*(?:줘|주세요|줄래|주실래요)[?.!]*$")
_TEMPERATURE_WORD = re.compile(r"(?i)^(?:ice|hot|아이스|따뜻한|차가운|뜨거운)(?![a-z])")
_ICE_HOT = {"ice": "아이스", "hot": "따뜻한"}


def _hot_ice(part):
    """'아메리카노 ICE R' → '아이스 아메리카노 R' (영문 온도 표기를 메뉴 이름 앞으로)."""
    m = re.search(r"(?i)\s(ice|hot)(?![a-z])", part)
    if not m:
        return part
    return f"{_ICE_HOT[m.group(1).lower()]} " + (part[:m.start()] + part[m.end():]).strip()


def _compound_parts(msg, n):
    """Split explicit parallel requests while keeping shop and period comparisons intact."""
    if not (_TOGETHER.search(msg) or _CLAUSE.search(msg)) or "비교" in n or len(T.find_shops(msg)) > 1:
        return None
    tail = _REQUEST_TAIL.search(msg)
    tail = tail.group(0).strip() if tail else "보여줘"
    body = _REQUEST_TAIL.sub("", _TOGETHER.sub(" ", msg))
    parts = [p.strip() for p in re.split(_CLAUSE.pattern + "|" + _JOIN.pattern, body) if p and p.strip()]
    if not 2 <= len(parts) <= 3:
        return None
    label = next((w for w in ("레시피", "매뉴얼") if w in T._norm(parts[-1])), None)
    fixed = []
    for i, part in enumerate(parts):
        if i and _TEMPERATURE_WORD.match(part):   # 'HOT R이랑 ICE R' → 앞 메뉴 이름을 이어 받는다
            part = f"{fixed[0].split()[0] if not _TEMPERATURE_WORD.match(fixed[0]) else fixed[0].split()[1]} {part}"
        part = re.sub(r"(레시피|매뉴얼|가이드|리뷰|후기|결과)도$", r"\1", part)   # '위생 매뉴얼도' → '위생 매뉴얼'
        part = re.sub(r"\s*(?:샷\s*수|몇\s*샷|용량|재료)$", " 레시피", part)   # 'ICE R 샷 수' → 레시피에서 확인
        own_request = N.review_signal(part) or re.search(r"매장|지점|가게|점수", part)
        if label and not own_request and not any(w in T._norm(part) for w in _TOPIC_WORDS):
            part = f"{part} {label}"
        fixed.append(_hot_ice(part).strip())
    return fixed, tail


def _combined_answer(msg, n, brand_id, role):
    """Render the legacy answer for each identified part."""
    split = _compound_parts(msg, n)
    if not split:
        return None
    fixed, tail = split
    answers, found = [], 0
    for part in fixed:
        out = _rule(f"{part} {tail}", brand_id, role)
        text = out["answer"]
        if text.startswith(UNSURE_PREFIXES):
            return None
        candidates = re.findall(r"\*\*(.+?)\*\*", text.split("\n", 2)[1]) if text.startswith("관련 메뉴가 여러 개예요") else []
        if 1 < len(candidates) <= 2:   # '아메리카노' → 아이스·따뜻한 둘 다 보여준다
            text = "\n\n".join(_rule(f"{name} 레시피", brand_id, role)["answer"] for name in candidates)
        missing = "찾지 못했어요" in text.split("\n")[0]
        found += not missing
        answers.append(text)
    if not found:
        return None
    return {"answer": "\n\n".join(answers), "intent": "multi (" + ", ".join(fixed) + ")"}


# ---------------- 목록 요청 ('레시피 전체 목록', '아이스 메뉴 다', '라떼 종류 전부', '이번 달 새로 올라온 레시피') ----------------
_LIST_WORDS = re.compile(r"전체|목록|리스트|전부|모두|다(?:보여|알려)|뭐(?:가)?있|어떤(?:거|게|것)있|종류")
_RECIPE_GROUPS = [
    ("논커피", lambda r: r["category2"] == "논커피"),
    ("아이스", lambda r: r["category1"] == "음료" and any(i.startswith("얼음") for i in r["ingredients"])),
    ("차가운", lambda r: r["category1"] == "음료" and any(i.startswith("얼음") for i in r["ingredients"])),
    ("따뜻한", lambda r: r["category1"] == "음료" and not any(i.startswith("얼음") for i in r["ingredients"])),
    ("라떼", lambda r: "라떼" in r["title"]),
    ("라테", lambda r: "라떼" in r["title"]),
    ("커피", lambda r: r["category2"] == "커피"),
    ("에이드", lambda r: r["category2"] == "에이드"),
    ("스무디", lambda r: r["category2"] == "스무디"),
    ("케이크", lambda r: r["category2"] == "케이크"),
    ("베이커리", lambda r: r["category2"] == "베이커리"),
    ("디저트", lambda r: r["category1"] == "디저트"),
    ("음료", lambda r: r["category1"] == "음료"),
]
_NEW_DOCUMENT = re.compile(r"새로|신규|최근(?:에)?(?:등록|추가|올라)|새(?:레시피|매뉴얼|메뉴)")


_BARE_DOCUMENT = re.compile(r"(?:레시피|매뉴얼|가이드)(?:는|은|가|이)?(?:좀)?(?:알려줘|알려주세요|보여줘|보여주세요|어디있어|어딨어|뭐있어|있어)?[?!.]*")


def _document_list(msg, n, brand_id, role, *, category=None):
    bare = _BARE_DOCUMENT.fullmatch(n)   # 이름 없이 '레시피 알려줘', '매뉴얼 어디 있어?' → 목록
    if not bare and (any(w in n for w in ("어디", "화면", "페이지")) or re.search(r"들어간|들어가는|넣은|넣는", n)):
        return None   # 화면 위치·재료 질문은 원래 흐름으로
    is_manual = category == "manual" if category else ("매뉴얼" in n or "가이드" in n)
    is_new = bool(_NEW_DOCUMENT.search(n))
    groups = []
    for word, test in _RECIPE_GROUPS:
        if word in n and not (word == "커피" and "논커피" in n) and not (word == "음료" and groups):
            groups.append((word, test))
    asks_list = bare or (_LIST_WORDS.search(n) and (groups or re.search(r"전체|목록|리스트|전부|모두", n)))
    if not (asks_list or is_new) or not any(w in n for w in ("레시피", "메뉴", "음료", "종류", "매뉴얼", "가이드", *[g for g, _ in groups])):
        return None
    if category == "manual" and groups:
        return None
    if is_manual and not groups:
        rows, kind, screen = T.MANUALS, "매뉴얼", "manual"
    else:
        rows, kind, screen = T.RECIPES, "레시피", "recipe"
    rows = [r for r in rows if r["is_public"] and all(test(r) for _, test in groups)]
    title = " ".join(g for g, _ in groups) + (" " if groups else "") + kind
    if is_new:
        d1, d2, label = T.resolve_date_range(msg)
        rows = [r for r in rows if str(d1) <= r["created_at"][:10] <= str(d2)]
        if not rows:
            return {"answer": f"**{label}**({d1} ~ {d2})에 새로 등록된 공개 {kind}{_josa(kind, '은', '는')} 없어요.\n"
                              + _link(f"{kind} 목록 열기", T.path_for(screen, brand_id)), "intent": f"{screen} (new list)"}
        title = f"{label}에 새로 등록된 {title}"
    if not rows:
        return None
    lines = [f"**{title}** {len(rows)}개예요."]
    for r in rows:
        extra = f" · 등록 {r['created_at'][:10]}" if is_new else ""
        lines.append(f"- **{r['title']}** ({r['category2'] or r['category1']}){extra}")
    lines.append("\n메뉴 이름으로 물어보시면 재료와 만드는 순서를 알려 드려요." if kind == "레시피" else "\n매뉴얼 이름으로 물어보시면 내용을 보여 드려요.")
    lines.append(_link(f"{kind} 목록 열기", T.path_for(screen, brand_id)))
    return {"answer": "\n".join(lines), "intent": f"{screen} (list)"}


# ---------------- 두 기간 비교 ('지난주랑 이번 주 별점 비교', '지난달보다 이번 달 부정 리뷰 늘어난 매장') ----------------
_PERIOD_WORD = re.compile(r"그제|어제|오늘|지난주|저번주|이번주|지난달|저번달|이번달")


def _period_compare(msg, n, brand_id, role):
    words = list(dict.fromkeys(_PERIOD_WORD.findall(n)))
    if len(words) != 2 or not re.search(r"비교|보다|대비|늘|줄|차이|변화|달라", n):
        return None
    if not (N.review_signal(msg) or re.search(r"별점|평점|부정|긍정|불만|칭찬", n)):
        return None
    filters = N.review_filters(msg)
    if re.search(r"불만|부정", n) and "sentiment" not in filters:
        filters["sentiment"] = "부정"
    shops = T.find_shops(msg)
    region = next(iter(T.find_review_regions(msg)), None)
    stats = []
    for word in words:
        d1, d2, label = T.resolve_date_range(word)
        stats.append((label, d1, d2, T.get_review_stats(str(d1), str(d2), brand_id=brand_id, region=region,
                                                       shops=shops or None, **filters)))
    (label1, a1, b1, s1), (label2, a2, b2, s2) = sorted(stats, key=lambda x: x[1])
    by_rating = bool(re.search(r"별점|평점", n))
    scope = " · ".join(filter(None, (f"{region} 매장" if region else "", ", ".join(shops),
                                     f"{filters['sentiment']} 리뷰만" if "sentiment" in filters else "")))
    short = lambda d: f"{d.month}/{d.day}"
    star = lambda st: f"평균 ★{st['avg_rating']:.2f} ({st['rated_count']}건)" if st["avg_rating"] is not None else "별점 없음"
    lines = [f"**{label1.split('(')[0]} vs {label2.split('(')[0]} 리뷰 비교**" + (f" · {scope}" if scope else ""),
             f"- {label1.split('(')[0]}({short(a1)}~{short(b1)}): 리뷰 {s1['total_reviews']}건 · {star(s1)}",
             f"- {label2.split('(')[0]}({short(a2)}~{short(b2)}): 리뷰 {s2['total_reviews']}건 · {star(s2)}"]
    if b2 == T.TODAY:
        lines.append(f"  ({label2.split('(')[0]}{_josa(label2.split('(')[0], '은', '는')} 오늘({short(T.TODAY)})까지만 집계돼서 건수가 적을 수 있어요.)")
    before = {r["shop"]: r for r in s1["worst_first"]}
    after = {r["shop"]: r for r in s2["worst_first"]}
    rows = []
    for shop in dict.fromkeys([*before, *after]):
        x, y = before.get(shop), after.get(shop)
        if by_rating:
            r1, r2 = (x or {}).get("avg_rating"), (y or {}).get("avg_rating")
            if r1 is None or r2 is None:
                continue
            rows.append((shop, round(r2 - r1, 2), f"★{r1} → ★{r2}"))
        else:
            c1, c2 = (x or {}).get("reviews", 0), (y or {}).get("reviews", 0)
            rows.append((shop, c2 - c1, f"{c1}건 → {c2}건"))
    direction = "up" if re.search(r"늘|많아|증가|올랐|오른", n) else "down" if re.search(r"줄|적어|감소|떨어|내려", n) else None
    if direction == "up":
        rows = sorted((r for r in rows if r[1] > 0), key=lambda r: -r[1])
    elif direction == "down":
        rows = sorted((r for r in rows if r[1] < 0), key=lambda r: r[1])
    else:
        rows = sorted(rows, key=lambda r: r[1])
    what = "평균 별점" if by_rating else ("부정 리뷰 수" if filters.get("sentiment") == "부정" else "리뷰 수")
    head = {"up": f"{what}가 늘어난 매장", "down": f"{what}가 줄어든 매장"}.get(direction, f"매장별 {what} 변화")
    if not rows:
        lines.append(f"\n{head}은 없어요.")
    else:
        lines.append(f"\n**{head}** ({len(rows)}곳)")
        lines += [f"{i}. **{shop}** {text} (" + (f"{diff:+}" if diff else "변화 없음") + ")" for i, (shop, diff, text) in enumerate(rows[:5], 1)]
    lines.append(_link(f"{label2.split('(')[0]} 리뷰현황 열기", s2["screen_path"]))
    return {"answer": "\n".join(lines), "intent": "review (period compare)"}


def _guard(msg, role):
    # 범위 밖 요청(삭제·숨김·연락처·예측)은 질문 유형 판단보다 먼저 확인: 임베딩이 의도를 다르게 분류해도 거절 안내가 유지되도록
    refusal = N.find_refusal(msg)
    if refusal:
        return {"answer": refusal, "mode": "rule", "intent": "refusal (normalize)"}
    private = T.private_document(msg)
    if private:   # 비공개 문서 이름 일부로 물어도 내용 대신 비공개 안내
        kind = "레시피라" if private["kind"] == "recipe" else "문서라"
        return {"answer": f"**{private['title']}**은(는) **비공개 {kind}** 내용을 안내할 수 없어요.\n"
                          "공개 여부를 바꾸거나 담당자에게 문의해 주세요.", "mode": "rule", "intent": "- (private document)", "role": role}
    return None


def _rule(msg, brand_id, role=T.DEFAULT_ROLE, intent=None):
    """intent를 주면(AI가 판단한 질문 유형) 유형 판단을 건너뛰고 그 유형으로 답한다."""
    if guarded := _guard(msg, role):
        return guarded
    n = T._norm(msg)
    vague = _vague_answer(msg, n, brand_id)
    if vague:
        return {"answer": vague, "mode": "rule", "intent": "- (vague)", "role": role}
    why = _shop_why(msg, n, brand_id, role)
    if why:
        return why | {"mode": "rule", "role": role}
    choice = _what_to_show(msg, n)
    if choice:
        return {"answer": choice, "mode": "rule", "intent": "- (what to show)"}
    for special in (_combined_answer, _document_list, _period_compare):
        out = special(msg, n, brand_id, role)
        if out:
            return out | {"mode": "rule", "role": role}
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


_QSC_YEAR = re.compile(r"올해|금년|올\s*한\s*해")


def _qsc_stat_answer(msg, region, brand_id):
    """QSC 평균·점검 횟수·점수 변화 질문에 답한다. 해당 질문이 아니면 None."""
    stat = N.qsc_stat(msg)
    if not stat:
        return None
    if _QSC_YEAR.search(msg):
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
            since = f" 리뷰 데이터는 {T.REVIEW_START}부터 있어요." if str(d1) < T.REVIEW_START else ""
            return {"answer": f"{prefix}{label}({st['period']})에{condition} 등록된 리뷰가 없어요.{since}\n\n" + _link("리뷰 화면 열기", st["screen_path"]), "mode": "rule"}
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
        if re.search(r"우리(?:매장|가게|지점)", n) and not shops:
            lines.insert(0, "로그인한 매장 정보가 아직 연결되지 않아 **전체 매장** 기준으로 보여드려요.")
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
        wants_text = re.search(r"원문|전문|내용까지|리뷰내용", n)
        if "category" not in filters and ((shops and len(shops) == 1 and st["total_reviews"] <= 5) or wants_text):
            # 매장 1곳 리뷰가 몇 건뿐이거나 원문을 달라고 하면 긍정·부정 모두 원문을 보여준다 (별점 낮은 순, 별점 없음은 뒤)
            rows = sorted(st["latest_rows"][:10], key=lambda r: (r["rating"] is None, r["rating"] or 0))
            lines.append(f"\n**리뷰 원문** ({'별점 낮은 순' if wants_text or len(rows) > 1 else '1건'})")
            lines += [f"- {r['date']} {r['shop']} · " + (f"★{r['rating']}" if r["rating"] is not None else "별점 없음")
                      + f" · {r['sentiment']} · \"{r['text']}\"" for r in rows]
        if "category" in filters:   # '배달 관련만', '청결 불만' → 해당 리뷰 원문도 보여준다
            lines.append(f"\n**{filters['category']} 관련 리뷰** (최근 순, 최대 5건)")
            lines += [f"- {r['date']} {r['shop']}" + (f" ★{r['rating']}" if r["rating"] is not None else "") + f" · \"{r['text']}\""
                      for r in st["latest_rows"][:5]]
        worst = ranking[0]
        if order_by != "best" and worst["top_issues"] and worst["avg_rating"] is not None and worst["avg_rating"] < 3.5:
            guide = REVIEW_GUIDE.get(worst["top_issues"][0])
            if guide:
                advice, manual = guide
                lines.append(f"\n**확인할 항목** · {worst['shop']}: {advice}")
                lines.append(_link(f"{manual} 보기", _manual_path(manual, brand_id)))
        if str(d1) < T.REVIEW_START:
            lines.append(f"\n리뷰 데이터는 {T.REVIEW_START}부터 있어서 그 이후 리뷰만 집계했어요.")
        lines.append(_link(f"{worst['shop']} 리뷰 보기", worst["path"]))
        lines.append(_link("지점별 리뷰현황 열기", st["screen_path"]))
        return {"answer": "\n".join(lines), "mode": "rule"}
    # 2) QSC 결과 (만들기·등록 같은 '하는 법' 질문은 화면 안내로)
    if intent == "qsc" and not any(w in n for w in T.CREATE_WORDS) and not is_where:
        resolved = _with_resolved_shop(msg, is_where, intent, brand_id, role, query_vector)
        if resolved:
            return resolved
        compare = [name for name in T.find_shops(msg) if name in T.SHOP_NAMES]
        if len(compare) > 1:   # '판교점이랑 수원역점 QSC 비교' → 매장별 최근 점검을 나란히
            lines = [f"**{' vs '.join(compare)} 최근 QSC 점검 비교**"]
            for name in compare:
                found = T.get_qsc_results(name, brand_id)["results_lowest_first"]
                if not found:
                    lines.append(f"- **{name}** 점검 기록 없음")
                    continue
                r = found[0]
                cats = " / ".join(f"{k} {v}" for k, v in r["by_category"].items())
                lines.append(f"- **{name}** 총점 **{r['total']}점** ({r['date']}) · {cats}"
                             + ("" if r["improvement_done"] else " · 개선조치 미완료"))
            lines.append(_link("QSC 대시보드 열기", T.path_for("qsc_dashboard", brand_id)))
            return {"answer": "\n".join(lines), "mode": "rule"}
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
            cat = N.qsc_category(msg) or next((code for code, pattern in N.QSC_CATEGORY_WORDS if re.search(pattern, msg)), None)
            wants_items = re.search(r"감점|항목|뭐였|뭐때문|왜", n)
            if cat:   # '위생 점수 낮은' → 그 영역 점수 낮은 순
                res = sorted(res, key=lambda r: (r["by_category"][T.CAT_NAME[cat]], r["total"]))
            shown = res if region else res[:3]
            order = (f"{T.CAT_NAME[cat]} 점수 낮은 순" if cat else "점수 낮은 순") + (", 감점 항목 포함" if wants_items else "")
            lines = [f"**{region} 매장 최근 QSC 점검 결과** {len(res)}곳이에요({order})." if region
                     else f"**최근 QSC 점검 결과 하위 3개 매장**이에요({order})."]
            for i, r in enumerate(shown, 1):
                weakest = T.CAT_NAME[cat] if cat else min(r["by_category"], key=r["by_category"].get)
                lines.append(f"{i}. **{r['shop']}** {r['total']}점 · {'' if cat else '가장 약한 영역 '}{weakest} {r['by_category'][weakest]}점"
                             + f" ({r['date']})" * bool(wants_items)
                             + ("" if r["improvement_done"] else " · 개선조치 미완료"))
                if wants_items:
                    items = [text for code, text in r["deductions"] if not cat or code == cat]
                    lines.append("   - 감점 항목: " + ("; ".join(items) if items else "없음"))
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
        group = "교육시스템(LMS)" if intent == "education" else None
        screens = T.find_screen(msg, brand_id, role=role, query_vector=query_vector, group=group)
    if isinstance(screens, dict) and screens.get("uncertain"):
        if query_vector is not None and intent == "screen":
            hits = T.search_docs(msg, "manual", brand_id, role=role, query_vector=query_vector)
            if hits and hits[0].get("body_evidence"):
                return _rule_answer(msg, n, False, "manual", brand_id, role, query_vector, document_hits=hits) | {
                    "intent": "manual (body evidence)"}
        return {"answer": "어떤 프랜솔 화면을 찾으시나요? 메뉴 이름이나 하려는 작업을 조금 더 구체적으로 알려 주세요.", "mode": "rule"}
    if screen_answer := _screen_answer(screens):
        return screen_answer

    if is_where:   # '그거 어디서 봐?'처럼 화면을 찾는데 무엇인지 모를 때
        return {"answer": "어떤 프랜솔 화면을 찾으시나요? 메뉴 이름이나 하려는 작업을 조금 더 구체적으로 알려 주세요.", "mode": "rule"}
    return {"answer": "질문을 이해하지 못했어요. 이렇게 물어보세요.\n- 아이스 아메리카노 레시피 알려줘\n- 어제 리뷰 안 좋았던 매장은?\n"
                      "- 부산서면점 QSC 결과 어때?\n- 교육 이수율 어디서 봐?", "mode": "rule"}


def _screen_answer(screens):
    if not screens or isinstance(screens, dict) and screens.get("uncertain"):
        return None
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
