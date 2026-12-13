"""E2E 21건 답변의 원인 근거·최근 관련 동향 분류를 기사 요약과 나란히 뽑는다.

사용: python scripts/rag/evaluation_results/2026-12-13-stock-entity-search/tools/classify_check.py
판정(verdict)은 사람이 기사 요약을 읽고 붙인 값이며 classification-check.json에 함께 저장한다.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5]))
import app_ui  # noqa: E402

HERE = Path(__file__).resolve().parents[1]

# (질문, 회차, 기사 번호) → 판정. 적지 않은 원인 근거는 "ok"다.
CAUSE_NOTES = {
    **{("이번 주 코스피 변동 원인", attempt, 1): ("ok", "FOMC·옵션 만기를 앞둔 변동성 보도: 예정된 일정을 다룬 시장 요인이라 원인 근거 허용") for attempt in (1, 2, 3)},
}
RELATED_NOTES = {
    **{("반도체 주가 상승 이유", attempt, rank): ("ok", "질문(상승)과 반대 방향(하락) 기사: 원인 근거에서 빠지고 관련 동향으로만 사용") for attempt, rank in ((1, 3), (1, 5), (2, 3), (3, 3), (3, 5))},
    **{("최근 원·달러 환율이 오른 이유", attempt, rank): ("ok", "질문(상승)과 반대 방향(하락) 기사: 관련 동향으로만 사용") for attempt, rank in ((1, 1), (2, 1), (2, 4), (3, 1), (3, 4))},
    **{("최근 원·달러 환율이 오른 이유", attempt, 2): ("ok", "사설의 가정·주장: 관련 동향으로만 사용") for attempt in (1, 2, 3)},
}


def main() -> None:
    rows = [row for index in range(3) for row in json.loads((HERE / f"runs-{index}.json").read_text())["runs"]]
    rows.sort(key=lambda row: (row["question"], row["attempt"]))
    out = []
    for row in rows:
        news = row["news_sources"]
        _, cause, related = app_ui.split_cause_news_citations(row["answer"], len(news))
        key = (row["question"], row["attempt"])

        def article(rank: int, notes: dict) -> dict:
            verdict, note = notes.get((*key, rank), ("ok", ""))
            summary = re.sub(r"\s+", " ", str(news[rank - 1].get("summary", "")).split("뉴스 내용:")[-1]).strip()
            return {"id": rank, "title": news[rank - 1].get("title", ""), "summary": summary[:200], "verdict": verdict, "note": note}

        out.append({
            "question": row["question"],
            "attempt": row["attempt"],
            "candidate_count": len(news),
            "cause": [article(rank, CAUSE_NOTES) for rank in sorted(cause)],
            "related": [article(rank, RELATED_NOTES) for rank in sorted(related)],
            "excluded": [rank for rank in range(1, len(news) + 1) if rank not in cause | related],
        })
    (HERE / "classification-check.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "answers": len(out),
        "cause_assignments": sum(len(row["cause"]) for row in out),
        "related_assignments": sum(len(row["related"]) for row in out),
        "cause_verdicts": dict(sorted(__import__("collections").Counter(a["verdict"] for row in out for a in row["cause"]).items())),
        "related_verdicts": dict(sorted(__import__("collections").Counter(a["verdict"] for row in out for a in row["related"]).items())),
        "zero_cause_answers": sum(not row["cause"] for row in out),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
