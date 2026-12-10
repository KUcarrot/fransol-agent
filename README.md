# 프랜솔 AI 에이전트 프로토타입

프랜솔 PC웹 우측 하단, 채널톡 버튼 왼쪽에 나란히 들어갈 AI 도우미 프로토타입입니다. (본사 직원 PC웹 대상, 점주 앱은 범위 밖)
**실데이터를 쓰지 않습니다.** 매장·QSC·레시피는 생성기로 만든 더미 데이터이며, 챗봇과 웹 리뷰 화면은 `data/mock_reviews.json`을 사용합니다.

**본사직원 계정 기준**으로 동작합니다(2026-11-26, 본사직원0082 계정에서 확인).
- 메뉴: 본사직원에게 보이는 20개만 안내합니다. 노무·매장리스트·멤버·전자계약처럼 권한 밖 메뉴를 물으면 "본사직원 계정에서는 볼 수 없어요"라고 답합니다.
- 데이터 칸: 프랜솔 레시피·매뉴얼·지점별 리뷰현황 화면의 칸 이름과 같게 맞췄습니다(감정, AI 스코어, 리뷰 카테고리, 공개 여부 등).
- 비공개 레시피·매뉴얼은 내용을 안내하지 않습니다.
- 역할은 `role`(staff=본사직원, master=본부 마스터)로 바꿀 수 있습니다. 메뉴별 권한은 `data/menu_map.json`의 `roles` 칸.

## 할 수 있는 것

| 단계 | 예시 질문 | 결과 |
|---|---|---|
| Lv1 조회 | 아이스 아메리카노 레시피 알려줘 / 아아 어떻게 만들어? | 레시피 요약 + [레시피 화면에서 보기] |
| Lv1 조회 | 어제 리뷰가 안 좋았던 매장은? | 평점 낮은 매장 순위 + 대표 불만 + 지침 + 관련 매뉴얼 링크 |
| Lv1 조회 | 부산서면점 QSC 결과 어때? / QSC 점수 낮은 매장 | 총점·영역별 점수·감점 항목·지난 점검 대비 + 지침 |
| Lv2 안내 | 교육 이수율 어디서 봐? / 급여명세서 보내려면? | 메뉴 위치·기능 설명 + 해당 화면 이동 |
| Lv2 안내 | 점검표 새로 만들고 싶어 | **생성 창이 열린 상태**로 이동 |

## 실행

```bash
python3 -m venv .venv && .venv/bin/pip install fastapi uvicorn fastembed
.venv/bin/pip install anthropic           # (선택) LLM_PROVIDER=claude 쓸 때만
.venv/bin/pip install openpyxl            # (선택) 더미 데이터 엑셀 출력용
.venv/bin/python gen_data.py              # 더미 데이터 생성 → data/*.json + output/더미데이터.xlsx
.venv/bin/uvicorn server:app --port 8082  # http://localhost:8082
```

- **기본 모드**로 실행됩니다. 질문 유형 판단과 문서·화면 찾기를 **임베딩 검색**(서버 안에서만 동작)으로 합니다.
  - 기본 모델은 `jhgan/ko-sroberta-multitask`입니다. 처음 한 번 약 440MB의 ONNX 가중치를 내려받아 `data/.embed_cache/models`에 저장합니다.
  - 메뉴·문서 검색과 질문 의도 판별에 같은 모델을 사용합니다. 의도는 1위 유사도 0.62 이상이고 1·2위 차이가 0.16 이상일 때, 메뉴는 1위 유사도가 0.70 이상일 때 의미 검색 결과를 사용합니다. 기준에 미달하면 추가 정보를 요청합니다.
  - `SEARCH_MODE=keyword`로 키워드 모드를 선택할 수 있습니다. 모델 로딩에 실패해도 키워드 모드로 돌아갑니다. 다른 FastEmbed 모델을 비교하려면 `EMBED_MODEL`을 지정합니다.
