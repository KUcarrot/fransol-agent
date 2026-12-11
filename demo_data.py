"""프랜솔 데모의 가상 데이터 파일을 읽고 리뷰 형식을 맞춘다."""

import json
from functools import cache

from config import DATA_DIR

DATASET_FILES = {
    "menu": "menu_map.json",
    "recipes": "recipes.json",
    "manuals": "manuals.json",
    "reviews": "mock_reviews.json",
    "qsc": "qsc.json",
    "shops": "shops.json",
}

_REVIEW_PLATFORMS = {"naver": "네이버", "kakao": "카카오맵", "google": "구글"}
_REVIEW_SENTIMENTS = {"positive": "긍정", "neutral": "중립", "negative": "부정"}


@cache
def records(name: str) -> list[dict]:
    """데모 데이터 집합을 읽어 조회와 화면에서 공유할 행으로 반환한다."""
    source = DATA_DIR / DATASET_FILES[name]
    rows = json.loads(source.read_text(encoding="utf-8"))
    if name == "menu":
        return rows["menus"]
    if name == "reviews":
        return _review_rows(rows, records("shops"))
    return rows


def _review_rows(reviews: list[dict], shops: list[dict]) -> list[dict]:
    # 리뷰의 ST 매장 ID를 기준으로 표시 이름과 지역을 채운다.
    shops_by_id = {f"ST{shop['id']:03d}": shop for shop in shops}
    rows = []
    for review in reviews:
        shop = shops_by_id.get(review["store_id"], {})
        categories = review.get("categories") or ["기타"]
        rating = review.get("rating")
        platform = review["platform"]
        sentiment = review["sentiment"]
        rows.append({
            **review,
            "id": int(review["review_id"].removeprefix("REV")),
            "shop": shop.get("name", review["store_id"]),
            "region": shop.get("region"),
            "date": review["visited_at"][:10],
            "platform": _REVIEW_PLATFORMS.get(platform, platform),
            "sentiment": _REVIEW_SENTIMENTS.get(sentiment, sentiment),
            "categories": categories,
            "category": ", ".join(categories),
            "review_keywords": review.get("review_keywords") or [],
            "text": review.get("content", ""),
            "rating": rating,
            "rating_missing": rating is None,
            "has_reply": review.get("has_reply"),
        })
    return rows
