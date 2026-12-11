"""키워드 검색 vs 임베딩 검색 비교.

실행:  .venv/bin/python compare.py
같은 질문을 두 방식으로 돌려 첫 줄(무엇을 찾았는지)을 나란히 보여 준다.
"""
import json
import os
import subprocess
import sys

QUESTIONS = [
    "라떼 렛시피",
    "아아 레시피",
    "어제 리뷰 안 좋았던 매장은?",
    "손님들이 요즘 뭐 때문에 화났어?",
    "부산 매장 평판 어때?",
    "홍대점 장사 잘 돼?",
    "직원 월급 어디서 줘?",
    "우유 들어간 음료 뭐 있어?",
    "따뜻한 거 말고 차가운 커피 만드는 법",
    "지난달 별점 제일 낮은 곳",
    "위생 점수 꼴찌 매장",
    "가게 문 닫을 때 뭐 해야 돼?",
    "알바생 교육 다 들었는지 확인하고 싶어",
    "점검표 새로 만들고 싶어",
]


def run(mode):
    code = (
        "import json,sys,agent\n"
        "out=[]\n"
        "for q in json.loads(sys.argv[1]):\n"
        "    r=agent.reply(q,[],298)\n"
        "    out.append({'first':r['answer'].split(chr(10))[0][:70],'intent':r.get('intent','')})\n"
        "print(json.dumps(out,ensure_ascii=False))\n"
    )
    env = dict(
        os.environ, SEARCH_MODE=mode, INTENT_PROVIDER="none", LLM_PROVIDER="none",
        PYTHONIOENCODING="utf-8",
    )
    res = subprocess.run([sys.executable, "-c", code, json.dumps(QUESTIONS, ensure_ascii=False)],
                         capture_output=True, encoding="utf-8", env=env,
                         cwd=os.path.dirname(os.path.abspath(__file__)))
    lines = [l for l in res.stdout.splitlines() if l.startswith("[")]
    if not lines:
        sys.exit(res.stderr)
    return json.loads(lines[-1])


if __name__ == "__main__":
    kw, em = run("keyword"), run("embedding")
    for q, a, b in zip(QUESTIONS, kw, em):
        print(f"Q. {q}")
        print(f"   키워드: {a['first']}")
        print(f"   임베딩: {b['first']}   [{b['intent']}]")
        print()
