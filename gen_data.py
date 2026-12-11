"""프랜솔 데모의 가상 JSON 데이터와 선택 사항인 엑셀 파일을 생성한다."""

import json
from datetime import date, timedelta
from pathlib import Path
from random import Random

from config import DATA_DIR, DEMO_TODAY as TODAY, OUTPUT_DIR

SHOPS = ["강남역점", "홍대입구점", "잠실새내점", "성수점", "판교점", "수원역점",
         "부산서면점", "대구동성로점", "인천송도점", "광주충장로점", "대전둔산점", "일산라페스타점"]
BAD_YESTERDAY = {"홍대입구점": "대기", "부산서면점": "위생"}   # 어제 리뷰 폭탄
LOW_QSC = {"부산서면점": "C", "수원역점": "S"}                # QSC 약점


def _shops() -> list[dict]:
    # 데모용 지역이다. 기존 매장과 신규 리뷰 전용 매장을 가상으로 구성한다.
    regions = ["서울", "서울", "서울", "서울", "경기", "경기", "부산", "대구", "인천", "광주", "대전", "경기"]
    shops = [
        {"id": i + 1, "name": name, "type": "직영점" if i < 2 else "가맹점", "region": region}
        for i, (name, region) in enumerate(zip(SHOPS, regions))
    ]
    shops.extend([
        {"id": 101, "name": "홍대점", "type": "가맹점", "region": "서울"},
        {"id": 102, "name": "신촌점", "type": "가맹점", "region": "서울"},
    ])
    return shops


