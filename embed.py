"""임베딩 검색 (서버 안에서만 동작, 외부로 데이터를 보내지 않음).

문장을 숫자 좌표(벡터)로 바꿔 '뜻이 가까운' 메뉴·문서·질문 유형을 찾는다.
- 모델: 공개 다국어 임베딩 모델(기본 intfloat/multilingual-e5-large, 약 2.2GB. 작은 모델은 한국어 정확도가 낮았음).
  처음 한 번만 Hugging Face에서 내려받아 이 컴퓨터의 ~/.cache/fastembed 에 저장하고, 이후에는 인터넷 없이 동작한다.
- SEARCH_MODE=keyword 로 끄면 기존 키워드 검색만 쓴다. fastembed가 없을 때도 자동으로 키워드 검색으로 돌아간다.
"""
import hashlib
import json
import os
from pathlib import Path

import numpy as np

MODEL_NAME = os.environ.get("EMBED_MODEL", "intfloat/multilingual-e5-large")
CACHE = Path(__file__).parent / "data" / ".embed_cache"   # 문서 벡터 캐시
# 모델 파일 저장 위치. 기본값(시스템 임시 폴더)은 재부팅 때 지워질 수 있어 홈 폴더로 고정한다.
MODEL_DIR = os.environ.get("EMBED_MODEL_DIR", str(Path.home() / ".cache" / "fastembed"))

# 질문 유형별 예시 문장. 사용자가 단어를 다르게 써도 이 문장들과 뜻이 가까우면 그 유형으로 본다.
INTENT_EXAMPLES = {
    "review": ["리뷰 안 좋은 매장", "별점 낮은 곳", "손님 반응 어때", "고객 불만이 뭐야", "손님들이 왜 화났어",
               "매장 평판 어때", "평가가 나쁜 지점", "악평 많은 매장", "고객 만족도", "후기 어때"],
    "qsc": ["QSC 점수 낮은 매장", "점검 결과 어때", "위생 점수 꼴찌", "청결 상태 나쁜 매장", "매장 점검 점수",
            "심사 결과", "품질 서비스 청결 평가"],
    "recipe": ["레시피 알려줘", "음료 만드는 법", "커피 제조 방법", "메뉴 만드는 순서", "재료가 뭐야",
               "우유 들어간 음료", "샷 몇 개 들어가"],
    "manual": ["매뉴얼 알려줘", "위생 관리 방법", "오픈 준비 절차", "마감 할 때 뭐 해", "클레임 응대 방법", "기계 청소 방법"],
    "screen": ["어디서 해", "메뉴 어디 있어", "화면 어디야", "등록하려면 어떻게 해", "새로 만들고 싶어",
               "어디서 확인해", "설정 어디서 바꿔", "관리 화면"],
}

_model = None
_disabled = os.environ.get("SEARCH_MODE", "embedding") == "keyword"


def available():
    global _model, _disabled
    if _disabled:
        return False
    if _model is None:
        try:
            from fastembed import TextEmbedding
            _model = TextEmbedding(MODEL_NAME, cache_dir=MODEL_DIR)
        except Exception as e:  # 라이브러리 없음·다운로드 실패 → 키워드 검색으로
            print(f"[embed] 임베딩 사용 불가, 키워드 검색으로 동작: {type(e).__name__}: {e}")
            _disabled = True
            return False
    return True


def _encode(texts, role="query"):
    # e5 계열 모델은 문장 앞에 'query: ' / 'passage: '를 붙여야 성능이 나온다.
    if "e5" in MODEL_NAME.lower():
        texts = [f"{role}: {t}" for t in texts]
    v = np.array(list(_model.embed(texts)), dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def encode_query(text):
    return _encode([text])[0]


class Index:
    """미리 문장들을 벡터로 바꿔 두고, 질문과의 유사도(0~1)를 계산한다. 결과는 파일에 캐시."""

    def __init__(self, name, keys, texts, role="passage"):
        self.keys = keys
        h = hashlib.md5(json.dumps([MODEL_NAME, texts], ensure_ascii=False).encode()).hexdigest()[:12]
        f = CACHE / f"{name}_{h}.npy"
        if f.exists():
            self.vecs = np.load(f)
        else:
            self.vecs = _encode(texts, role)
            CACHE.mkdir(parents=True, exist_ok=True)
            np.save(f, self.vecs)

    def scores(self, qvec):
        """키별 최고 유사도 {key: score}."""
        sims = self.vecs @ qvec
        out = {}
        for k, s in zip(self.keys, sims):
            out[k] = max(out.get(k, -1.0), float(s))
        return out


_indexes = {}


def index(name, build, role="passage"):
    """build() -> (keys, texts). 처음 호출 때 한 번만 만든다."""
    if name not in _indexes:
        keys, texts = build()
        _indexes[name] = Index(name, keys, texts, role)
    return _indexes[name]


def classify_intent(qvec):
    idx = index("intent", lambda: (
        [k for k, xs in INTENT_EXAMPLES.items() for _ in xs],
        [x for xs in INTENT_EXAMPLES.values() for x in xs]), role="query")
    sc = idx.scores(qvec)
    best = max(sc, key=sc.get)
    return best, sc[best], sc
