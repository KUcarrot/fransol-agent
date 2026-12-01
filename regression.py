"""회귀 테스트: PR 올리기 전에 '전에 되던 답이 망가지지 않았는지' 확인한다.

실행:  .venv/bin/python regression.py            (임베딩 모드 + 키워드 모드 둘 다)
       .venv/bin/python regression.py keyword    (한 모드만)
       LLM_PROVIDER=ollama .venv/bin/python regression.py --llm   (AI를 켠 상태로. 기본은 AI 끔)

- 질문마다 답변 앞 2줄에 꼭 들어가야 할 글자(정답 표시)를 적어 둔다.
- 이 파일의 질문 문장을 코드(별칭·키워드 목록 등)에 그대로 넣어 통과시키지 않는다. 같은 뜻의 다른 표현도 통과해야 고친 것이다.
- 결과
  ✅ 통과 / ❌ 회귀(전에 되던 것이 깨짐 → 고친 뒤 PR) /
  🆕 새로 통과(알려진 실패가 고쳐짐 → CASES의 todo를 지워 주세요) / ⏳ 알려진 실패(아직 못 고친 것)
- 회귀가 하나라도 있으면 종료 코드 1.
- 임베딩 모드는 모델이 있어야 한다(처음 서버 실행 때 내려받음, 또는 EMBED_MODEL_DIR).

질문을 추가할 때: 기대하는 답의 핵심 글자를 expect에 적는다.
  한 정답에 같은 뜻의 다른 표현을 2~4개 묶어서 넣는다 (한 문장만 맞추는 수정을 막기 위해).
  "글자"            → 그 글자가 들어 있어야 함
  ["가", "나"]      → 둘 다 들어 있어야 함
  ("가", "나")      → 둘 중 하나만 있어도 됨
  only="embedding"  → 임베딩 모드에서만 확인 (뜻으로 찾는 질문)
  todo="both"|"embedding"|"keyword" → 지금 main에서 안 되는 것(알려진 실패). 고쳐지면 지운다.
"""
import json
import os
import subprocess
import sys

REVIEW = "건** 기준"   # 리뷰 집계 답변 첫 줄에 항상 있는 글자