def _recipes(random: Random) -> list[dict]:
    definitions = [
        ("아이스 아메리카노", "음료", "커피", ["아아", "아이스아메", "아메리카노 아이스", "아이스 아메리가노", "ice americano"],
         ["에스프레소 2샷(40ml)", "정수 220ml", "얼음 12oz 컵 가득"],
         ["컵에 얼음을 가득 채운다", "정수 220ml를 붓는다", "에스프레소 2샷을 추출해 위에 붓는다", "뚜껑·빨대 세팅 후 제공"]),
        ("따뜻한 아메리카노", "음료", "커피", ["뜨아", "핫 아메리카노", "따뜻한 아메", "아메리카노 HOT"],
         ["에스프레소 2샷", "뜨거운 물 260ml"], ["머그에 뜨거운 물 260ml", "에스프레소 2샷 추출 후 붓기"]),
        ("카페라떼", "음료", "커피", ["라떼", "카라", "라테"],
         ["에스프레소 2샷", "우유 220ml"], ["우유 스티밍(65℃)", "에스프레소 추출", "우유를 부어 마무리"]),
        ("바닐라라떼", "음료", "커피", ["바라", "바닐라 라떼", "바닐라 라테"],
         ["에스프레소 2샷", "바닐라 시럽 20ml", "우유 200ml"], ["컵에 시럽", "에스프레소 추출 후 섞기", "스티밍 우유 붓기"]),
        ("카라멜 마키아토", "음료", "커피", ["카라멜", "카마", "캬라멜"],
         ["바닐라 시럽 15ml", "우유 200ml", "에스프레소 2샷", "카라멜 드리즐"], ["시럽+우유 스티밍", "에스프레소를 위에 부어 층 만들기", "카라멜 드리즐 격자 모양"]),
        ("콜드브루", "음료", "커피", ["콜브", "더치"],
         ["콜드브루 원액 80ml", "정수 160ml", "얼음"], ["얼음 가득", "원액 80ml", "정수 160ml"]),
        ("돌체라떼", "음료", "커피", ["돌체"],
         ["에스프레소 2샷", "연유 25ml", "우유 200ml"], ["연유+에스프레소 섞기", "우유 붓기"]),
        ("녹차라떼", "음료", "논커피", ["그린티라떼", "말차라떼"],
         ["녹차 파우더 20g", "뜨거운 물 30ml", "우유 220ml"], ["파우더를 물에 개기", "우유 스티밍 후 붓기"]),
        ("초코라떼", "음료", "논커피", ["핫초코", "초코"],
         ["초코 소스 30ml", "우유 220ml", "휘핑(선택)"], ["소스+우유 스티밍", "휘핑 올리기"]),
        ("딸기라떼", "음료", "논커피", ["딸라", "생딸기라떼", "스트로베리라떼"],
         ["딸기청 60g", "우유 200ml", "얼음"], ["컵 바닥에 딸기청", "얼음", "우유를 천천히 부어 층 만들기"]),
        ("자몽에이드", "음료", "에이드", ["자몽"], ["자몽청 60g", "탄산수 200ml", "얼음"], ["청+얼음", "탄산수 붓고 가볍게 젓기"]),
        ("레몬에이드", "음료", "에이드", ["레몬"], ["레몬청 60g", "탄산수 200ml", "얼음", "레몬 슬라이스"], ["청+얼음", "탄산수", "슬라이스 가니시"]),
        ("청포도에이드", "음료", "에이드", ["청포도"], ["청포도청 60g", "탄산수 200ml", "얼음"], ["청+얼음", "탄산수"]),
        ("캐모마일 티", "음료", "티", ["캐모마일", "허브티"], ["캐모마일 티백 1개", "뜨거운 물 300ml"], ["90℃ 물에 3분 우리기"]),
        ("얼그레이 티", "음료", "티", ["얼그레이"], ["얼그레이 티백 1개", "뜨거운 물 300ml"], ["95℃ 물에 3분"]),
        ("요거트 스무디", "음료", "스무디", ["요거트", "플레인 스무디"], ["요거트 파우더 40g", "우유 100ml", "얼음 200g"], ["블렌더 40초"]),
        ("망고 스무디", "음료", "스무디", ["망고"], ["망고 퓨레 80g", "우유 80ml", "얼음 200g"], ["블렌더 40초"]),
        ("크로플", "디저트", "베이커리", ["크로와상 와플"], ["생지 1개", "메이플 시럽", "슈가파우더"], ["와플기 180℃ 3분", "시럽·파우더 토핑"]),
        ("치즈케이크", "디저트", "케이크", ["뉴욕치즈"], ["완제품 1조각"], ["해동 2시간 후 접시 세팅"]),
        ("티라미수", "디저트", "케이크", ["티라미슈"], ["완제품 1조각", "코코아 파우더"], ["접시 세팅 후 코코아 뿌리기"]),
        ("소금빵", "디저트", "베이커리", ["시오빵"], ["냉동 생지 1개"], ["오븐 190℃ 12분"]),
        ("에그타르트", "디저트", "베이커리", ["타르트"], ["냉동 타르트 1개"], ["오븐 200℃ 10분"]),
        ("뱅쇼 (출시 예정)", "음료", "시즌", ["뱅쇼", "겨울 신메뉴"], ["뱅쇼 베이스 120ml", "오렌지 슬라이스"], ["베이스 데우기 70℃", "슬라이스 가니시"]),
    ]
    PRIVATE_RECIPES = {"뱅쇼 (출시 예정)"}  # 비공개: 챗봇 답변에서 빠져야 함
    recipes = []
    for i, (name, c1, c2, aliases, ings, steps) in enumerate(definitions):
        recipes.append({"id": i + 1, "category1": c1, "category2": c2, "title": name,
                        "label": "신메뉴" if name in PRIVATE_RECIPES else random.choice(["", "", "시즌", "베스트"]),
                        "has_image": True, "has_pdf": random.random() < 0.3, "has_video": random.random() < 0.2,
                        "has_link": False, "is_public": name not in PRIVATE_RECIPES,
                        "created_at": str(TODAY - timedelta(days=random.randint(3, 200))),
                        # 아래는 챗봇용 (프랜솔 화면에는 없음: 본문은 이미지·PDF라 글자 추출이 필요)
                        "aliases": aliases, "ingredients": ings, "steps": steps})
    return recipes