- **AI(LLM)는 선택입니다.** `LLM_PROVIDER` 하나로 바꿉니다. 어떤 AI를 써도 **AI에는 질문 문장만** 가고, 답변은 서버가 데이터로 만듭니다.

  | `LLM_PROVIDER` | 쓰는 AI | 질문이 PC 밖으로 나가나 | 준비 |
  |---|---|---|---|
  | `none` (기본) | 없음 (규칙 + 임베딩) | 안 나감 | 없음 |
  | `ollama` | 내 PC의 무료 모델 (기본 `qwen2.5:7b`) | 안 나감 | [Ollama](https://ollama.com) 설치 후 `ollama pull qwen2.5:7b` |
  | `claude` | Claude API (기본 `claude-opus-5-5`) | 질문 문장만 나감 | `ANTHROPIC_API_KEY` |

  ```bash
  LLM_PROVIDER=ollama .venv/bin/uvicorn server:app --port 8082
  LLM_PROVIDER=ollama LLM_MODEL=exaone3.5:7.8b .venv/bin/uvicorn server:app --port 8082   # 다른 모델
  ```
  - `LLM_ROUTE=fallback`(기본): 규칙·임베딩이 이해하지 못한 질문만 AI에 묻습니다. `always`: 모든 질문을 AI가 먼저 이해합니다(정확도 비교용).
  - AI 연결이 안 되면(Ollama 꺼짐, 키 없음 등) 규칙 답변 그대로 나갑니다.
  - 그 밖의 설정: `LLM_MODEL`(모델 이름), `OLLAMA_URL`(기본 `http://localhost:11434`), `LLM_TIMEOUT`(초, Ollama 기본 30, Claude 기본 60).

### Jeff와 JEV 의도 분류

`POST /api/chat`에서 Jeff 또는 JEV는 `review`(매장리뷰 분석), `qsc`(매장점검), `manual`(매뉴얼), `recipe`(레시피), `education`(LMS), `NULL`(지원 범위 밖) 중 하나를 반환합니다. Agent LLM은 분류 결과를 참고해 카테고리와 동작을 반환합니다. 두 카테고리가 일치하면 서버가 원문으로 기존 메뉴·문서 검색 또는 조회 조건 추출을 실행하고 권한을 확인합니다. 다르면 사용자에게 되묻고, 둘 다 `NULL`이면 지원 범위를 안내합니다.

```bash
curl -s http://127.0.0.1:8082/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"message":"교육 이수율 화면 어디야?"}'
# 응답 예시의 일부: {"classification":{"provider":"jeff","category":"education"}}
```

`INTENT_PROVIDER=jeff`는 로컬 Jeff를, `INTENT_PROVIDER=jev`는 TypeSafe JEV API를 사용합니다. 두 모드 모두 동작 결정을 위해 `LLM_PROVIDER=ollama` 또는 `claude` 설정이 필요합니다. 각 모델에는 마스킹한 질문을 보내고, 권한 확인과 답변 형식은 서버에서 처리합니다. `INTENT_PROVIDER=none`(기본값)은 기존 키워드·임베딩 경로입니다.

명시적인 화면 요청은 합의한 업무 안에서 등록 메뉴를 확인해 안내합니다. 구분할 수 있는 복합 질문은 최대 세 요청으로 나눕니다. 분류기는 요청별로 호출하고 동작 계획은 한 번에 받습니다. 후속 위치 질문은 이전 답변의 링크 중 현재 브랜드와 권한에 맞는 등록 화면만 다시 안내합니다.

두 모델이 `NULL`에 동의한 질문도 프랜솔의 등록 메뉴 위치를 명시적으로 물으면 권한을 확인해 안내합니다. 매장 상태를 묻는 질문은 기존 리뷰·QSC 요약을 사용하며, 매장을 특정할 수 없을 때는 선택한 기준과 매장명을 답변에 표시합니다.

**로컬 Jeff PoC**

1. Python 3.12와 uv가 필요합니다. [Jeff v1.2](https://github.com/firelex/jeff/releases/tag/v1.2)를 준비하고, 실험에 사용한 체크포인트 `jeff-legacy/Jeff-Qwen3.5-0.8B`의 `d86f657f503245be5291e3c69e573bf48033aa50` 리비전을 로컬에 내려받습니다.
2. 이 저장소에서 `python -m evaluation.stage_jeff_adapter <로컬 LoRA 학습 결과 폴더>`로 6개 라벨용 어댑터를 `output/jeff-adapters/fransol-six`에 준비합니다. 체크포인트와 어댑터 가중치는 각 환경에 준비합니다.
3. Jeff 체크아웃에서 Jeff 서버를 실행합니다. 아래 경로에는 각 환경의 절대 경로를 넣습니다. GPU 환경에서는 `JEFF_DEVICE=cuda`를 사용할 수 있습니다.

   ```bash
   JEFF_CHECKPOINT=/path/to/jeff-checkpoint \
   JEFF_ADAPTERS=/path/to/fransol-agent/output/jeff-adapters \
   JEFF_DEVICE=cpu JEFF_LORA_PRECISION=float32 PORT=8765 \
     uv run --no-default-groups --extra lora jeff-serve
   ```

4. 프랜솔 서버 실행 시 `INTENT_PROVIDER=jeff`와 `LLM_PROVIDER=ollama`를 설정합니다. 기본 모델 이름은 `fransol-six`입니다. 다른 로컬 포트를 사용하면 프랜솔 서버의 `JEFF_PORT`도 함께 지정합니다.

**Windows PowerShell에서 채팅 비교**

저장소 루트에서 각 명령을 별도 터미널에서 실행합니다. 두 화면 모두 `/api/chat`을 사용합니다.

```powershell
# 기존 키워드·SRoBERTa 라우팅
$env:LLM_PROVIDER = 'none'
$env:INTENT_PROVIDER = 'none'
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 18770
```

```powershell
# Jeff LoRA 라우팅. JEFF_PORT는 위에서 실행한 Jeff 서버의 포트로 지정합니다.
$env:LLM_PROVIDER = 'ollama'
$env:LLM_MODEL = 'qwen2.5:7b'
$env:INTENT_PROVIDER = 'jeff'
$env:JEFF_MODEL = 'fransol-six'
$env:JEFF_PORT = '18765'
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 18769
```

**TypeSafe JEV 전환**

프랜솔 서버에 `INTENT_PROVIDER=jev`와 `TYPESAFE_API_KEY`를 설정합니다. 기본 모델은 `jev-latest`이고, `JEV_MODEL`로 버전을 지정할 수 있습니다. 호출 주소는 TypeSafe의 [System One API](https://docs.typesafe.ai/api/system-one)입니다.

### AI가 하는 일 (질문 이해만)

```
질문 ──▶ 규칙·임베딩 ──이해함──────────────────────────────▶ 서버가 데이터로 답변
              │
              └─이해 못 함─▶ AI: 질문 문장 → {유형, 매장, 지역, 기간, 긍정/부정, 검색어}
                                  │
                                  └▶ 서버가 표준 질문으로 바꿔("지난주 홍대입구점 불만 리뷰") 데이터로 답변
```

- AI에 보내지 않는 것: 대화 기록, 리뷰 본문·점수 같은 조회 결과, 매장 목록.
- **보내기 전에 가립니다 (`mask.py`)**: 매장명·사람 이름·전화·이메일·주소·7자리 이상 번호를 `[매장1]`, `[이름1]`, `[전화1]`, `[이메일1]`, `[주소1]`, `[번호1]`로 바꿔 보내고, AI 답 속 기호는 서버 안에서 되돌립니다. 기호와 원래 글자의 짝은 메모리에만 두고 저장하지 않습니다.
  ```
  "강남역점 김민수 점장 010-1234-5678 연락처"  →  AI에는 "[매장1] [이름1] 점장 [전화1] 연락처"
  ```
- **애매하면 보내지 않습니다**: 가린 뒤에도 7자리 이상 숫자(한글로 쓴 번호 포함)나 `@`가 남으면 AI에 보내지 않고 규칙 답변을 씁니다.
- **질문 기록은 가린 질문만** `output/question_log.jsonl`에 남깁니다 (원래 질문·기호 짝은 남기지 않음). `QUESTION_LOG=off`로 끌 수 있습니다.
- AI 답이 정해진 형식(`llm.py`의 `SCHEMA`)을 벗어나면 버리고 규칙 답변을 씁니다.
- 새 AI를 붙이려면 `llm.py`에 `complete_json()`을 가진 클래스 하나를 만들고 `PROVIDERS`에 등록합니다.

### AI 정확도 확인

```bash
LLM_PROVIDER=ollama .venv/bin/python -m evaluation.llm_eval     # 질문 30개 이해 정확도 → output/llm_eval_*.md
LLM_PROVIDER=ollama .venv/bin/python regression.py --llm        # AI를 켠 상태로 회귀 테스트
.venv/bin/python -m evaluation.mask_test                         # 마스킹: 개인정보 30문항 유출 0건, 일반 질문 그대로인지
```

| AI | 질문 이해 (30문항, 모든 칸 정답) | 질문 유형 | 응답 시간 | 회귀 테스트 |
|---|---|---|---|---|
| 없음 (규칙 + 임베딩) | - | - | 즉시 | 50/50 · 47/47 |
| Ollama `qwen2.5:7b` (Intel Mac, CPU), 가린 질문으로 | 28/30 (93%) | 29/30 (97%) | 평균 약 11초 | 50/50 · 47/47, 회귀 0 |

같은 30문항을 처음부터 끝까지 돌리면, 규칙만으로는 "조금 더 알려 주세요"로 되묻던 질문 6개를 AI를 켰을 때 모두 맞게 답합니다.
예) "지난주 홍대입구점 손님들 불평한 거" → 지난주 홍대입구점 부정 리뷰, "알바 교육 들었나 확인" → 교육 현황 화면, "청결 상태 나쁜 매장 알려줘" → QSC 하위 매장.

AI는 규칙이 이해 못 한 질문에만 쓰기 때문에(기본 `LLM_ROUTE=fallback`), 대부분의 질문은 지금처럼 바로 답합니다.

## 구조

```
data/menu_map.json   실제 프랜솔 메뉴 30개 화면의 위치·주소·설명·키워드
data/*.json          더미 데이터 (매장 14, 레시피 23, 매뉴얼 11, QSC 24)
data/mock_reviews.json  리뷰 분석용 가상 리뷰 205건
data/reviews.json    생성기가 출력하는 리뷰 732건 샘플
templates/           팀원용 가상 데이터 입력 양식(엑셀)
tools.py             에이전트 도구 4개: 문서 검색 / 리뷰 집계 / QSC 조회 / 화면 찾기 (키워드 + 임베딩 점수)
embed.py             임베딩 검색: 질문 유형 판단(예시 문장과 비교), 문서·메뉴 벡터 캐시(data/.embed_cache)
compare.py           같은 질문을 키워드 검색 vs 임베딩 검색으로 돌려 나란히 비교
regression.py        회귀 테스트: 질문별 정답 글자 확인 (임베딩·키워드 모드)
agent.py             답변 만들기 (규칙 + 임베딩). 이해 못 한 질문만 llm.py로 조건을 받아 다시 처리
llm.py               AI 연결부: none / ollama / claude 중 선택, 가린 질문 → 조건(JSON)만 받음
mask.py              AI에 보내기 전 매장명·이름·전화·이메일·주소·번호를 기호로 가리고 되돌림
server.py            FastAPI (/api/chat, /api/data)
web/                 프랜솔 모양 모의 화면 + 우측 하단 위젯(widget.js)
```

핵심 원칙: **AI는 질문 이해만 하고, 데이터는 보지 않습니다.**
숫자·메뉴 위치·지침은 항상 서버가 데이터에서 만듭니다.

지역 조회는 `data/shops.json`에 지정한 가상 지역과 리뷰의 매장 ID를 연결해 집계합니다. 홍대점(`ST101`)과 신촌점(`ST102`)에는 가상 리뷰가 각각 3건, 2건 있습니다. 평균 별점은 별점을 남긴 리뷰만 사용하며, AI 스코어는 5점 만점으로 표시합니다.

## 실제 프랜솔에 붙일 때

1. **데이터 연결**: 프랜솔에는 별도 API가 없으므로, 위솝 개발팀이 `tools.py`의 함수 내부만 내부 DB·서비스 조회로 교체합니다. 에이전트와 위젯은 그대로 씁니다.
   레시피·매뉴얼 본문은 이미 텍스트로 추출돼 있다고 가정했습니다(PoC는 더미 텍스트).
2. **권한**: 로그인한 사용자의 브랜드·담당 매장 데이터만 조회되도록 조회 함수에 사용자 정보를 넘겨야 합니다.
3. **위젯·채널톡 배치**: `widget.js`와 패널 HTML을 전 페이지에 삽입합니다. 채널톡 버튼은 지금 자리(오른쪽 아래 구석)에 그대로 두고, AI 버튼은 그 **왼쪽에 나란히** 둡니다.
   두 창은 같은 자리에 열리므로 한 번에 하나만 열리게 채널톡 SDK의 `ChannelIO('showMessenger')`·`ChannelIO('hideMessenger')`와 연결합니다(`widget.js`의 `showAI`·`showHuman`).
   도우미 창의 "상담원 연결"과, 두 번 연속 이해하지 못했을 때 나오는 상담원 연결 버튼이 채널톡을 엽니다. 모의 화면의 채널톡 버튼은 자리만 보여주는 모형입니다.
4. **딥링크 개선 요청(개발팀, 이번 기간 미반영)**: 현재 프랜솔은 레시피·매뉴얼·리뷰 화면에 주소로 검색어를 넘길 수 없어, PoC 이동 버튼은 목록 화면 바로가기까지입니다.
   `?keyword=`, `?id=`, `?shop=`, `?start=&end=` 파라미터를 받도록 하면 "검색된 상태로 열기"가 됩니다.
   (QSC 점검표·모듈·운영계획은 `?openCreate...=true`로 생성 창 열기가 이미 지원됩니다.)
5. **검색**: 키워드 + 임베딩을 섞어 씁니다. 임베딩 모델은 서버 안에서 돌아가 **데이터가 외부로 나가지 않습니다.**
   문서가 수천 건 이상이 되면 벡터 DB(예: Elasticsearch·OpenSearch의 벡터 검색, pgvector)로 옮깁니다.
   실제 매뉴얼 본문이 들어오면 문단 단위로 잘라 임베딩해야 정확도가 올라갑니다.
6. **LLM**: 사내 승인 모델로 바꿀 수 있도록 AI 호출은 `llm.py` 한 곳에 모여 있고, `LLM_PROVIDER`로 고릅니다.
   PoC는 로컬 Ollama(`qwen2.5:7b`)로 검증했고, Claude는 연결만 해 두었습니다(실제 키로는 미검증). 위솝 키로 `LLM_PROVIDER=claude python -m evaluation.llm_eval`을 한 번 돌려 정확도를 확인하세요.

## 검색 방식 비교와 임계값 실험

- `python regression.py`는 질문 50개를 임베딩·키워드 모드로 돌려 정답 글자가 있는지 확인합니다. 전에 되던 답이 깨지면(회귀) 종료 코드 1. PR 전에 꼭 돌립니다.
- `python compare.py`는 같은 질문을 키워드 모드와 기본 임베딩 모드에서 실행합니다.
- `python -m evaluation.calibrate_thresholds`는 `data/team/`의 의도 250문항, 메뉴 50문항, 예외 56문항으로 SRoBERTa 기준을 보정하고 결과를 `output/embedding-thresholds/`에 저장합니다.
- `python -m evaluation.compare_embeddings`는 추가로 `torch`와 `transformers`를 설치한 평가 환경에서 E5-large, KoE5, SRoBERTa를 비교합니다.

### 초기 E5 비교 결과

| 질문 | 키워드 | 임베딩 |
|---|---|---|
| 손님들이 요즘 뭐 때문에 화났어? | ❌ 이해 못 함 | ✅ 리뷰 분석 |
| 부산 매장 평판 어때? | ❌ 매장리스트 화면 | ✅ 리뷰 분석 |
| 직원 월급 어디서 줘? | ❌ 멤버리스트 | ✅ 노무(급여) |
| 우유 들어간 음료 뭐 있어? | ❌ 레시피 화면만 안내 | ✅ 카페라떼 |
| 따뜻한 거 말고 차가운 커피 만드는 법 | ❌ 못 찾음 | ✅ 콜드브루 |
| 가게 문 닫을 때 뭐 해야 돼? | ❌ 이해 못 함 | ⚠️ 오픈 체크리스트 (정답: 마감) |
| 알바생 교육 다 들었는지 확인하고 싶어 | ⚠️ 교육 관리 | ✅ 교육 현황 |
| 홍대점 장사 잘 돼? | ❌ 이해 못 함 | ⚠️ 리뷰 분석은 하지만 홍대점만 골라내지 못함 |

임베딩이 못 하는 것: 날짜 계산('지난달' → 10월은 규칙으로 처리), 부정 표현, 여러 데이터를 엮은 종합 판단.
이 부분은 `LLM_PROVIDER`로 AI를 켜면 질문 이해를 AI가 보완합니다(답변은 여전히 서버가 만듦).

## 작업 규칙

커밋 메시지, 브랜치, PR 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md)를 따릅니다.
