"""SRoBERTa를 사용한 로컬 의미 검색과 질문 분류."""
import hashlib
import json
import os
from pathlib import Path
from threading import Lock

import numpy as np

SROBERTA = "jhgan/ko-sroberta-multitask"
SROBERTA_REVISION = "8fca7c9c98c26599be0e14b9916b11a756a26f19"
MODEL_NAME = os.environ.get("EMBED_MODEL", SROBERTA)
CACHE = Path(__file__).parent / "data" / ".embed_cache"
MODEL_DIR = Path(os.environ.get("EMBED_MODEL_DIR", str(CACHE / "models")))
SROBERTA_GATES = {"intent": (0.62, 0.16), "menu": (0.70, 0.00),
                  "recipe": (0.60, 0.06), "manual": (0.60, 0.06),
                  "manual_semantic": (0.70, 0.06), "coffee_temperature": (0.70, 0.035),
                  "temperature_modifier": (0.55, 0.04), "temperature_phrase": (0.70, 0.08),
                  "manual_intent_recovery": (0.53, 0.04), "manual_recovery": (0.73, 0.09),
                  "manual_task_recovery": (0.65, 0.06), "manual_phase": (0.65, 0.065),
                  "manual_body": (0.60, 0.06), "manual_body_multiple": (0.52, 0.06),
                  "manual_body_phased": (0.55, 0.06)}
MANUAL_TASK_MIN_SIM = 0.55


def passes_gate(scores, stage):
    top = sorted(scores.values(), reverse=True)
    if not top:
        return False
    minimum, margin = SROBERTA_GATES[stage]
    return top[0] >= minimum and (len(top) == 1 or top[0] - top[1] >= margin)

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
_model_lock = Lock()


class _SRoBERTa:
    """작성자가 공개한 FP32 ONNX 모델을 CPU에서 실행한다."""

    def __init__(self):
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        directory = MODEL_DIR / "ko-sroberta-multitask"
        graph = directory / "model.onnx"
        tokenizer_path = directory / "tokenizer.json"
        if not graph.is_file() or not tokenizer_path.is_file():
            from huggingface_hub import hf_hub_download

            for path, source in ((graph, "onnx/model.onnx"), (tokenizer_path, "tokenizer.json")):
                if not path.is_file():
                    downloaded = hf_hub_download(
                        SROBERTA, source, revision=SROBERTA_REVISION, local_dir=directory,
                        cache_dir=MODEL_DIR / "hub", token=False,
                    )
                    if Path(downloaded) != path:
                        Path(downloaded).replace(path)

        self._tokenizer = Tokenizer.from_file(str(tokenizer_path))
        self._tokenizer.enable_truncation(max_length=128)
        self._tokenizer.enable_padding(pad_id=self._tokenizer.token_to_id("[PAD]"))
        options = SessionOptions()
        options.intra_op_num_threads = 4
        self._session = InferenceSession(str(graph), sess_options=options, providers=["CPUExecutionProvider"])
        self._input_names = [item.name for item in self._session.get_inputs()]

    def embed(self, texts, batch_size=12):
        for start in range(0, len(texts), batch_size):
            tokens = self._tokenizer.encode_batch(texts[start:start + batch_size])
            mask = np.array([token.attention_mask for token in tokens], dtype=np.int64)
            data = {
                "input_ids": np.array([token.ids for token in tokens], dtype=np.int64),
                "attention_mask": mask,
                "token_type_ids": np.array([token.type_ids for token in tokens], dtype=np.int64),
            }
            hidden = self._session.run(["last_hidden_state"], {name: data[name] for name in self._input_names})[0]
            weights = mask[:, :, None].astype(hidden.dtype)
            yield from (hidden * weights).sum(axis=1) / weights.sum(axis=1).clip(min=1)


def available():
    global _model, _disabled
    if _model is not None:
        return True
    with _model_lock:
        if _disabled:
            return False
        if _model is None:
            try:
                if MODEL_NAME == SROBERTA:
                    _model = _SRoBERTa()
                else:
                    from fastembed import TextEmbedding

                    _model = TextEmbedding(MODEL_NAME, cache_dir=str(MODEL_DIR))
            except Exception as e:  # 라이브러리 없음·다운로드 실패 → 키워드 검색으로
                print(f"[embed] 임베딩 사용 불가, 키워드 검색으로 동작: {type(e).__name__}: {e}")
                _disabled = True
        return _model is not None


def _encode(texts, role="query"):
    # e5 계열 모델은 문장 앞에 'query: ' / 'passage: '를 붙여야 성능이 나온다.
    if "e5" in MODEL_NAME.lower():
        texts = [f"{role}: {t}" for t in texts]
    v = np.array(list(_model.embed(list(texts))), dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def encode_query(text):
    return _encode([text])[0]


class Index:
    """미리 문장들을 벡터로 바꿔 두고 질문과의 코사인 유사도를 계산한다."""

    def __init__(self, name, keys, texts, role="passage"):
        self.keys = keys
        version = SROBERTA_REVISION if MODEL_NAME == SROBERTA else MODEL_NAME
        h = hashlib.md5(json.dumps([version, role, keys, texts], ensure_ascii=False).encode()).hexdigest()[:12]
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
_index_lock = Lock()


def index(name, build, role="passage"):
    """build() -> (keys, texts). 처음 호출 때 한 번만 만든다."""
    with _index_lock:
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