def _manuals(random: Random) -> list[dict]:
    definitions = [
        ("매장 오픈 체크리스트", "운영", "오픈·마감", ["전등·간판 점등", "에스프레소 머신 예열 30분", "냉장·냉동고 온도 기록(냉장 0~5℃, 냉동 -18℃ 이하)", "소비기한 지난 원재료 폐기", "POS 시재 확인"]),
        ("매장 마감 체크리스트", "운영", "오픈·마감", ["가게 문 닫기 전 할 일", "머신 백플러싱", "스팀 노즐 세척", "바닥 청소·쓰레기 배출", "냉장고 온도 기록", "POS 마감·시재 정산"]),
        ("위생 관리 매뉴얼", "위생", "개인위생", ["근무 전 손 세척 30초", "위생모·앞치마 착용", "행주는 용도별 색 구분(빨강=테이블, 파랑=바)", "도마·칼 사용 후 열탕 소독", "주 1회 제빙기 내부 세척"]),
        ("식자재 보관·소비기한 관리", "위생", "식자재", ["선입선출(FIFO) 라벨 부착", "개봉일·소비기한 표기", "우유는 개봉 후 48시간 내 사용", "냉장 원재료 바닥 직적재 금지"]),
        ("에스프레소 머신 청소", "장비", "머신", ["매일 마감 시 블라인드 필터 백플러싱", "주 1회 약품 세척", "그라인더 버 월 1회 청소"]),
        ("고객 클레임 응대", "서비스", "응대", ["먼저 사과하고 경청", "음료 문제는 즉시 재제조", "환불은 점장 승인", "응대 내용 업무일지 기록"]),
        ("리뷰 응대 가이드", "서비스", "리뷰", ["부정 리뷰는 24시간 내 답글", "변명 대신 사과+개선 조치 안내", "개인정보·영수증 정보 노출 금지", "반복 이슈는 본사 SV에 공유"]),
        ("신규 직원 교육 가이드", "교육", "신입", ["1일차: 위생·안전 교육", "2일차: 음료 기본 레시피 10종", "3일차: POS·주문 응대", "프랜솔 앱 동영상 교육 이수 확인"]),
        ("배달·포장 매뉴얼", "운영", "배달·포장", ["음료는 실링 후 캐리어 고정", "뜨거운 음료 별도 포장", "주문서 부착·누락 품목 더블체크", "피크 시간 대기 안내 문구 사용"]),
        ("화재·안전 매뉴얼", "안전", "안전", ["소화기 위치 숙지", "전기 콘센트 문어발 금지", "가스 밸브 마감 시 잠금", "화재 시 119 신고 후 고객 대피 우선"]),
        ("2027 가맹점 원가 정책 (내부)", "운영", "정책", ["원두 공급가 인상안 검토 중", "가맹점 공지 전 외부 공유 금지"]),
    ]
    MANUAL_ALIASES = {
        "매장 오픈 체크리스트": ["문 열 때", "오픈 준비", "영업 시작", "오픈 체크리스트"],
        "매장 마감 체크리스트": ["문 닫을 때", "닫기 전", "영업 종료", "가게 닫기", "마감 체크리스트", "마감 청소", "가게 문 닫을 때", "가게 닫기 전에"],
        "위생 관리 매뉴얼": ["위생 점검", "매장 청결", "위생 관리"],
        "에스프레소 머신 청소": ["커피 기계 청소", "커피기계", "머신 세척", "머신 관리", "커피 기계 세척"],
        "고객 클레임 응대": ["컴플레인", "손님 화내", "손님 불만", "불만 응대", "항의", "컴플레인 응대", "손님이 화내면"],
        "배달·포장 매뉴얼": ["배달 관리", "포장 관리"],
    }
    MANUAL_SEARCH_DESCRIPTIONS = {
        "매장 오픈 체크리스트": "개점 준비와 영업 시작 직전에 확인할 매장 업무 · 오전 영업 전 점검과 준비 절차",
        "위생 관리 매뉴얼": "직원 개인 위생과 손 청결을 유지하기 위한 손 씻기 기준",
        "에스프레소 머신 청소": "커피 장비와 에스프레소 머신의 세척 시점 및 청소 주기",
        "매장 마감 체크리스트": "근무 종료 후 확인하는 퇴근 체크리스트 · 마지막 근무자가 퇴점하기 전에 마쳐야 하는 매장 정리와 점검 · 영업을 마친 후 수행하는 점포 정리와 마감 업무",
    }
    PRIVATE_MANUALS = {"2027 가맹점 원가 정책 (내부)"}  # 비공개
    manuals = [{"id": i + 1, "category1": c1, "category2": c2, "title": t,
                "label": "필수" if c1 in ("위생", "안전") else random.choice(["", "", "신규"]),
                "has_image": random.random() < 0.5, "has_pdf": True, "has_video": random.random() < 0.3,
                "has_link": random.random() < 0.1, "is_public": t not in PRIVATE_MANUALS,
                "created_at": str(TODAY - timedelta(days=random.randint(5, 120))),
                "body": b, "aliases": MANUAL_ALIASES.get(t, [])}  # body는 챗봇용 (PDF에서 뽑은 글자라고 가정)
               for i, (t, c1, c2, b) in enumerate(definitions)]
    for manual in manuals:
        if description := MANUAL_SEARCH_DESCRIPTIONS.get(manual["title"]):
            manual["search_description"] = description
    return manuals


