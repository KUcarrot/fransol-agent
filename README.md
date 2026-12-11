# FranSOL AI Agent

프랜솔 본사 직원이 PC 웹의 채팅 위젯에서 레시피와 매뉴얼을 찾고, 매장 리뷰와 QSC 점검 결과를 조회하고, 업무 화면으로 이동하는 프로토타입이다. 채팅 버튼은 우측 하단에서 채널톡 버튼 왼쪽에 배치한다. 데모는 저장소에 포함된 가상 매장, 리뷰, QSC, 레시피, 매뉴얼 데이터를 사용한다.

주 실행 구성은 **Jeff + LLM**이다. Jeff가 질문의 업무를 분류하면 LLM이 분류 결과와 질문을 보고 동작을 정한다. FastAPI 서버가 권한을 확인하고, 필요한 데이터와 메뉴를 조회해 답변을 만든다. 로컬에서는 Jeff와 Ollama의 `qwen2.5:7b`를 사용한다. 위솝 환경에서는 의도 분류기를 TypeSafe JEV API로, 동작 판단 모델을 Claude API로 각각 전환할 수 있다. 키워드·임베딩 경로는 모델 장애 시 대체 경로이자 비교 실행용이다.

- [Quick Start](#quick-start)
- [실행 예시](#실행-예시)
- [Configuration](#configuration)
- [Architecture](#architecture)
- [API](#api)
- [WESOP Integration](#wesop-integration)
- [Jeff LoRA](#jeff-lora)

## Quick Start

Windows PowerShell에서 실행한다. 아래 명령은 FranSOL 서버용 터미널, Jeff 서버용 터미널, 확인용 터미널을 따로 사용한다. FranSOL과 Jeff v1.2는 Windows에서 Python 3.12.16과 uv로 실행한다. Jeff는 별도 체크아웃과 가상환경을 사용한다. [Jeff v1.2 릴리스](https://github.com/firelex/jeff/releases/tag/v1.2)

### 1. FranSOL 환경 준비

이 저장소의 루트에서 가상환경을 만들고 서버와 기본 검색에 필요한 패키지를 설치한다. 루트에 포함된 가상 데이터를 그대로 사용하면 된다. `gen_data.py`는 샘플을 다시 생성할 때 사용하며 일부 `data/*.json` 파일을 덮어쓴다.

```powershell
uv venv --python 3.12.16 --seed .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Ollama 모델 준비

Ollama for Windows를 설치한 뒤 모델을 내려받는다. 기본 API 주소는 `http://localhost:11434`다. [Ollama Windows 설치 안내](https://docs.ollama.com/windows)

```powershell
ollama pull qwen2.5:7b
(Invoke-RestMethod 'http://localhost:11434/api/tags').models | Select-Object -ExpandProperty name
```

### 3. Jeff 체크포인트와 FranSOL LoRA 준비

Jeff v1.2 체크아웃과 기본 체크포인트를 준비한다. FranSOL 루트에서 [공개 LoRA](https://huggingface.co/KUcarrot/fransol-six-lora)를 내려받는다.

```powershell
.\.venv\Scripts\hf.exe download KUcarrot/fransol-six-lora --revision dcae77ac5ffb1a0741ddc671d756e9dd27ad2e4e --local-dir .\output\downloads\fransol-six
New-Item -ItemType Directory -Force -Path .\output\jeff-adapters\fransol-six | Out-Null
@('adapter_config.json', 'adapter_model.safetensors', 'decision_config.json', 'readout.safetensors') |
    ForEach-Object {
        Copy-Item -LiteralPath (Join-Path '.\output\downloads\fransol-six' $_) -Destination '.\output\jeff-adapters\fransol-six'
    }
```

Jeff가 읽는 폴더에는 어댑터 파일 네 개만 복사한다. Hugging Face 다운로드 캐시는 다운로드 폴더에 둔다.

새로 학습한 LoRA는 [어댑터 준비 스크립트](evaluation/stage_jeff_adapter.py)로 준비할 수 있다.

별도 PowerShell에서 **Jeff 체크아웃 루트**로 이동한다. 기본 체크포인트가 없다면 PoC에 사용한 리비전을 내려받는다. 체크포인트를 이미 준비했다면 실행 시 해당 경로를 지정한다.

```powershell
uv sync --locked --no-default-groups --extra lora --python 3.12.16
uv run --no-default-groups hf download jeff-legacy/Jeff-Qwen3.5-0.8B `
    --revision d86f657f503245be5291e3c69e573bf48033aa50 `
    --local-dir .\checkpoints\fransol-base
```

`JEFF_ADAPTERS`를 FranSOL 어댑터 상위 폴더의 절대 경로로 바꾼다. 그 아래의 `fransol-six` 폴더명이 FranSOL의 `JEFF_MODEL`과 일치해야 한다.

```powershell
$env:JEFF_CHECKPOINT = (Resolve-Path '.\checkpoints\fransol-base').Path
$env:JEFF_ADAPTERS = 'C:\path\to\fransol-agent\output\jeff-adapters'
$env:JEFF_HOST = '127.0.0.1'
$env:JEFF_DEVICE = 'cpu'
$env:JEFF_LORA_PRECISION = 'float32'
$env:PORT = '8765'
uv run --no-default-groups --extra lora jeff-serve
```

확인용 터미널에서 Jeff의 준비 상태와 어댑터 이름을 확인한다. FranSOL의 Jeff 클라이언트는 `127.0.0.1`로 접속하며 `JEFF_PORT`로 포트를 선택한다. [Jeff v1.2 서버](https://github.com/firelex/jeff/blob/v1.2/src/jeff/server.py)

```powershell
$jeff = Invoke-RestMethod 'http://127.0.0.1:8765/health'
$jeff.status
$jeff.adapters.'fransol-six'
```

### 4. FranSOL 서버 실행

FranSOL 루트에서 다음 값을 설정하고 서버를 시작한다. 위의 Jeff 서버에서 `PORT`를 변경했다면 아래 `JEFF_PORT`에 같은 값을 넣는다.

```powershell
$env:INTENT_PROVIDER = 'jeff'
$env:JEFF_MODEL = 'fransol-six'
$env:JEFF_PORT = '8765'
$env:LLM_PROVIDER = 'ollama'
$env:LLM_MODEL = 'qwen2.5:7b'
$env:SEARCH_MODE = 'embedding'
$env:QUESTION_LOG = 'off'
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8082
```

브라우저에서 [FranSOL 데모](http://127.0.0.1:8082/)를 열고 우측 하단 채팅에서 `교육 이수율 화면 어디야?`를 입력한다. 화면은 마지막 응답에 사용된 경로를 표시한다. `/api/info`는 설정된 경로를 보여주므로, 모델 호출까지 확인하려면 아래 `/api/chat` 예제에서 `routing`과 `llm`을 함께 확인한다. 임베딩이 처음 필요해질 때 기본 모델의 ONNX 가중치 약 440 MB를 내려받을 수 있다.

## 실행 예시

| 질문 | 확인할 응답 |
| --- | --- |
| 교육 이수율 화면 어디야? | LMS의 교육 현황 안내와 이동 버튼 |
| 아이스 아메리카노 레시피 알려줘 | 등록된 레시피의 제조 정보와 레시피 링크 |
| 에스프레소 머신 청소 어떻게 해? | 관련 매뉴얼과 청소 절차 |
| 어제 리뷰가 안 좋았던 매장은? | 가상 리뷰의 기간별 집계와 대표 불만 |
| 부산서면점 QSC 결과 어때? | 매장의 점검 결과와 주요 감점 항목 |
| QSC 점검표 새로 만들고 싶어 | 매장점검표 관리 화면의 생성 창으로 이동하는 링크 |
| 급여명세서 보내려면? | 데모의 본사 직원 역할에 해당 메뉴 권한이 없다는 안내 |

데모에서 `어제`나 `지난주`는 가상 데이터 기준일인 `2026-11-26`을 기준으로 계산한다. 등록 메뉴 위치와 조회 결과는 가상 데이터와 권한 설정에 따라 달라진다. [날짜와 데이터 로딩](tools.py)

확인용 PowerShell에서 같은 질문을 API로 보낼 수 있다. 요청 본문은 UTF-8로 인코딩한다.

```powershell
$baseUrl = 'http://127.0.0.1:8082'
Invoke-RestMethod "$baseUrl/api/info" |
    Select-Object intent_provider, llm, model, llm_route, search

$body = @{ message = '교육 이수율 화면 어디야?' } | ConvertTo-Json
$reply = Invoke-RestMethod -Method Post -Uri "$baseUrl/api/chat" `
    -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
$reply | ConvertTo-Json -Depth 6
```

Jeff + Ollama로 정상 처리된 교육 화면 요청에서는 `routing=jeff`, `classification.category=education`, `llm.provider=ollama`와 `answer`의 화면 링크를 확인한다. `routing=legacy`에 `fallback_reason`이 있으면 해당 요청이 보조 경로에서 처리된 것이다. 앞 답변의 화면을 다시 가리키는 요청이나 서버가 먼저 처리하는 범위·권한 안내에는 모델 분류 필드가 생략될 수 있다.

## Configuration

### Provider Selection

FranSOL 서버의 의도 분류기와 동작 판단 모델은 각각 환경 변수로 선택한다. 환경 변수를 설정한 PowerShell에서 서버를 다시 시작한다. `INTENT_PROVIDER`와 `LLM_PROVIDER`의 기본값은 각각 `jeff`와 `ollama`다.

| 실행 구성 | `INTENT_PROVIDER` | `LLM_PROVIDER` |
| --- | --- | --- |
| 로컬 주 실행 | `jeff` | `ollama` |
| 분류기만 API로 전환 | `jev` | `ollama` |
| 동작 판단 모델만 API로 전환 | `jeff` | `claude` |
| 두 모델을 API로 전환 | `jev` | `claude` |
| 보조 경로 단독 실행 | `none` | `none` |

#### Jeff → TypeSafe JEV API

FranSOL 서버를 실행하는 환경에 `TYPESAFE_API_KEY`를 넣고 `INTENT_PROVIDER=jev`를 설정한다. `JEV_MODEL`의 기본값은 `jev-latest`다. 코드에서 TypeSafe의 `https://api.typesafe.ai/v1/systemone`으로 마스킹한 질문과 분류 기준을 보낸다. 로컬 Jeff LoRA와 TypeSafe JEV는 같은 업무 라벨을 요청하며, 전환 시 분류 결과나 되묻기 빈도는 대표 질문으로 다시 확인한다. [TypeSafe System One](https://docs.typesafe.ai/api/system-one)

```powershell
$env:INTENT_PROVIDER = 'jev'
```

확인할 필드는 `/api/info`의 `intent_provider=jev`와 `/api/chat`의 `routing=jev`, `classification.provider=jev`다. 현재 Jeff 경로에는 특정 경계 사례에서 두 라벨로 다시 분류하는 로직이 있다. **JEV 전환 시 이 재분류는 적용되지 않는다.** [분류 클라이언트](intent_classifier.py) · [재분류 조건](agent.py)

#### Ollama → Claude API

설치한 의존성에 Anthropic SDK가 포함되어 있다. 서버를 실행하는 환경에 `ANTHROPIC_API_KEY`를 넣는다. `LLM_PROVIDER=claude`로 바꾸고, `LLM_MODEL`에 위솝에서 사용할 Claude 모델 ID를 지정한다. 로컬 실행과 같은 터미널을 쓰면 이전에 설정한 `qwen2.5:7b` 값을 Claude 모델 ID로 덮어쓴다. 아래 값은 현재 코드의 Claude 기본 모델이다. [Claude Python SDK](https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/python)

```powershell
$env:LLM_PROVIDER = 'claude'
$env:LLM_MODEL = 'claude-sonnet-5-5'
```

확인할 필드는 `/api/info`의 `llm=claude`와 `/api/chat`의 `llm.provider=claude`다. Claude에는 호환 스키마를 보내고, 복합 질문의 계획 개수와 입력 건수 일치는 서버에서 검증한다. 기존 PoC에서 확인한 로컬 LLM은 Ollama의 `qwen2.5:7b`다. Claude 실제 키를 사용한 호출은 검증 전이며, JEV + Claude 조합도 운영에 연결하기 전에 승인된 키와 모델로 검증해야 한다. [LLM 연결 구현](llm.py) · [동작 계획 스키마](chat_planner.py)

### Environment Variables

| 변수 | 현재 기본값 | 사용 위치와 의미 |
| --- | --- | --- |
| `INTENT_PROVIDER` | `jeff` | `jeff` 또는 `jev`면 두 모델을 쓰는 채팅 경로, `none`이면 보조 경로 |
| `JEFF_MODEL` | `fransol-six` | 로컬 Jeff에 요청하는 어댑터 이름 |
| `JEFF_PORT` | `8765` | 로컬 Jeff 접속 포트. 접속 호스트는 `127.0.0.1`이며 호출 타임아웃은 10초 |
| `JEV_MODEL` | `jev-latest` | TypeSafe API 모델 ID. 호출 타임아웃은 10초 |
| `TYPESAFE_API_KEY` | 미설정 | JEV 호출용 Bearer 키 |
| `LLM_PROVIDER` | `ollama` | `ollama`, `claude` 또는 `none` |
| `LLM_MODEL` | Ollama `qwen2.5:7b`, Claude `claude-sonnet-5-5` | 선택한 LLM에 보낼 모델 ID |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama 기본 주소. 클라이언트가 뒤에 `/api/chat`을 붙인다. |
| `LLM_TIMEOUT` | Ollama `30`, Claude `30` | 모델 요청 타임아웃. 단위는 초다. |
| `ANTHROPIC_API_KEY` | 미설정 | Anthropic SDK가 읽는 Claude API 키 |
| `LLM_ROUTE` | `fallback` | `INTENT_PROVIDER=none`에서 LLM을 추가로 쓸 때 적용한다. `fallback`은 규칙 답변이 되묻기로 끝날 때, `always`는 모델 호출이 가능한 질문마다 조건 추출을 시도한다. |
| `SEARCH_MODE` | `embedding` | 서버 측 의미 검색을 켠다. `keyword`로 설정하면 임베딩을 끈다. |
| `EMBED_MODEL` | `jhgan/ko-sroberta-multitask` | 서버 내 검색에 쓰는 임베딩 모델. 다른 FastEmbed 모델을 선택할 경우 `fastembed`를 설치한다. |
| `EMBED_MODEL_DIR` | `data/.embed_cache/models` | 모델 가중치와 토크나이저를 준비하는 경로 |
| `QUESTION_LOG` | `output/question_log.jsonl` | 질문을 마스킹한 뒤 기록하는 파일 경로. `off`면 저장을 끈다. |

`AGENT_MODE=claude`는 `LLM_PROVIDER`가 비어 있을 때 이전 설정과의 호환을 위해 읽는다. Claude는 `LLM_MODEL`이 없을 때 `CLAUDE_MODEL`, `AGENT_MODEL`, 기본 모델 순으로 확인한다. Jeff 서버에 주는 `JEFF_CHECKPOINT`, `JEFF_ADAPTERS`, `PORT` 등은 위 [Quick Start](#3-jeff-체크포인트와-fransol-lora-준비)의 별도 터미널에서 설정한다.

현재 앱은 프로세스 환경 변수를 읽는다. 로컬 PowerShell에서는 `$env:변수명`으로 설정하고, 위솝 배포 환경에서는 실행 프로세스에 값을 주입한다. `.env.example`을 `.env`로 복사하면 앱이 자동으로 읽는다. 프로세스 환경 변수가 우선한다. 키는 README, 명령 예제, 로그에 실제 값을 적지 않는다.

### Fallback and Comparison

아래 명령은 별도 FranSOL 서버를 `8083` 포트에서 띄워 보조 경로를 비교한다. `SEARCH_MODE=keyword`로 바꾸면 키워드만 사용하는 버전으로 실행할 수 있다. 동일한 검색 도구는 Jeff + LLM 경로에서도 메뉴와 문서를 찾을 때 사용한다.

```powershell
$env:INTENT_PROVIDER = 'none'
$env:LLM_PROVIDER = 'none'
$env:SEARCH_MODE = 'embedding'
$env:QUESTION_LOG = 'off'
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8083
```

주 경로에서 분류기를 사용할 수 없거나 LLM이 타임아웃·오류를 반환하면 서버가 해당 요청을 보조 경로로 처리한다. 대표적인 `fallback_reason`은 `classifier_unavailable`, `planner_timeout`, `planner_unavailable`, `planner_invalid_json`, `unsafe_after_masking`이다. 두 모델의 업무 판단이 다를 때는 어느 업무를 찾는지 묻는다. 임베딩 모델 로드에 실패한 경우 검색은 키워드 방식으로 이어진다.

## Architecture

### Repository Tree

```text
fransol-agent/
├── .python-version                       Python 실행 버전
├── .env.example                          환경 변수 예시
├── requirements.txt                      실행 의존성
├── config.py                             환경 변수와 기본값
├── demo_data.py                          가상 데이터 로딩
├── date_ranges.py                        질문의 조회 기간 해석
├── server.py                             FastAPI 진입점, 요청 모델, API, 정적 파일, 질문 로그
├── agent.py                              reply()에서 주 경로와 보조 경로 선택, 권한과 답변 조립
├── intent_classifier.py                  Jeff/JEV 클라이언트, 분류 기준과 라벨 검증
├── chat_planner.py                       ActionPlan/CompoundPlan 스키마, LLM 동작 판단 결과 검증
├── llm.py                                Ollama/Claude 호출, 보조 경로의 조건 추출
├── mask.py                               질문의 개인정보 마스킹과 전송 전 확인
├── normalize.py                          오타, 기간, 매장·리뷰·문서 표현 정규화
├── tools.py                              데이터 로딩, 메뉴·문서 검색, 리뷰·QSC 집계, 링크 생성
├── embed.py                              SRoBERTa 로딩, 벡터 캐시, 검색 단계별 유사도 기준
├── web/
│   ├── index.html                        프랜솔 모의 화면과 채팅·채널톡 패널
│   ├── widget.js                         입력과 대화 기록, /api/chat 호출, 경로 표시, 이동 버튼
│   ├── app.js                            /api/data에서 샘플을 읽어 모의 화면 구성
│   └── style.css                         모의 화면과 위젯 스타일
├── data/
│   ├── menu_map.json                     메뉴 ID, 주소, 표시 이름, 역할, 키워드
│   ├── shops.json                        가상 매장과 지역
│   ├── mock_reviews.json                 챗봇과 리뷰 화면에서 사용하는 가상 리뷰
│   ├── reviews.json                      생성기가 출력하는 리뷰 샘플
│   ├── qsc.json                          가상 매장 점검 결과
│   ├── recipes.json                      가상 레시피 본문과 공개 설정
│   ├── manuals.json                      가상 매뉴얼 본문과 공개 설정
│   ├── team/                             의도·메뉴·문서·리뷰 범위 평가 문항과 데이터
│   └── .embed_cache/                     로컬 임베딩 모델·벡터 캐시, 실행 시 생성
├── evaluation/
│   ├── stage_jeff_adapter.py             FranSOL LoRA를 Jeff v1.2 어댑터 경로에 준비
│   ├── test_intent_classifier.py          모의 모델 호출로 분류·동작·되묻기·장애 전환 검사
│   ├── mask_test.py                      개인정보 예제와 정상 질문의 마스킹 검사
│   ├── check_document_search.py          검색된 문서 ID, 근거 문구, 비공개 문서 처리 확인
│   ├── llm_eval.py                        보조 경로의 LLM 조회 조건 추출 평가
│   └── calibrate_thresholds.py            SRoBERTa 검색의 점수와 순위 차이 기준 보정
├── regression.py                         임베딩·키워드 양쪽의 대표 질문 회귀 검사
├── compare.py                            같은 질문의 키워드·임베딩 답변 비교
├── gen_data.py                           가상 데이터와 선택 사항인 엑셀 출력 생성
├── templates/                            팀 가상 데이터 입력 양식
├── output/                               로컬 어댑터, 실험 결과, 로그 등 Git 제외 경로
├── NORMALIZE.md                          표현 정규화 설계와 검토 사항
└── CONTRIBUTING.md                       커밋, 브랜치, PR, 샘플 데이터 작업 규칙
```

### Request Flow

```text
web/widget.js
└── POST /api/chat → server.chat()
    └── agent.reply()
        ├── 질문 보정 및 후속 질문 해석
        ├── Jeff 또는 JEV + LLM
        │   ├── agent._guard() → 지원 범위와 역할 확인
        │   ├── intent_classifier.classify() → 마스킹 → Jeff/JEV → 업무 라벨
        │   ├── chat_planner.plan() / plan_many() → 마스킹 → llm.provider()
        │   │   └── Ollama 또는 Claude → 동작 계획 JSON → Pydantic 검증
        │   ├── 분류와 계획의 업무 비교 → 필요한 경우 되묻기
        │   └── agent._execute_plan()
        │       ├── normalize.py → 기간, 지역, 매장 등 조회 조건
        │       └── tools.py → 등록 메뉴, 문서, 리뷰, QSC → 서버 답변과 링크
        └── 보조 경로 → 규칙 + 키워드/임베딩 → 서버 답변과 링크
```

1. **질문과 이전 맥락을 해석한다.** `server.chat()`이 `message`, `history`, `brand_id`, `role`을 받는다. `agent.reply()`가 오타를 보정하고 직전 되묻기와 이어진 짧은 답변을 연결한다. 이전 링크를 가리키는 질문은 현재 브랜드와 역할에서 허용된 등록 메뉴인지 다시 확인한다.
2. **업무를 분류한다.** `intent_classifier.py`가 마스킹한 질문을 `review`(매장 리뷰), `qsc`(매장 점검), `manual`(운영 매뉴얼), `recipe`(레시피), `education`(LMS), `NULL`(지원 범위 밖) 중 하나로 분류한다. 입력에서 범위 밖 요청이나 비공개 문서를 확인하는 검사가 모델 호출 앞에 있다.
3. **동작을 결정한다.** `chat_planner.py`가 마스킹한 질문과 업무 라벨을 LLM에 보낸다. 계획에는 `open_screen`, `query_data`, `read_document`, `compare_periods`, `list_documents`, `clarify` 중 하나와 필요한 추가 조건이 들어간다. 2~3개로 나눌 수 있는 복합 요청은 각각 분류하고 동작 계획은 한 번에 받는다.
4. **서버가 계획을 실행한다.** 두 판단이 일치하면 서버가 원문에서 기간·매장·지역 같은 조건을 추출한다. 메뉴 목록과 역할, 문서 공개 여부를 확인해 허용된 데이터와 링크로 답변을 만든다. 판단이 다르면 업무를 되묻는다. 두 판단이 `NULL`이어도 등록 메뉴 위치를 명시적으로 물은 경우 권한을 확인해 안내할 수 있다.
5. **위젯이 답변을 표시한다.** `widget.js`가 `answer`의 상대 경로 링크를 이동 버튼으로 표시하고 `routing`으로 해당 요청의 처리 경로를 갱신한다.

### Code Reading Guide

1. [server.py](server.py)에서 채팅 입력과 응답 경계를 확인하고, [agent.py](agent.py)의 `reply()`와 `_planned_answer()`에서 주 경로와 장애 전환을 읽는다.
2. [intent_classifier.py](intent_classifier.py)에서 Jeff/JEV가 받는 질문과 라벨을 확인한다. [chat_planner.py](chat_planner.py)의 `ActionPlan`과 `CompoundPlan`을 보면 LLM이 정하는 범위를 알 수 있다. 실제 모델 요청 구현은 [llm.py](llm.py)에 있다.
3. [agent.py](agent.py)의 `_execute_plan()`에서 어떤 조회 함수를 부르는지 확인한다. [tools.py](tools.py)의 `find_screen()`, `search_docs()`, `get_review_stats()`, `get_qsc_results()`가 메뉴와 데이터 제공 방식을 보여준다. 표현을 기간·지역·업무 조건으로 바꾸는 규칙은 [normalize.py](normalize.py)와 [NORMALIZE.md](NORMALIZE.md)에 있다.
4. [web/widget.js](web/widget.js)에서 서버 응답이 이동 버튼과 경로 표시로 이어지는 방식을, [evaluation/test_intent_classifier.py](evaluation/test_intent_classifier.py)에서 복합 질문·되묻기·모델 장애 사례를 확인한다.

### Search, Data, and Privacy

- **검색과 집계**. `tools.py`가 가상 리뷰의 매장 ID를 `data/shops.json`과 연결해 지역을 계산한다. 평균 별점은 별점 값이 있는 리뷰를 기준으로 계산한다. AI 스코어는 5점 만점으로 표시한다. 문서와 메뉴는 키워드와 임베딩을 함께 사용한다. 기본 SRoBERTa에서 보조 경로의 의도 선택 기준은 1위 점수 0.62와 1·2위 차이 0.16이며, 메뉴 검색 기준은 1위 0.70이다. 문서별 기준은 `embed.py`의 `SROBERTA_GATES`에 있다.
- **모델 입력**. 모델에는 마스킹한 질문과 분류·계획에 필요한 지시를 전달한다. 후속 질문은 서버에서 이전 질문과 결합한 문장이 전달될 수 있다. 대화 기록 전체와 서버의 조회 결과, 리뷰 본문과 점수, 매장 목록은 모델 호출 본문에서 제외한다.
- **마스킹과 기록**. `mask.py`가 매장명, 이름, 전화번호, 이메일, 주소, 긴 번호 등을 치환한다. 마스킹 뒤에도 긴 번호나 `@`가 남으면 모델 전송을 중단한다. 질문 로그를 켜면 마스킹된 질문, 시각, 모드·의도 등 메타데이터를 `QUESTION_LOG` 경로에 저장한다. [검색 도구](tools.py) · [마스킹](mask.py) · [질문 기록](server.py)

## API

| 경로 | 용도 |
| --- | --- |
| `GET /` | 모의 화면과 채팅 위젯 |
| `GET /docs` | FastAPI의 요청 모델과 엔드포인트 확인 |
| `GET /api/info` | 현재 서버의 `intent_provider`, `llm`, `model`, `search`, `llm_route` 등의 설정 확인 |
| `POST /api/chat` | 질문과 선택 입력인 `history`, `brand_id`, `role`을 받아 채팅 결과 반환 |
| `GET /api/data/{name}` | 모의 화면이 읽는 샘플 데이터. `menu`, `recipes`, `manuals`, `reviews`, `qsc`, `shops`를 허용한다. |
| `GET /static/{path}` | `web/`의 정적 파일 제공 |

`/api/chat`은 `message`가 필수다. `history`는 `role`이 `user` 또는 `assistant`이고 `content`가 문장인 이전 대화 목록이며, 생략 시 빈 목록을 쓴다. 데모의 기본 `brand_id`는 `298`, `role`은 본사 직원인 `staff`다. `master`는 본부 마스터 데모 역할이며, 메뉴 권한은 `data/menu_map.json`의 `roles`에 있다.

응답의 `answer`는 사용자에게 보여줄 텍스트다. `routing`은 해당 요청의 경로인 `jeff`, `jev`, `legacy`를 나타낸다. `classification`은 단일 분류, `classifications`는 복합 요청의 분류 목록이다. 모델이 호출된 응답에는 `llm`이 제공될 수 있으며, 장애 전환 시 `fallback_reason`을 확인할 수 있다. [FastAPI 진입점](server.py) · [응답 조립](agent.py)

## WESOP Integration

| 연결 지점 | 위솝에서 확인하거나 연결할 부분 |
| --- | --- |
| 내부 데이터 | `tools.py`가 읽는 가상 JSON을 프랜솔 내부 DB나 서비스 조회로 연결한다. PoC 설계 당시 별도 프랜솔 API를 사용하지 않았고, 레시피와 매뉴얼 본문은 텍스트로 준비되어 있다고 가정했다. |
| 로그인과 권한 | 데모 위젯은 요청 본문에 브랜드 ID와 역할을 넣는다. 운영에서는 인증된 세션에서 브랜드·역할·담당 매장 범위를 가져와 조회 단계에 적용한다. `/api/data/{name}`의 샘플 제공 경로도 운영 배포에서 처리 방식을 정한다. |
| 채널톡과 위젯 | 프랜솔 PC 웹에 위젯을 삽입하고 AI 버튼은 채널톡 버튼 왼쪽에 배치한다. `widget.js`의 `showAI`와 `showHuman`을 실제 채널톡 SDK의 열기·닫기 동작과 연결한다. 데모의 상담원 연결은 모의 패널을 연다. |
| 화면 이동 | 레시피·매뉴얼·리뷰의 운영 화면에서 `keyword`, `id`, `shop`, `start`, `end` 같은 쿼리를 지원하는지 확인한다. QSC 점검표·모듈·운영계획의 생성 창은 `openCreate*` 쿼리를 사용한다. |
| 모델과 로그 | 내부 승인 모델과 키를 결정하고 JEV·Claude 각각의 실제 호출과 대체 경로를 검증한다. 모델 캐시, 문의 로그 저장 여부와 보관 위치도 배포 환경에서 정한다. |
| 검색 규모 | 실제 매뉴얼이 들어오면 문단 단위 색인과 검색 근거 표시를 확인한다. 문서가 수천 건 규모로 늘어날 때는 현재 로컬 색인의 속도와 용량을 측정해 벡터 저장소 도입을 판단한다. |

커밋, 브랜치, PR과 데이터 작업 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md)를 따른다.

## Jeff LoRA

[FranSOL 6개 의도 분류 LoRA 다운로드](https://huggingface.co/KUcarrot/fransol-six-lora)
