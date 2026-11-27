"""Compare the three embedding models with the versioned FranSOL question sets.

Run from the project root with `python -m evaluation.compare_embeddings`.
Requires PyTorch, Transformers, and NumPy. Model caches and results go under
output/embedding-benchmark.
"""

import gc
import hashlib
import json
import statistics
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from huggingface_hub import snapshot_download
from transformers import AutoModel, AutoTokenizer

import embed
import tools


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "team"
OUTPUT = ROOT / "output" / "embedding-benchmark"
THREADS = 4
BATCH_SIZE = 12
MODEL_SPECS = [
    {
        "key": "e5",
        "name": "intfloat/multilingual-e5-large",
        "revision": "3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3",
        "max_tokens": 512,
        "use_prefix": True,
        "gates": {"intent": (0.93, 0.0), "menu": (0.88, 0.03)},
    },
    {
        "key": "koe5",
        "name": "nlpai-lab/KoE5",
        "revision": "a40a5d386be5f9a0db9d747104f14ab30b065f4f",
        "max_tokens": 512,
        "use_prefix": True,
        "gates": {"intent": (0.84, 0.0), "menu": (0.8, 0.0)},
    },
    {
        "key": "sroberta",
        "name": "jhgan/ko-sroberta-multitask",
        "revision": "8fca7c9c98c26599be0e14b9916b11a756a26f19",
        "max_tokens": 128,
        "use_prefix": False,
        "gates": {"intent": (0.67, 0.07), "menu": (0.65, 0.03)},
    },
]
MODEL_FILES = [
    "config.json", "model.safetensors", "tokenizer.json",
    "tokenizer_config.json", "special_tokens_map.json", "1_Pooling/config.json",
]


def load_model(spec):
    model_path = OUTPUT / "models" / spec["key"]
    revision_path = model_path / "revision.txt"
    if (not revision_path.is_file() or revision_path.read_text().strip() != spec["revision"]
            or not all((model_path / name).is_file() for name in MODEL_FILES)):
        snapshot_download(
            repo_id=spec["name"], revision=spec["revision"], token=False,
            local_dir=model_path, cache_dir=OUTPUT / "model-cache", allow_patterns=MODEL_FILES,
        )
        revision_path.write_text(spec["revision"], encoding="ascii")

    tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True, trust_remote_code=False)
    model = AutoModel.from_pretrained(model_path, local_files_only=True, trust_remote_code=False).eval()
    return model, tokenizer, (model_path / "model.safetensors").stat().st_size


def encode(model, tokenizer, texts, role, spec, batch_size=BATCH_SIZE):
    if spec["use_prefix"]:
        texts = [f"{role}: {text}" for text in texts]
    batches = []
    with torch.inference_mode():
        for start in range(0, len(texts), batch_size):
            tokens = tokenizer(
                texts[start:start + batch_size], padding=True, truncation=True,
                max_length=spec["max_tokens"], return_tensors="pt",
            )
            token_vectors = model(**tokens).last_hidden_state
            mask = tokens["attention_mask"].unsqueeze(-1).to(token_vectors.dtype)
            pooled = (token_vectors * mask).sum(dim=1) / mask.sum(dim=1).clamp_min(1)
            batches.append(torch.nn.functional.normalize(pooled, dim=1).numpy())
    return np.concatenate(batches)


def rank_questions(question_rows, expected_field, candidates, candidate_role, gate, model, tokenizer, spec):
    questions = [row["query"] for row in question_rows]
    labels, candidate_texts = zip(*candidates)
    question_vectors = encode(model, tokenizer, questions, "query", spec)
    candidate_vectors = encode(model, tokenizer, list(candidate_texts), candidate_role, spec)
    results = []
    for row, similarities in zip(question_rows, question_vectors @ candidate_vectors.T):
        scores = {}
        for label, similarity in zip(labels, similarities):
            scores[label] = max(scores.get(label, -1.0), float(similarity))
        ranked = sorted(scores, key=scores.get, reverse=True)
        expected = row[expected_field]
        first, second = ranked[:2]
        gap = scores[first] - scores[second]
        results.append({
            **row,
            "first": first,
            "second": second,
            "s1": scores[first],
            "margin": gap,
            "rank": ranked.index(expected) + 1,
            "accepted": scores[first] >= gate[0] and gap >= gate[1],
        })
    return results