def _reviews(random: Random) -> list[dict]:
    POS = {"맛": (["커피가 진하고 맛있어요", "라떼가 고소해요", "디저트까지 맛있네요"], ["맛있어요", "커피가 진해요"]),
           "서비스": (["직원분들이 정말 친절해요", "응대가 친절했어요"], ["친절해요"]),
           "분위기": (["매장이 깔끔하고 분위기 좋아요", "자리가 넓어서 좋아요"], ["매장이 청결해요", "인테리어가 멋져요"])}
    NEG = {"대기": (["주문하고 20분 넘게 기다렸어요", "사람 많은데 직원이 너무 적어요", "음료가 너무 늦게 나와요"], ["대기가 길어요"]),
           "위생": (["테이블이 끈적거렸어요", "컵에 이물질이 있었어요", "화장실이 너무 더러웠어요"], ["청결하지 않아요"]),
           "맛": (["아메리카노가 너무 싱거워요", "라떼가 미지근했어요"], ["맛이 아쉬워요"]),
           "서비스": (["직원이 불친절했어요", "주문 실수했는데 사과도 없네요"], ["불친절해요"]),
           "포장": (["배달 왔는데 음료가 다 샜어요", "포장이 엉망이었어요"], ["포장이 아쉬워요"])}
    WORDS = {"대기": ["대기", "직원 부족"], "위생": ["청결", "화장실", "이물질"], "맛": ["맛", "온도"],
             "서비스": ["직원", "응대"], "포장": ["포장", "배달"], "분위기": ["분위기", "좌석"]}
    reviews, rid = [], 0
    for d in range(30, 0, -1):
        day = TODAY - timedelta(days=d)
        for s in SHOPS:
            n = random.randint(1, 3)
            bad_topic = BAD_YESTERDAY.get(s) if d == 1 else None
            if bad_topic:
                n = 7
            for _ in range(n):
                rid += 1
                if bad_topic and random.random() < 0.85:
                    rating, cat = random.choice([1, 1, 2]), bad_topic
                    texts, sel = NEG[cat]
                elif random.random() < 0.18:
                    cat = random.choice(list(NEG)); texts, sel = NEG[cat]
                    rating = random.choice([1, 2, 3])
                else:
                    cat = random.choice(list(POS)); texts, sel = POS[cat]
                    rating = random.choice([4, 5, 5])
                sentiment = "부정" if rating <= 2 else ("중립" if rating == 3 else "긍정")
                ai = {"부정": random.randint(5, 35), "중립": random.randint(40, 60), "긍정": random.randint(70, 98)}[sentiment]
                replied = random.random() < (0.4 if sentiment == "부정" else 0.6)
                platform = random.choice(["네이버", "네이버", "카카오맵", "구글"])
                reviews.append({
                    "id": rid,
                    "visited_at": f"{day} {random.randint(8, 21):02d}:{random.choice(['00', '10', '20', '30', '40', '50'])}",
                    "shop": s, "platform": platform, "sentiment": sentiment, "ai_score": ai, "rating": rating,
                    "category": cat,
                    "selected_keywords": random.sample(sel, 1) if platform == "네이버" else [],
                    "review_keywords": random.sample(WORDS[cat], min(2, len(WORDS[cat]))),
                    "text": random.choice(texts),
                    "has_reply": replied,
                    "reply_text": ("불편을 드려 죄송합니다. 바로 개선하겠습니다." if sentiment == "부정" else "방문해 주셔서 감사합니다!") if replied else "",
                    "order_type": random.choice(["매장", "매장", "포장", "배달"]),
                    "visit_count": random.choice([1, 1, 2, 3]),
                    "purpose": random.choice(["휴식", "식사", "업무·공부", "데이트", ""]),
                    "companion": random.choice(["혼자", "친구", "연인", "가족", ""]),
                    "wait": ("10~30분" if cat == "대기" and sentiment == "부정" else random.choice(["바로 입장", "10분 이내", ""])),
                    "auth_method": random.choice(["영수증", "결제내역", ""]) if platform == "네이버" else "",
                    "reactions": random.randint(0, 5),
                    "language": "한국어",
                    "date": str(day),  # 기간 필터용 (visited_at의 날짜)
                })
    return reviews


def _qsc(random: Random) -> list[dict]:
    ITEMS = {"Q": ["레시피 준수(계량)", "음료 온도", "원재료 소비기한 표기"],
             "S": ["인사·응대", "주문 정확도", "대기 시간 관리"],
             "C": ["바 청결", "테이블·바닥 청결", "화장실 청결", "냉장고 정리"]}
    qsc = []
    for month_day in (date(2026, 10, 15), date(2026, 11, 14)):
        for s in SHOPS:
            items = []
            for cat, names in ITEMS.items():
                for it in names:
                    weak = LOW_QSC.get(s) == cat
                    score = random.choice([2, 3, 3]) if weak else random.choice([4, 5, 5, 5])
                    note = ""
                    if score <= 3:
                        note = {"C": "청소 기록 누락, 오염 확인", "S": "피크 시간 응대 지연", "Q": "계량 미준수"}[cat]
                    items.append({"category": cat, "item": it, "score": score, "max": 5, "note": note})
            cat_score = {c: round(sum(i["score"] for i in items if i["category"] == c) /
                                  sum(i["max"] for i in items if i["category"] == c) * 100) for c in ITEMS}
            total = round(sum(i["score"] for i in items) / sum(i["max"] for i in items) * 100)
            qsc.append({"shop": s, "date": str(month_day + timedelta(days=random.randint(-3, 3))),
                        "inspector": random.choice(["SV 김OO", "SV 이OO", "SV 박OO"]),
                        "total": total, "by_category": cat_score, "items": items,
                        "improved": total >= 80 or random.random() < 0.4})
    return qsc


