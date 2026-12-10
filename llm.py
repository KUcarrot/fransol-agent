"""AI(LLM) 연결부. 어떤 AI를 쓸지는 환경변수 LLM_PROVIDER 하나로 바꾼다.

  LLM_PROVIDER=none     AI를 쓰지 않음 (기본값. 규칙 + 임베딩만으로 답변)
  LLM_PROVIDER=ollama   내 PC에서 도는 무료 AI (Ollama). 질문이 PC 밖으로 나가지 않음
  LLM_PROVIDER=claude   Claude API (ANTHROPIC_API_KEY 필요)

AI가 하는 일은 '질문 이해' 하나뿐이다. 가린 질문 문장만 받아 아래 형식의 JSON을 돌려준다.
    "어제 [매장1] 불만 리뷰" → {"intent": "review", "shops": ["[매장1]"], "region": "", "period": "어제", "sentiment": "부정", "query": ""}
보내기 전에 mask.py가 매장명·이름·전화·이메일·주소·긴 번호를 기호로 가리고, 받은 뒤 서버 안에서 되돌린다.
가린 뒤에도 번호·'@'가 남으면 AI에 보내지 않는다 (애매하면 보내지 않음).
답변 문장·숫자·링크는 서버(agent.py + tools.py)가 데이터에서 직접 만든다.
그래서 AI에는 리뷰 본문·점수 같은 조회 결과가 절대 가지 않는다.

새 AI를 붙이려면 Provider 클래스 하나(complete_json)를 만들고 PROVIDERS에 등록하면 된다.
"""
import json
import os
import urllib.request
import urllib.error

import mask as M

INTENTS = ["review", "qsc", "recipe", "manual", "screen", "unknown"]
PERIODS = ["", "오늘", "어제", "그제", "이번 주", "지난주", "이번 달", "지난달", "최근 7일", "최근 30일"]
SENTIMENTS = ["", "부정", "긍정"]

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": INTENTS},
        "shops": {"type": "array", "items": {"type": "string"}},
        "region": {"type": "string"},
        "period": {"type": "string", "enum": PERIODS},
        "sentiment": {"type": "string", "enum": SENTIMENTS},
        "query": {"type": "string"},
    },
    "required": ["intent", "shops", "region", "period", "sentiment", "query"],
    "additionalProperties": False,
}

SYSTEM = """너는 프랜차이즈 본사용 SaaS '프랜솔'의 질문 분류기다. 사용자 질문 한 문장을 읽고 JSON 하나만 출력한다.

intent (하나만)
- review: 매장 리뷰·후기·별점·평판·손님 반응 조회
- qsc: 매장 점검(QSC) 점수·결과·위생/청결 점수 조회
- recipe: 메뉴 레시피·만드는 법
- manual: 매뉴얼·가이드·업무 절차(오픈/마감, 청소, 응대 등)
- screen: 프랜솔에서 어떤 기능·화면을 어디서 쓰는지, 무엇을 만들거나 등록하는 방법
- unknown: 위에 해당하지 않음

나머지 칸 (해당 없으면 빈 값)
- shops: 질문에 나온 매장. 매장 기호([매장1])나 적힌 매장 이름을 그대로
- region: 매장 이름 없이 지역으로 묶어 물을 때만 지역명. 예: "서울 매장" → "서울". 매장 이름 속 지역명은 넣지 않는다
- period: 질문에 기간 표현이 있을 때만, 정해진 값 중 하나. '지난주'는 "지난주", '최근 일주일'은 "최근 7일", '한 달'은 "최근 30일". 기간 표현이 없으면 ""
- sentiment: 부정 리뷰만(불만·안 좋은)이면 "부정", 긍정 리뷰만(칭찬·좋은)이면 "긍정"
- query: recipe·manual이면 메뉴·문서 이름, screen이면 하려는 일을 짧게. 예: "아이스 아메리카노", "교육 이수율 확인", "점검표 만들기"

질문 속 [매장1], [이름1], [전화1], [주소1], [번호1] 같은 기호는 가려 둔 정보다.
- 매장 기호는 shops에 기호 그대로 넣는다. 예: ["[매장1]"]
- 기호를 풀거나 새로 지어내지 않는다.

질문에 없는 내용을 지어내지 않는다."""

EXAMPLES = [
    ("어제 [매장1] 불만 리뷰 있었어?",
     {"intent": "review", "shops": ["[매장1]"], "region": "", "period": "어제", "sentiment": "부정", "query": ""}),
    ("지난주 [매장1] 칭찬 후기",
     {"intent": "review", "shops": ["[매장1]"], "region": "", "period": "지난주", "sentiment": "긍정", "query": ""}),
    ("부산 쪽 매장 손님 반응 어때",
     {"intent": "review", "shops": [], "region": "부산", "period": "", "sentiment": "", "query": ""}),
    ("위생 점수 제일 낮은 데가 어디야",
     {"intent": "qsc", "shops": [], "region": "", "period": "", "sentiment": "", "query": ""}),
    ("차가운 아메리카노 어떻게 만들어",
     {"intent": "recipe", "shops": [], "region": "", "period": "", "sentiment": "", "query": "아이스 아메리카노"}),
    ("알바생 교육 다 들었는지 보고 싶어",
     {"intent": "screen", "shops": [], "region": "", "period": "", "sentiment": "", "query": "교육 이수율 확인"}),
]