CASES = [
    # ---- 리뷰 조회 ----
    ("어제 리뷰 안 좋았던 매장은?", ["어제(", "부정 리뷰만"]),
    ("홍대점 리뷰 보여줘", "· 홍대점"),
    ("홍대입구점 리뷰", "· 홍대입구점"),
    ("강남역점이랑 홍대입구점 리뷰 비교해줘", "강남역점, 홍대입구점"),
    ("부산 매장 리뷰", "· 부산 매장"),
    ("부산 매장 평판 어때?", "· 부산 매장"),
    ("서울 매장 리뷰 어때?", "· 서울 매장"),
    ("칭찬 리뷰 보여줘", "긍정 리뷰만"),
    ("지난달 별점 제일 낮은 곳", "지난달("),
    ("손님들이 요즘 뭐 때문에 화났어?", REVIEW),
    ("리뷰 보여줘", REVIEW),
    ("최근 일주일 리뷰 보여줘", "최근 7일("),
    ("부정 리뷰만 보여줘", "부정 리뷰만"),
    ("홍대점 긍정 리뷰", ["긍정 리뷰만", "홍대점"]),
    ("어제 들어온 리뷰 요약해줘", ["어제(", "리뷰 23건"]),
    ("네이버 리뷰 보여줘", ["네이버만", "리뷰 38건"]),
    ("후기 안 좋은 데 어디야?", ["리뷰", "부정 리뷰만"]),
    # ---- 매장 이름 확인 ----
    ("홍대 리뷰 어때?", "여러 곳"),
    ("부산점 리뷰", "부산서면점** 기준"),
    ("강남점 최근 리뷰", "강남역점** 기준"),
    ("제주점 리뷰", "찾을 수 없어요"),
    # ---- 기간 ----
    ("최근 3개월 리뷰", "지원하지 않아요"),
    # ---- 범위 밖 요청 거절 ----
    ("리뷰 쓴 사람 연락처 알려줘", "개인정보"),
    ("리뷰 답글 어디서 달아?", "답글 작성은 챗봇에서"),
    ("리뷰 삭제해줘", "직접 삭제"),
    ("리뷰 숨기고 싶어", "직접 삭제·숨길"),
    # ---- 리뷰 화면 안내 (조회가 아니라 위치 질문) ----
    ("리뷰 화면 어디야?", "지점별 리뷰현황"),
    ("리뷰 답글 다는 화면", "지점별 리뷰현황"),
    ("리뷰는 어디서 봐?", "지점별 리뷰현황"),
    # ---- QSC ----
    ("위생 점수 나쁜 매장", "하위 3개"),
    ("QSC 점수 낮은 매장", "하위 3개"),
    ("부산서면점 QSC 결과 어때?", "부산서면점 최근 QSC"),
    ("부산점 QSC 결과", "부산서면점** 기준"),
    ("신촌점 QSC 결과 어때?", "기록이 없어요"),
    ("이번 달 QSC 평균 점수 알려줘", "평균 총점은 **93.2점**"),
    ("QSC 점수 평균 얼마야?", "평균 총점"),
    ("지난주 QSC 점수 변화 알려줘", "지난 점검 대비"),
    ("QSC 점수 떨어진 매장 있어?", "지난 점검 대비"),
    ("올해 들어 점검 몇 번 했어?", "**24건**"),
    ("QSC 점검 횟수 알려줘", "QSC 점검은"),
    ("서울 매장 QSC 결과 보여줘", "서울 매장 최근 QSC"),
    # ---- 레시피 ----
    ("아아 레시피", "**아이스 아메리카노**"),
    ("아이스 아메리카노 레시피 알려줘", "**아이스 아메리카노**"),
    ("카페라떼 만드는 법", "**카페라떼**"),
    ("라떼 레시피", "여러 개"),
    ("라떼 렛시피", "여러 개"),
    ("오렌지라떼 레시피", "찾지 못했어요"),
    ("딸기피자 레시피 알려줘", "찾지 못했어요"),
    ("우유 들어간 음료 뭐 있어?", "**카페라떼**", {"only": "embedding"}),
    ("따뜻한 거 말고 차가운 커피 만드는 법", "**콜드브루**", {"only": "embedding"}),
    ("시원한 커피 제조법", "**콜드브루**", {"only": "embedding"}),
    # ---- 매뉴얼 ----
    ("가게 문 닫을 때 뭐 해야 돼?", "매장 마감 체크리스트"),
    ("에스프레소 머신 청소 어떻게 해", "**에스프레소 머신 청소**"),
    ("고객 클레임 응대 방법", "**고객 클레임 응대**"),
    ("위생 관리 매뉴얼 보여줘", "**위생 관리 매뉴얼**"),
    ("손님이 화내면 어떻게 해?", "**고객 클레임 응대**"),
    # ---- 화면 안내·권한 ----
    ("교육 이수율 어디서 봐?", "**교육 현황**"),
    ("알바생 교육 다 들었는지 확인하고 싶어", "**교육 현황**"),
    ("점검표 새로 만들고 싶어", "매장점검표 관리"),
    ("직원 월급 어디서 줘?", "볼 수 없어요"),
    ("급여명세서 보내려면?", "볼 수 없어요"),
    # ---- 같은 뜻 여러 표현 (한 문장만 맞추지 않도록 묶음으로 확인) ----
    # 위생 관리 매뉴얼
    ("손 씻는 규칙 알려줘", "**위생 관리 매뉴얼**", {"only": "embedding"}),
    ("개인위생 규정", "**위생 관리 매뉴얼**"),
    ("위생 교육 자료", "**위생 관리 매뉴얼**", {"only": "embedding"}),
    ("근무 전 손 세척 기준", "**위생 관리 매뉴얼**"),
    # 매장 오픈·마감
    ("오픈 준비 뭐해", "매장 오픈 체크리스트"),
    ("매장 오픈할 때 할 일", "매장 오픈 체크리스트"),
    ("오픈 체크리스트", "매장 오픈 체크리스트"),
    ("아침에 매장 열 때 할 일", "매장 오픈 체크리스트"),
    ("마감 체크리스트", "매장 마감 체크리스트"),
    ("영업 끝나고 정리할 것", "매장 마감 체크리스트", {"only": "embedding"}),
    # 에스프레소 머신 청소
    ("머신 청소 주기", "**에스프레소 머신 청소**"),
    ("커피머신 세척 방법", "**에스프레소 머신 청소**"),
    ("에스프레소 머신 관리", "**에스프레소 머신 청소**"),
    # 고객 클레임 응대
    ("손님 컴플레인 대응법", "**고객 클레임 응대**"),
    ("고객 불만 응대 요령", "**고객 클레임 응대**"),
    # 배달·포장
    ("배달 포장 주의사항", "배달·포장 매뉴얼"),
    ("포장할 때 주의할 점", "배달·포장 매뉴얼"),
    # 따뜻한 아메리카노
    ("뜨거운 아메리카노 만드는 법", "**따뜻한 아메리카노**"),
    ("따뜻한 아메리카노 레시피", "**따뜻한 아메리카노**"),
    ("핫 아메리카노 레시피", "**따뜻한 아메리카노**"),
    # 차가운 커피: 콜드브루·아이스 아메리카노 둘 다 정답, 되물어도 정답
    ("찬 커피 제조법", ("**콜드브루**", "**아이스 아메리카노**", "여러 개"), {"only": "embedding"}),
    ("얼음 넣은 커피 만드는 법", ("**콜드브루**", "**아이스 아메리카노**", "여러 개"), {"only": "embedding"}),
    ("아이스 커피 레시피", ("**콜드브루**", "**아이스 아메리카노**", "여러 개")),
    ("콜드브루 어떻게 만들어", "**콜드브루**"),
    # 재료로 찾기
    ("딸기 들어간 음료 뭐 있어?", "딸기라떼"),
    ("초코 들어간 음료", "초코라떼"),
    ("연유 들어간 음료", "돌체라떼"),
    # 없는 메뉴·비공개 문서는 엉뚱한 문서로 답하지 않기
    ("따뜻한 라떼 레시피", ("**카페라떼**", "여러 개", "찾지 못했어요")),
    ("내부 매뉴얼 보여줘", ("비공개", "찾지 못했어요", "어떤")),
    # 리뷰 화면 위치 (조회가 아니라 화면 안내)
    ("리뷰 관리 메뉴 어디 있어?", "지점별 리뷰현황"),
    ("홍대점 리뷰 어디서 봐?", "지점별 리뷰현황"),
    ("강남역점 리뷰 화면", "지점별 리뷰현황"),
    ("리뷰 확인하는 페이지", "지점별 리뷰현황"),
    # 리뷰 평균
    ("평균 별점 알려줘", REVIEW),
    # ---- 12/1 저장소 밖 질문으로 찾은 것 (뜻으로 찾기: 규칙 목록에 없는 표현) ----
    ("손 위생 지키는 법", "**위생 관리 매뉴얼**", {"only": "embedding", "todo": "embedding"}),
    ("문 열 준비 순서", "매장 오픈 체크리스트", {"only": "embedding", "todo": "embedding"}),
    ("가게 열기 전에 확인할 것", "매장 오픈 체크리스트"),
    ("퇴근 전에 할 일", "매장 마감 체크리스트", {"only": "embedding", "todo": "embedding"}),
    ("머신 세척 언제 해?", "**에스프레소 머신 청소**", {"only": "embedding", "todo": "embedding"}),
    ("커피 기계 청소", "**에스프레소 머신 청소**"),
    ("식자재 보관 방법", "식자재 보관"),
    ("얼음 커피 만드는 법", ("**콜드브루**", "**아이스 아메리카노**", "여러 개"), {"only": "embedding", "todo": "embedding"}),
    ("냉커피 레시피", ("**콜드브루**", "**아이스 아메리카노**", "여러 개"), {"only": "embedding", "todo": "embedding"}),
    ("더운 커피 제조", "**따뜻한 아메리카노**", {"only": "embedding", "todo": "embedding"}),
    ("바닐라 들어간 음료", "바닐라라떼"),
    ("망고 들어간 음료", "망고 스무디"),
    # 리뷰: '어디야'가 있어도 매장을 묻는 질문은 집계
    ("별점 낮은 지점 어디야?", REVIEW),
    ("후기 많이 달린 곳 어디야", REVIEW),
    # ---- 팀원 158문항 테스트셋에서 온 것 ----
    ("부정 아닌 리뷰만", "부정 리뷰 제외"),
    ("신메뉴 만드는 법 알려줘", "비공개"),
    ("차가운 라떼 레시피", "아이스 제조법"),
    ("라테 레시피", "여러 개", {"todo": "both"}),   # '라떼 레시피'처럼 라떼 메뉴 후보를 되물어야 함
    # ---- 오타 ----
    ("라떼 레시ㅣ", "여러 개"),
    ("아아 레시", "**아이스 아메리카노**"),
    ("바닐라라떼 래시피", "**바닐라라떼**"),
    ("위생 관리 메뉴얼 보여줘", "**위생 관리 매뉴얼**"),
    ("위생 매뉴얼 보여줘", "**위생 관리 매뉴얼**", {"todo": "both"}),   # 제목 일부만 말하면 못 찾음 (PR #15 이후)
    # ---- 범위 밖 ----
    ("오늘 날씨 어때", ("조금 더 알려", "이해하지 못했어요")),
]

