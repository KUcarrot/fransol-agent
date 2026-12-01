"""AI(LLM) 질문 이해 정확도 측정.

실행:  LLM_PROVIDER=ollama .venv/bin/python -m evaluation.llm_eval
       LLM_PROVIDER=claude .venv/bin/python -m evaluation.llm_eval

질문마다 AI가 돌려준 {유형, 매장, 지역, 기간, 긍정/부정}을 정답과 비교한다.
정답에 적은 칸만 채점한다 (적지 않은 칸은 무엇이 나와도 상관없음).
결과는 output/llm_eval_<provider>_<model>.md 에 표로 저장한다.
"""
import json
import os
import time
from pathlib import Path

import llm as L

# (질문, 정답). 정답에 없는 칸은 채점하지 않는다. shops/region/period/sentiment는 ""이면 '비어 있어야 함'.
CASES = [
    # 리뷰
    ("어제 리뷰 안 좋았던 매장은?", {"intent": "review", "period": "어제", "sentiment": "부정", "shops": []}),
    ("지난주 홍대입구점 손님들 불평한 거", {"intent": "review", "period": "지난주", "sentiment": "부정", "shops": ["홍대입구점"]}),
    ("가게 평 좀 알려줘", {"intent": "review", "shops": []}),
    ("부산 쪽 매장 손님 반응 어때", {"intent": "review", "region": "부산", "shops": []}),
    ("이번 달 부산서면점 불만 후기", {"intent": "review", "period": "이번 달", "sentiment": "부정", "shops": ["부산서면점"]}),
    ("강남역점 요즘 손님 반응", {"intent": "review", "shops": ["강남역점"], "sentiment": ""}),
    ("칭찬 받은 리뷰만 보여줘", {"intent": "review", "sentiment": "긍정"}),
    ("최근 한 달 별점 낮은 매장", {"intent": "review", "period": "최근 30일"}),
    ("홍대점 장사 잘 돼?", {"intent": "review", "shops": ["홍대점"]}),
    ("강남역점이랑 홍대입구점 리뷰 비교해줘", {"intent": "review", "shops": ["강남역점", "홍대입구점"]}),
    ("손님들이 요즘 뭐 때문에 화났어?", {"intent": "review", "sentiment": "부정"}),
    # QSC
    ("판교 지점 점검 어땠어", {"intent": "qsc"}),
    ("위생 점수 제일 낮은 데", {"intent": "qsc", "shops": []}),
    ("부산서면점 QSC 결과 어때?", {"intent": "qsc", "shops": ["부산서면점"]}),
    ("청결 상태 나쁜 매장 알려줘", {"intent": "qsc"}),
    # 레시피
    ("시원한 커피 제조법", {"intent": "recipe"}),
    ("아아 어떻게 만들어", {"intent": "recipe"}),
    ("우유 들어간 음료 뭐 있어?", {"intent": "recipe"}),
    ("바닐라라떼 레시피", {"intent": "recipe"}),
    # 매뉴얼
    ("가게 문 닫을 때 뭐 해야 돼?", {"intent": "manual"}),
    ("손님이 화내면 어떻게 해?", {"intent": "manual"}),
    ("에스프레소 머신 청소 방법", {"intent": "manual"}),
    ("위생 관리 매뉴얼 보여줘", {"intent": "manual"}),
    # 화면 안내
    ("알바 교육 들었나 확인", {"intent": "screen"}),
    ("점검표 새로 만들고 싶어", {"intent": "screen"}),
    ("직원 월급 어디서 줘?", {"intent": "screen"}),
    ("리뷰 화면 어디야?", {"intent": "screen"}),
    ("공지사항 어디서 올려?", {"intent": "screen"}),
    # 범위 밖
    ("오늘 날씨 어때", {"intent": "unknown"}),
    ("점심 뭐 먹지", {"intent": "unknown"}),
]
FIELDS = ["intent", "shops", "region", "period", "sentiment"]


def _same(field, got, want):
    if field == "shops":
        return sorted(got or []) == sorted(want)
    return (got or "") == want


def main():
    p = L.provider()
    if p is None:
        raise SystemExit("LLM_PROVIDER를 ollama 또는 claude로 지정해 주세요.")
    rows, field_ok, field_n, times = [], {f: 0 for f in FIELDS}, {f: 0 for f in FIELDS}, []
    for q, want in CASES:
        t = time.time()
        try:
            got, err = L.understand(q)[0], ""
        except Exception as e:  # noqa: BLE001
            got, err = None, type(e).__name__
        times.append(time.time() - t)
        wrong = []
        for f, w in want.items():
            field_n[f] += 1
            if got and _same(f, got.get(f), w):
                field_ok[f] += 1
            else:
                wrong.append(f)
        rows.append((q, got, err, wrong, times[-1]))
        print(("✅" if not wrong else "❌"), q, "→", json.dumps(got, ensure_ascii=False) if got else err, f"({times[-1]:.1f}s)")

    all_ok = sum(1 for r in rows if not r[3])
    warm = times[1:] or times
    lines = [f"# AI 질문 이해 정확도 · {p.name} `{p.model}`", "",
             f"- 질문 {len(rows)}개 중 **모든 칸이 맞은 질문 {all_ok}개 ({all_ok / len(rows):.0%})**",
             f"- 응답 시간: 평균 {sum(warm) / len(warm):.1f}초 (첫 질문 {times[0]:.1f}초 = 모델 불러오기 포함)", "",
             "| 칸 | 맞음 | 정확도 |", "|---|---|---|"]
    lines += [f"| {f} | {field_ok[f]}/{field_n[f]} | {field_ok[f] / field_n[f]:.0%} |" for f in FIELDS if field_n[f]]
    lines += ["", "## 틀린 질문", "", "| 질문 | 틀린 칸 | AI 결과 |", "|---|---|---|"]
    lines += [f"| {q} | {', '.join(w)} | `{json.dumps(g, ensure_ascii=False) if g else e}` |" for q, g, e, w, _ in rows if w]
    out = Path("output") / f"llm_eval_{p.name}_{str(p.model).replace(':', '-').replace('/', '-')}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines[:12]) + f"\n\n→ {out}")


if __name__ == "__main__":
    main()
