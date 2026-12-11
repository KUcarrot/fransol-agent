"""문서 검색 회귀 검증. SEARCH_MODE=keyword와 embedding에서 각각 실행한다."""

import json
import os
import re
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import embed
import tools


DATA = Path(__file__).resolve().parents[1] / "data" / "team"


def document_links(answer):
    links = []
    for path in re.findall(r"\]\((/brand/[^)]+)\)", answer):
        url = urlsplit(path)
        kind = url.path.rsplit("/", 1)[-1]
        ids = parse_qs(url.query).get("id", [])
        if kind in ("recipe", "manual"):
            links.extend((kind, int(id_)) for id_ in ids)
    return links


def check_documents():
    import agent

    cases = json.loads((DATA / "document_search_queries.json").read_text(encoding="utf-8"))
    counts = Counter()
    semantic = embed.MODEL_NAME == embed.SROBERTA and embed.available()
    for case in cases:
        question, kind, expected = case["question"], case["kind"], case["expected"]
        hits = tools.search_docs(question, kind, brand_id=298)
        answer = agent.reply(question)["answer"]
        links = document_links(answer)
        if isinstance(expected, dict):
            assert expected["mode"] == "embedding", (case, expected)
            if not semantic:
                assert not hits and not links, (case, hits, answer)
                counts["keyword_held"] += 1
                continue
            if evidence := expected.get("evidence"):
                assert len(hits) == 1 and evidence in hits[0].get("body_evidence", "") and evidence in answer, (case, hits, answer)
            expected = expected["id"]
        if isinstance(expected, int):
            assert [hit.get("id") for hit in hits] == [expected] and links == [(kind, expected)], (case, hits, answer)
            if re.search(r"\bR\b", question):
                assert "R 사이즈별 기준" in answer, (case, answer)
            for expected_text in case.get("answer_contains", ()):
                assert expected_text in answer, (case, answer)
            for unsupported_text in case.get("answer_excludes", ()):
                assert unsupported_text not in answer, (case, answer)
            counts["linked"] += 1
        elif expected is None:
            assert not hits and not links and "재료:" not in answer, (case, hits, answer)
            counts["unregistered"] += 1
        elif expected == "private":
            assert len(hits) == 1 and hits[0]["private"] and set(hits[0]) == {"kind", "title", "private"}, (case, hits)
            assert "비공개" in answer and not links and "재료:" not in answer, (case, answer)
            counts["private"] += 1
        elif expected in ("variant", "clarify"):
            flag = "variant_unavailable" if expected == "variant" else "uncertain"
            text = "아이스 제조법" if expected == "variant" else "어떤 메뉴나 문서를 찾으세요?"
            assert len(hits) == 1 and hits[0].get(flag) and text in answer and not links, (case, hits, answer)
            counts[expected] += 1
        else:
            raise ValueError(f"Unknown expected result: {expected!r}")
    return counts


if __name__ == "__main__":
    os.environ.update(INTENT_PROVIDER="none", LLM_PROVIDER="none")
    print(dict(check_documents()))