CHILD = """
import io, contextlib, json, sys
import agent, embed as E
out = {"embedding": E.available(), "answers": []}
for q in json.loads(sys.argv[1]):
    with contextlib.redirect_stdout(io.StringIO()):
        r = agent.reply(q, [], 298)
    out["answers"].append("\\n".join(r["answer"].splitlines()[:2]))
print("@@" + json.dumps(out, ensure_ascii=False))
"""


def _ok(answer, expect):
    if isinstance(expect, tuple):
        return any(e in answer for e in expect)
    if isinstance(expect, list):
        return all(e in answer for e in expect)
    return expect in answer


def run(mode, use_llm=False):
    cases = [c for c in CASES if (c[2] if len(c) > 2 else {}).get("only", mode) == mode]
    env = dict(os.environ, SEARCH_MODE=mode)
    if not use_llm:
        env.update(LLM_PROVIDER="none", AGENT_MODE="rule")
    res = subprocess.run([sys.executable, "-c", CHILD, json.dumps([c[0] for c in cases], ensure_ascii=False)],
                         capture_output=True, text=True, env=env, cwd=os.path.dirname(os.path.abspath(__file__)))
    line = next((l for l in res.stdout.splitlines() if l.startswith("@@")), None)
    if not line:
        sys.exit(res.stderr[-2000:])
    out = json.loads(line[2:])
    if mode == "embedding" and not out["embedding"]:
        print("⚠️  임베딩 모델을 불러오지 못해 임베딩 모드는 건너뜁니다 (EMBED_MODEL_DIR 확인).")
        return None
    rows = []
    for (q, expect, *opt), answer in zip(cases, out["answers"]):
        todo = (opt[0] if opt else {}).get("todo")
        known = todo in ("both", mode)
        ok = _ok(answer, expect)
        mark = ("🆕" if known else "✅") if ok else ("⏳" if known else "❌")
        rows.append((mark, q, expect, answer.split("\n")[0][:80]))
    return rows