def _yn(value: bool) -> str:
    return "Y" if value else "N"


def _write_excel(datasets: dict[str, list[dict]], output_dir: Path) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
    except ImportError:
        print("엑셀 생략 (pip install openpyxl)")
        return

    file_columns = [("이미지 등록 여부", lambda r: _yn(r["has_image"])), ("PDF 등록 여부", lambda r: _yn(r["has_pdf"])),
                 ("동영상 등록 여부", lambda r: _yn(r["has_video"])), ("외부링크 등록 여부", lambda r: _yn(r["has_link"])),
                 ("공개 여부", lambda r: "공개" if r["is_public"] else "비공개"), ("등록일자", lambda r: r["created_at"])]
    sheets = {
        "레시피": (datasets["recipes"], [("번호", "id"), ("대분류", "category1"), ("중분류", "category2"), ("제목", "title"), ("라벨", "label"),
                          *file_columns, ("별칭(챗봇용)", lambda r: ", ".join(r["aliases"])),
                          ("본문(챗봇용)", lambda r: "재료: " + ", ".join(r["ingredients"]) + " / " + " → ".join(r["steps"]))]),
        "매뉴얼": (datasets["manuals"], [("번호", "id"), ("대분류", "category1"), ("중분류", "category2"), ("제목", "title"), ("라벨", "label"),
                          *file_columns, ("본문(챗봇용)", lambda r: " / ".join(r["body"]))]),
        "리뷰": (datasets["reviews"], [("방문 일시", "visited_at"), ("매장", "shop"), ("플랫폼", "platform"), ("감정", "sentiment"),
                         ("AI 스코어", "ai_score"), ("별점", "rating"), ("리뷰 카테고리", "category"),
                         ("선택 키워드", lambda r: ", ".join(r["selected_keywords"])), ("리뷰 키워드", lambda r: ", ".join(r["review_keywords"])),
                         ("리뷰 원문", "text"), ("답글", lambda r: _yn(r["has_reply"])), ("답글 원문", "reply_text"),
                         ("주문 방식", "order_type"), ("방문 횟수", "visit_count"), ("방문 목적", "purpose"), ("동반", "companion"),
                         ("대기", "wait"), ("인증방법", "auth_method"), ("반응수", "reactions"), ("원문 언어", "language")]),
        "QSC": ([dict(q, **i) for q in datasets["qsc"] for i in q["items"]],
                [("매장", "shop"), ("점검일", "date"), ("심사원", "inspector"), ("영역", "category"), ("점검항목", "item"),
                 ("점수", "score"), ("배점", "max"), ("관찰사항", "note"), ("총점", "total"),
                 ("개선 여부", lambda r: "완료" if r["improved"] else "미완료")]),
    }
    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, (rows, columns) in sheets.items():
        sheet = workbook.create_sheet(title)
        sheet.append([heading for heading, _ in columns])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="DDE7FF")
        for row in rows:
            sheet.append([field(row) if callable(field) else row[field] for _, field in columns])
        sheet.freeze_panes = "A2"

    output_dir.mkdir(parents=True, exist_ok=True)
    workbook.save(output_dir / "더미데이터.xlsx")
    print(f"엑셀: {output_dir.name}/더미데이터.xlsx")


def main(data_dir: Path = DATA_DIR, output_dir: Path = OUTPUT_DIR) -> None:
    """고정 시드로 가상 데이터를 만든 뒤 지정한 경로에 기록한다."""
    random = Random(82)
    datasets = {
        "shops": _shops(),
        "recipes": _recipes(random),
        "manuals": _manuals(random),
        "reviews": _reviews(random),
        "qsc": _qsc(random),
    }
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in datasets.items():
        (data_dir / f"{name}.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(f"{name}: {len(rows)}")
    _write_excel(datasets, output_dir)


if __name__ == "__main__":
    main()