class Provider:
    name = "none"
    model = None

    def complete_json(self, system, examples, question, *, schema=SCHEMA):
        raise NotImplementedError


class OllamaProvider(Provider):
    """내 PC의 Ollama (https://ollama.com). 설치 후: ollama pull qwen2.5:7b"""
    name = "ollama"

    def __init__(self):
        self.model = os.environ.get("LLM_MODEL", "qwen2.5:7b")
        self.url = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/") + "/api/chat"
        self.timeout = float(os.environ.get("LLM_TIMEOUT", "30"))

    def complete_json(self, system, examples, question, *, schema=SCHEMA):
        messages = [{"role": "system", "content": system}]
        for q, a in examples:
            messages += [{"role": "user", "content": q}, {"role": "assistant", "content": json.dumps(a, ensure_ascii=False)}]
        messages.append({"role": "user", "content": question})
        body = json.dumps({"model": self.model, "messages": messages, "format": schema, "stream": False,
                           "options": {"temperature": 0}}).encode()
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        for attempt in range(2):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(json.loads(r.read())["message"]["content"])
            except urllib.error.HTTPError as error:
                if attempt or error.code not in {500, 502, 503, 504}:
                    raise
            except urllib.error.URLError as error:
                if isinstance(error.reason, TimeoutError):
                    raise error.reason from error
                if attempt:
                    raise
            except ConnectionError:
                if attempt:
                    raise


class ClaudeProvider(Provider):
    """Claude API. 키: ANTHROPIC_API_KEY (또는 ant auth login)."""
    name = "claude"

    def __init__(self):
        import anthropic
        self.model = os.environ.get("LLM_MODEL") or os.environ.get("AGENT_MODEL") or "claude-opus-5-5"
        self.client = anthropic.Anthropic(timeout=float(os.environ.get("LLM_TIMEOUT", "60")))

    def complete_json(self, system, examples, question, *, schema=SCHEMA):
        shots = "\n".join(f"질문: {q}\nJSON: {json.dumps(a, ensure_ascii=False)}" for q, a in examples)
        resp = self.client.beta.messages.create(
            model=self.model, max_tokens=1024,
            system=f"{system}\n\n예시\n{shots}" if examples else system,
            messages=[{"role": "user", "content": question}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            return None
        return json.loads(next(b.text for b in resp.content if b.type == "text"))


PROVIDERS = {"ollama": OllamaProvider, "claude": ClaudeProvider}


def _provider_name():
    name = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if not name and os.environ.get("AGENT_MODE") == "claude":   # 예전 설정 호환
        name = "claude"
    return name if name in PROVIDERS else "none"


PROVIDER_NAME = _provider_name()
_provider = None


def provider():
    """설정된 AI 연결 객체 (없으면 None). 처음 쓸 때 한 번만 만든다."""
    global _provider
    if PROVIDER_NAME == "none":
        return None
    if _provider is None:
        _provider = PROVIDERS[PROVIDER_NAME]()
    return _provider


def model_name():
    p = provider()
    return p.model if p else None


def _clean(raw):
    """AI 출력이 정해진 형식·값을 벗어나면 고치거나 버린다. 형식이 틀리면 None."""
    if not isinstance(raw, dict) or raw.get("intent") not in INTENTS:
        return None
    text = lambda v, n: (v.strip()[:n] if isinstance(v, str) else "")
    shops = [text(s, 20) for s in raw.get("shops") or [] if text(s, 20)][:5]
    return {
        "intent": raw["intent"],
        "shops": shops,
        "region": text(raw.get("region"), 10),
        "period": raw.get("period") if raw.get("period") in PERIODS else "",
        "sentiment": raw.get("sentiment") if raw.get("sentiment") in SENTIMENTS else "",
        "query": text(raw.get("query"), 40),
    }


def understand(question):
    """질문 → (조건, 보낸 정보).
    조건: {intent, shops, region, period, sentiment, query} (가렸던 글자는 되돌린 상태). AI가 없거나 보내지 않았으면 None.
    보낸 정보: {"masked": AI에 보낸 가린 질문, "sent": 보냈는지} — 로그·화면에는 이것만 쓴다.
    AI에는 가린 질문 문장만 보낸다 (대화 기록·조회 결과·기호 짝은 보내지 않음)."""
    p = provider()
    if p is None:
        return None, None
    masked, mapping = M.mask(question)
    if not M.is_safe(masked):
        return None, {"masked": masked, "sent": False, "reason": "가린 뒤에도 번호·이메일이 남아 AI에 보내지 않음"}
    parsed = _clean(p.complete_json(SYSTEM, EXAMPLES, masked))
    return (_clean(M.unmask(parsed, mapping)) if parsed else None), {"masked": masked, "sent": True}