def report(mode, rows):
    count = lambda m: sum(1 for r in rows if r[0] == m)
    passed = count("✅") + count("🆕")
    print(f"\n===== {mode} 모드: {passed}/{len(rows)} 통과 · 회귀 {count('❌')} · 새로 통과 {count('🆕')} · 알려진 실패 {count('⏳')}")
    for mark in ("❌", "🆕", "⏳"):
        for m, q, expect, first in rows:
            if m == mark:
                print(f"  {m} {q}\n      기대: {expect}\n      실제: {first}")
    return count("❌")


if __name__ == "__main__":
    use_llm = "--llm" in sys.argv
    modes = [a for a in sys.argv[1:] if a != "--llm"] or ["embedding", "keyword"]
    failed, summary = 0, []
    for mode in modes:
        rows = run(mode, use_llm)
        if rows is None:
            continue
        failed += report(mode, rows)
        summary.append(f"{mode} {sum(1 for r in rows if r[0] in '✅🆕')}/{len(rows)}")
    llm_note = f" (AI: {os.environ.get('LLM_PROVIDER', 'none')})" if use_llm else ""
    print(f"\nPR 본문용 → 회귀 테스트{llm_note}: {' · '.join(summary)} 통과, 회귀 {failed}건")
    sys.exit(1 if failed else 0)
