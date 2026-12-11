"""프랜솔의 환경 변수와 기본 실행 설정을 관리한다."""

import math
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
OUTPUT_DIR = ROOT_DIR / "output"
DEMO_TODAY = date(2026, 11, 26)
DEMO_BRAND_ID = 298

PLANNED_INTENT_PROVIDERS = frozenset({"jeff", "jev"})
DEFAULT_INTENT_PROVIDER = "jeff"
DEFAULT_LLM_PROVIDER = "ollama"
SROBERTA_MODEL = "jhgan/ko-sroberta-multitask"
EMBED_CACHE_DIR = DATA_DIR / ".embed_cache"
INTENT_TIMEOUT = 10

# 배포 환경과 PowerShell에서 이미 설정한 값이 로컬 .env보다 우선한다.
load_dotenv(ROOT_DIR / ".env", override=False, encoding="utf-8-sig")

SEARCH_MODE = os.getenv("SEARCH_MODE", "embedding")
EMBED_MODEL = os.getenv("EMBED_MODEL", SROBERTA_MODEL)
EMBED_MODEL_DIR = Path(os.getenv("EMBED_MODEL_DIR", str(EMBED_CACHE_DIR / "models")))
LLM_ROUTE = os.getenv("LLM_ROUTE", "fallback")
QUESTION_LOG = os.getenv("QUESTION_LOG", str(OUTPUT_DIR / "question_log.jsonl"))


def intent_provider() -> str:
    """설정된 의도 분류기 이름을 반환한다."""
    return os.getenv("INTENT_PROVIDER", DEFAULT_INTENT_PROVIDER).strip().lower() or "none"


def jeff_settings() -> tuple[str, int]:
    """로컬 Jeff의 어댑터 이름과 포트를 반환한다."""
    port = int(os.getenv("JEFF_PORT", "8765"))
    if not 1 <= port <= 65535:
        raise ValueError("JEFF_PORT는 1~65535 사이여야 합니다.")
    model = os.getenv("JEFF_MODEL", "").strip() or "fransol-six"
    return model, port


def jev_settings() -> tuple[str, str]:
    """TypeSafe JEV의 모델 이름과 API 키를 반환한다."""
    model = os.getenv("JEV_MODEL", "").strip() or "jev-latest"
    return model, os.getenv("TYPESAFE_API_KEY", "").strip()


def llm_provider() -> str:
    """LLM 제공자를 결정하고 이전 AGENT_MODE 설정을 지원한다."""
    name = os.getenv("LLM_PROVIDER", "").strip().lower()
    if name:
        return name if name in {"ollama", "claude"} else "none"
    legacy_mode = os.getenv("AGENT_MODE")
    if legacy_mode == "claude":
        return "claude"
    if legacy_mode == "rule":
        return "none"
    return DEFAULT_LLM_PROVIDER


def llm_model(provider_name: str) -> str:
    """공통 모델 설정과 선택한 제공자의 모델 설정을 적용한다."""
    model = os.getenv("LLM_MODEL", "").strip()
    if provider_name == "claude":
        return (
            model or os.getenv("CLAUDE_MODEL") or os.getenv("AGENT_MODEL")
            or "claude-sonnet-5-5"
        )
    return model or os.getenv("OLLAMA_MODEL") or "qwen2.5:7b"


def llm_timeout() -> float:
    """LLM 요청 타임아웃을 초 단위로 반환한다."""
    timeout = float(os.getenv("LLM_TIMEOUT", "30"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("LLM_TIMEOUT은 0보다 큰 유한한 수여야 합니다.")
    return timeout


def ollama_url() -> str:
    """Ollama 채팅 API 주소를 반환한다."""
    return os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/") + "/api/chat"