def summarize(rows):
    accepted = [row for row in rows if row["accepted"]]
    return {
        "questions": len(rows),
        "top1": sum(row["rank"] == 1 for row in rows),
        "top2": sum(row["rank"] <= 2 for row in rows),
        "mrr": statistics.mean(1 / row["rank"] for row in rows),
        "correct_auto": sum(row["rank"] == 1 for row in accepted),
        "wrong_auto": sum(row["rank"] != 1 for row in accepted),
        "held": len(rows) - len(accepted),
        "held_top1": sum(row["rank"] == 1 and not row["accepted"] for row in rows),
    }


def measure_latency(model, tokenizer, menu_questions, spec):
    texts = [row["query"] for row in menu_questions]
    for text in texts[:5]:
        encode(model, tokenizer, [text], "query", spec)
    timings = []
    for text in texts:
        start = time.perf_counter()
        encode(model, tokenizer, [text], "query", spec)
        timings.append((time.perf_counter() - start) * 1000)
    return {
        "questions": len(timings),
        "p50_ms": round(statistics.median(timings), 1),
        "p95_ms": round(float(np.quantile(timings, 0.95)), 1),
    }


def write_report(results):
    lines = [
        "# 프랜솔 임베딩 모델 3종 재검증",
        "",
        "의도 분류 250문항(유형별 50개), 본사 직원 메뉴 검색 50문항을 사용했습니다. "
        "기존에 평가한 25문항을 뺀 새 문항 275개도 따로 집계했습니다.",
        "",
        "같은 PyTorch CPU 환경에서 4스레드로 실행했습니다. 의도 예문과 메뉴 후보를 고정하고 "
        "후보별 최대 코사인 유사도로 순위를 정했습니다. 메뉴 후보는 본사 직원 권한으로 제한했습니다.",
        "",
        "## 전체 질문 결과",
        "",
        "| 모델 | 의도 1위 / 상위 2위 | 메뉴 1위 / 상위 2위 | 인코딩 중앙값 / p95 |",
        "| --- | --- | --- | --- |",
    ]
    for result in results:
        intent = result["intent"]["all"]
        menu = result["menu"]["all"]
        latency = result["latency"]
        lines.append(
            f"| {result['model']} | {intent['top1']}/{intent['questions']} · {intent['top2']}/{intent['questions']} "
            f"| {menu['top1']}/{menu['questions']} · {menu['top2']}/{menu['questions']} "
            f"| {latency['p50_ms']} ms · {latency['p95_ms']} ms |"
        )
    lines.extend([
        "",
        "인코딩 시간은 모델을 미리 로딩한 상태에서 같은 메뉴 질문 50개를 한 건씩 처리한 시간입니다. "
        "토큰화와 임베딩 계산이 포함됩니다.",
        "",
        "## 새 질문만 평가한 결과",
        "",
        "| 모델 | 의도 1위 | 의도 상위 2위 | 메뉴 1위 | 메뉴 상위 2위 |",
        "| --- | --- | --- | --- | --- |",
    ])
    for result in results:
        intent = result["intent"]["new"]
        menu = result["menu"]["new"]
        lines.append(
            f"| {result['model']} | {intent['top1']}/{intent['questions']} | {intent['top2']}/{intent['questions']} "
            f"| {menu['top1']}/{menu['questions']} | {menu['top2']}/{menu['questions']} |"
        )
    lines.extend([
        "",
        "## 의도별 1위 정답 수",
        "",
        "| 모델 | 리뷰 / 50 | QSC / 50 | 레시피 / 50 | 매뉴얼 / 50 | 메뉴 안내 / 50 |",
        "| --- | --- | --- | --- | --- | --- |",
    ])
    for result in results:
        groups = result["intent_by_type"]
        values = " | ".join(str(groups[label]["top1"]) for label in embed.INTENT_EXAMPLES)
        lines.append(f"| {result['model']} | {values} |")
    lines.extend([
        "",
        "## 이전 자동 응답 기준 적용 결과",
        "",
        "이전 실험의 모델별 1위 유사도와 1·2위 차이 기준을 고정했습니다. "
        "이 질문 세트는 정답이 하나인 정상 질문으로 구성됩니다. 보류 중 1위 정답은 추가로 자동 응답할 수 있었던 문항입니다.",
        "",
        "| 모델 | 과제 | 기준 (1위 / 차이) | 자동 정답 | 자동 오답 | 보류 | 보류 중 1위 정답 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    for result in results:
        for stage, label in (("intent", "의도"), ("menu", "메뉴")):
            stage_result = result[stage]
            top1, margin = stage_result["gate"]
            stats = stage_result["all"]
            lines.append(
                f"| {result['model']} | {label} | {top1:.2f} / {margin:.2f} "
                f"| {stats['correct_auto']} | {stats['wrong_auto']} | {stats['held']} | {stats['held_top1']} |"
            )
    lines.extend([
        "",
        "질문별 정답, 상위 후보, 유사도, 기존 문항 표시 및 모델 버전은 같은 폴더의 results.json에 있습니다.",
    ])
    (OUTPUT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    torch.set_num_threads(THREADS)
    torch.set_num_interop_threads(1)
    intent_source = DATA / "intent_queries.json"
    menu_source = DATA / "menu_queries.json"
    intent_bytes, menu_bytes = intent_source.read_bytes(), menu_source.read_bytes()
    intent_questions, menu_questions = json.loads(intent_bytes), json.loads(menu_bytes)
    intent_candidates = [(intent, text) for intent, examples in embed.INTENT_EXAMPLES.items() for text in examples]
    menu_ids, menu_texts = tools._menu_texts()
    visible = {menu["id"] for menu in tools.MENU if tools.can_see(menu, tools.DEFAULT_ROLE)}
    menu_candidates = [(key, text) for key, text in zip(menu_ids, menu_texts) if key in visible]
    if Counter(row["expected_intent"] for row in intent_questions) != {key: 50 for key in embed.INTENT_EXAMPLES}:
        raise ValueError("Expected 50 questions for each supported intent")
    if len(menu_questions) != 50 or {row["expected_menu_id"] for row in menu_questions} != visible:
        raise ValueError("Expected 50 questions covering the staff menu catalog")

    OUTPUT.mkdir(parents=True, exist_ok=True)
    results = []
    for spec in MODEL_SPECS:
        print(f"Loading {spec['name']}", flush=True)
        model, tokenizer, model_bytes = load_model(spec)
        result = {
            "model": spec["name"], "revision": spec["revision"],
            "dimension": model.config.hidden_size, "weights_bytes": model_bytes,
        }
        for stage, questions, field, candidates, candidate_role in (
            ("intent", intent_questions, "expected_intent", intent_candidates, "query"),
            ("menu", menu_questions, "expected_menu_id", menu_candidates, "passage"),
        ):
            gate = spec["gates"][stage]
            rows = rank_questions(questions, field, candidates, candidate_role, gate, model, tokenizer, spec)
            result[stage] = {
                "gate": gate,
                "all": summarize(rows),
                "new": summarize([row for row in rows if not row["previously_evaluated"]]),
                "questions": rows,
            }
            print(stage, result[stage]["all"], flush=True)
        result["intent_by_type"] = {
            key: summarize([row for row in result["intent"]["questions"] if row["expected_intent"] == key])
            for key in embed.INTENT_EXAMPLES
        }
        result["latency"] = measure_latency(model, tokenizer, menu_questions, spec)
        print("latency", result["latency"], flush=True)
        results.append(result)
        del model
        gc.collect()

    payload = {
        "threads": THREADS, "batch_size": BATCH_SIZE, "torch_version": torch.__version__,
        "datasets": {
            str(path.relative_to(ROOT).as_posix()): hashlib.sha256(content).hexdigest()
            for path, content in ((intent_source, intent_bytes), (menu_source, menu_bytes))
        },
        "models": results,
    }
    (OUTPUT / "results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(results)
    print(OUTPUT / "report.md", flush=True)


if __name__ == "__main__":
    main()
