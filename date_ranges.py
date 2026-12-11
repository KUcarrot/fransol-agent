"""데모 기준일에 맞춰 프랜솔 질문의 조회 기간을 해석한다."""

import re
from datetime import date, timedelta

from config import DEMO_TODAY as TODAY
from normalize import compact_text


def resolve_date_range(text: str | None) -> tuple[date, date, str]:
    """질문의 기간 표현을 시작일, 종료일, 표시 이름으로 변환한다."""
    t = compact_text(text or "")
    special = _special_range(t)   # '지난주말'·'이번주말'은 '지난주'·'이번주'보다 먼저 본다
    if special:
        return special
    if "그제" in t or "그저께" in t:
        day = TODAY - timedelta(days=2)
        return day, day, "그제"
    if "어제" in t:
        day = TODAY - timedelta(days=1)
        return day, day, "어제"
    if "오늘" in t:
        return TODAY, TODAY, "오늘"
    if "지난주" in t or "저번주" in t:
        start = TODAY - timedelta(days=TODAY.weekday() + 7)
        return start, start + timedelta(days=6), "지난주"
    if "이번주" in t:
        return TODAY - timedelta(days=TODAY.weekday()), TODAY, "이번 주"
    if "지난달" in t or "저번달" in t:
        end = TODAY.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end, f"지난달({end.month}월)"
    if "이번달" in t:
        return TODAY.replace(day=1), TODAY, f"이번 달({TODAY.month}월)"
    # '최근 N일' = 오늘을 포함해 N일 (시작일·종료일 모두 포함이라 시작은 오늘 - (N-1)일)
    if "한달" in t or "30일" in t:
        return TODAY - timedelta(days=29), TODAY, "최근 30일"
    m = _RECENT_DAYS.search(t)
    if m and 1 <= int(m.group(1)) <= 366:
        days = int(m.group(1))
        return TODAY - timedelta(days=days - 1), TODAY, f"최근 {days}일"
    months = _month_range(t)
    if months:
        return months
    return TODAY - timedelta(days=6), TODAY, "최근 7일"   # '최근 일주일'·기간 언급 없음


# 월 단위 검색은 날짜, 주차, 월초·월말 등 세부 기간 표현과 구분한다.
_MONTH_RANGE = re.compile(r"(\d{1,2})월?(?:~|-|부터)(\d{1,2})월(?:까지)?")
_MONTH_ONE = re.compile(r"(?<!\d)(\d{1,2})월(?!(?:제)?\d|마지막|첫|둘째|셋째|넷째|다섯째|말|초|중순)")


def _month_start(month: int) -> date:
    year = TODAY.year if month <= TODAY.month else TODAY.year - 1
    return date(year, month, 1)


def _month_end(month: int) -> date:
    start = _month_start(month)
    nxt = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return min(nxt - timedelta(days=1), TODAY)


_MONTH_DAY = re.compile(r"(?<!\d)(\d{1,2})월(\d{1,2})일")
_MONTH_LAST = re.compile(r"(?<!\d)(\d{1,2})월(?:의)?(?:마지막날|마지막일|말일)")
_MONTH_FIRST = re.compile(r"(?<!\d)(\d{1,2})월(?:의)?(?:첫날|첫째날)")
_MONTH_WEEK = re.compile(r"(?<!\d)(\d{1,2})월(?:의)?(?:제)?(\d|첫|둘|셋|넷|다섯|마지막)(?:주차|째주|번째주|째주차|주)(?!년)")
_WEEK_ORDINAL = {"첫": 1, "둘": 2, "셋": 3, "넷": 4, "다섯": 5}
_RECENT_DAYS = re.compile(r"(?:최근|지난)(\d{1,3})일(?!차)")
_RECENT_WEEKS = re.compile(r"(?:최근|지난)(\d{1,2})주(?!차|째)")
_RECENT_YEARS = re.compile(r"최근(?:(\d)|일|한)년")
# 공휴일 연휴 (더미 데이터 연도 기준)
HOLIDAYS = {"추석": (date(2026, 9, 24), date(2026, 9, 26)), "설날": (date(2026, 2, 16), date(2026, 2, 18)),
            "설연휴": (date(2026, 2, 16), date(2026, 2, 18))}


def _special_range(t: str) -> tuple[date, date, str] | None:
    """주말·연휴·'N월 마지막 날'·'N월 첫날'·'N월 N주차'·'최근 N주'·'최근 1년'."""
    if "주말" in t:
        last_sunday = TODAY - timedelta(days=(TODAY.weekday() + 1) % 7)
        if "지난주말" in t or "저번주말" in t:
            last_sunday = TODAY - timedelta(days=TODAY.weekday() + 1)
        start = last_sunday - timedelta(days=1)
        label = "지난 주말" if "지난주말" in t or "저번주말" in t else "주말"
        return start, last_sunday, label
    for name, (start, end) in HOLIDAYS.items():
        if name in t:
            return start, min(end, TODAY), f"{name.replace('연휴', '')} 연휴"
    m = _MONTH_LAST.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        start = _month_start(int(m.group(1)))
        nxt = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        day = nxt - timedelta(days=1)
        return day, day, f"{day.month}월 마지막 날"
    m = _MONTH_FIRST.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        day = _month_start(int(m.group(1)))
        return day, day, f"{day.month}월 첫날"
    m = _MONTH_WEEK.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        first = _month_start(int(m.group(1)))   # 1주차 = 1일이 들어 있는 주 (월~일), 달 안으로 자름
        last_day = date(first.year + (first.month == 12), first.month % 12 + 1, 1) - timedelta(days=1)
        if m.group(2) == "마지막":
            start = max(last_day - timedelta(days=last_day.weekday()), first)
            return start, min(last_day, TODAY), f"{first.month}월 마지막 주"
        week = _WEEK_ORDINAL.get(m.group(2)) or int(m.group(2))
        start = max(first - timedelta(days=first.weekday()) + timedelta(weeks=week - 1), first)
        end = min(start + timedelta(days=6 - start.weekday()), _month_end(first.month))
        if 1 <= week <= 6 and start.month == first.month and start <= end:
            return start, end, f"{first.month}월 {week}주차"
    m = _RECENT_WEEKS.search(t)
    if m and 1 <= int(m.group(1)) <= 52:
        weeks = int(m.group(1))
        return TODAY - timedelta(days=7 * weeks - 1), TODAY, f"최근 {weeks}주"
    m = _RECENT_YEARS.search(t)
    if m:
        years = int(m.group(1) or 1)
        return TODAY - timedelta(days=365 * years - 1), TODAY, f"최근 {years}년"
    return None


def _month_range(t: str) -> tuple[date, date, str] | None:
    m = _MONTH_DAY.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        try:
            day = _month_start(int(m.group(1))).replace(day=int(m.group(2)))
            return day, day, f"{day.month}월 {day.day}일"
        except ValueError:
            pass
    m = _MONTH_RANGE.search(t)
    if m and 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 12:
        a, b = int(m.group(1)), int(m.group(2))
        return _month_start(a), _month_end(b), f"{a}~{b}월"
    m = _MONTH_ONE.search(t)
    if m and 1 <= int(m.group(1)) <= 12:
        month = int(m.group(1))
        return _month_start(month), _month_end(month), f"{month}월"
    return None
