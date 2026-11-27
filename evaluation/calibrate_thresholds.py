"""Calibrate SRoBERTa thresholds with local, labeled FranSOL questions."""

import json
import random
from collections import defaultdict
from pathlib import Path

import embed
import tools


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "team"
OUTPUT = ROOT / "output" / "embedding-thresholds"
OLD_GATES = {"intent": (0.67, 0.07), "menu": (0.65, 0.03)}
EXCEPTIONS = {"out_of_scope", "clarify"}


def read(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def split_samples(normals, exceptions, field):
    groups = defaultdict(list)
    for row in normals:
        groups[row[field]].append(row)
    tuning, validation = [], []
    round_up = False
    rng = random.Random(82)
    for label, rows in groups.items():
        old = [row for row in rows if row["previously_evaluated"]]
        fresh = [row for row in rows if not row["previously_evaluated"]]
        rng.shuffle(fresh)
        cut = (len(rows) + round_up) // 2 - len(old)
        if len(rows) % 2:
            round_up = not round_up
        tuning.extend((row, label, "tuning") for row in old + fresh[:cut])
        validation.extend((row, label, "validation") for row in fresh[cut:])

    for kind in sorted(EXCEPTIONS):
        rows = [row for row in exceptions if row["expected"] == kind]
        rng.shuffle(rows)
        cut = len(rows) // 2
        tuning.extend((row, kind, "tuning") for row in rows[:cut])
        validation.extend((row, kind, "validation") for row in rows[cut:])
    return tuning + validation


def score(samples, stage):
    query_vectors = embed._encode([row["query"] for row, _, _ in samples])
    allowed = {m["id"] for m in tools.MENU if tools.can_see(m, tools.DEFAULT_ROLE)}
    menu_index = embed.index("menu", tools._menu_texts) if stage == "menu" else None
    results = []
    for (row, expected, split), vector in zip(samples, query_vectors):
        scores = (
            {key: value for key, value in menu_index.scores(vector).items() if key in allowed}
            if menu_index is not None else embed.classify_intent(vector)[2]
        )
        first, second = sorted(scores, key=scores.get, reverse=True)[:2]
        results.append({
            "id": row["id"], "query": row["query"], "expected": expected, "split": split,
            "first": first, "second": second, "s1": scores[first], "margin": scores[first] - scores[second],
        })
    return results


def measure(rows, gate):
    minimum, gap = gate
    accepted = [row for row in rows if row["s1"] >= minimum and row["margin"] >= gap]
    normal = sum(row["expected"] not in EXCEPTIONS for row in rows)
    correct = sum(row["first"] == row["expected"] for row in accepted)
    outside = sum(row["expected"] == "out_of_scope" for row in accepted)
    ambiguous = sum(row["expected"] == "clarify" for row in accepted)
    return {
        "normal": normal,
        "correct": correct,
        "wrong": len(accepted) - correct - outside - ambiguous,
        "outside_accepted": outside,
        "ambiguous_accepted": ambiguous,
        "outside": sum(row["expected"] == "out_of_scope" for row in rows),
        "ambiguous": sum(row["expected"] == "clarify" for row in rows),
        "held_normal": normal - (len(accepted) - outside - ambiguous),
    }


def calibrate(tuning, *, tolerate_one_error):
    options = []
    for minimum in range(25, 96):
        for gap in range(0, 21):
            gate = (minimum / 100, gap / 100)
            m = measure(tuning, gate)
            if m["outside_accepted"] or m["ambiguous_accepted"]:
                continue
            if m["wrong"] and (not tolerate_one_error or m["wrong"] > 1 or m["correct"] < 19):
                continue
            options.append((-m["correct"], m["wrong"], gate[1], -gate[0], gate))
    return min(options)[-1]


def write_report(results):
    lines = [
        "# 프랜솔 SRoBERTa 임계값 실험",
        "",
        "서버와 같은 ONNX 모델과 본사직원 메뉴 후보를 사용했습니다. 정상 질문 300개와 "
        "애매한 질문·범위 밖 질문 56개를 조정용 178개와 검증용 178개로 나눴습니다.",
        "",
        "점수는 1위 후보의 코사인 유사도와 1·2위 차이입니다. 기준 조정은 조정용 질문으로 진행했습니다. "
        "검증 표는 순수 임베딩 기준에 따르며, 앱의 메뉴명·조회 키워드 규칙은 적용되지 않았습니다.",
        "",
        "| 과제 | 기준 | 1위 / 차이 | 자동 정답 | 자동 오답 | 정상 질문 보류 | 범위 밖 오수락 | 애매한 질문 오수락 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    names = {"previous": "이전", "strict": "오답 0건 우선", "balanced": "정밀도 95% 목표"}
    for stage, title in (("intent", "의도"), ("menu", "메뉴")):
        for name, row in results[stage]["runs"].items():
            minimum, gap = row["gate"]
            m = row["validation"]
            lines.append(
                f"| {title} | {names[name]} | {minimum:.2f} / {gap:.2f} "
                f"| {m['correct']}/{m['normal']} | {m['wrong']} | {m['held_normal']} "
                f"| {m['outside_accepted']}/{m['outside']} | {m['ambiguous_accepted']}/{m['ambiguous']} |"
            )
    (OUTPUT / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    if embed.MODEL_NAME != embed.SROBERTA or not embed.available():
        raise SystemExit("Load the default SRoBERTa embedding model before running calibration")

    exceptions = read("embedding_exception_queries")
    output = {}
    for stage, field in (("intent", "expected_intent"), ("menu", "expected_menu_id")):
        samples = split_samples(
            read(f"{stage}_queries"),
            [row for row in exceptions if row["task"] == stage], field,
        )
        results = score(samples, stage)
        tuning = [r for r in results if r["split"] == "tuning"]
        validation = [r for r in results if r["split"] == "validation"]
        gates = {
            "previous": OLD_GATES[stage],
            "strict": calibrate(tuning, tolerate_one_error=False),
            "balanced": calibrate(tuning, tolerate_one_error=True),
        }
        runs = {}
        for name, gate in gates.items():
            runs[name] = {"gate": gate, "tuning": measure(tuning, gate), "validation": measure(validation, gate)}
            print(stage, name, runs[name], flush=True)
        output[stage] = {"runs": runs, "questions": results}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "results.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(output)


if __name__ == "__main__":
    main()
