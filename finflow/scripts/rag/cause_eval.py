"""시장 원인 질문의 뉴스 근거가 원인을 설명하는지 잰다(#86).

세 단계로 나눈다. 검색 순위를 바꾸는 PR마다 같은 검색어·같은 색인·같은 시각으로
다시 돌려 Before/After를 비교하기 위해서다.

1. queries  : 질문 분석(Gemini)으로 뉴스 검색어를 한 번 만들어 저장한다(실행 시각 포함).
2. retrieve : 고정한 ChromaDB 사본에서, 저장한 검색어와 시각으로 뉴스 상위 N건을 뽑는다.
              Gemini를 부르지 않는다.
3. score    : 기사별 라벨(원인 설명 / 사실만 / 무관)로 지표를 계산한다.

    python -m scripts.rag.cause_eval queries > queries.json
    python -m scripts.rag.cause_eval retrieve --chroma <고정 색인> --queries queries.json > ranking.json
    python -m scripts.rag.cause_eval score --ranking ranking.json --labels labels.json > summary.json

라벨은 (질문 id, 기사 URL)을 키로 한다. 같은 기사라도 질문에 따라 원인 설명이기도 하고
무관하기도 하다(예: 환율 상승 압력을 설명하는 사설은 '환율이 오른 이유'에는 원인 설명,
'외국인 순매도 이유'에는 무관). After에서 새로 올라온 기사는 라벨이 없다고 알려 주므로,
같은 기준으로 라벨을 더한 뒤 다시 계산한다.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from .evaluate import load_cases

DEFAULT_CASES = Path(__file__).with_name("evaluation_cases_market_cause.json")
LABELS = ("원인 설명", "사실만", "무관")
CAUSE = "원인 설명"
SUMMARY_CHARS = 700


def domain_of(url: str) -> str:
    host = urlparse(url or "").hostname or ""
    return host.removeprefix("www.").removeprefix("m.")


def template_key(title: str) -> str:
    """숫자·날짜·기호를 지운 제목. 숫자만 다른 템플릿 기사는 같은 값이 된다."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", title or "")
    text = re.sub(r"[\d.,%]+", " ", text)
    text = re.sub(r"[^\w가-힣]+", "", text)
    return text


def template_duplicates(titles: list[str]) -> int:
    """같은 템플릿 묶음에서 대표 하나를 뺀 나머지 기사 수."""
    counts = Counter(template_key(title) for title in titles if template_key(title))
    return sum(count - 1 for count in counts.values() if count > 1)


# ---------------------------------------------------------------- 1. queries

def collect_queries(cases: list[dict[str, Any]]) -> dict[str, Any]:
    from src.query_analyzer import analyze_user_query

    rows = []
    for case in cases:
        analysis = analyze_user_query(case["question"])
        rows.append({
            "id": case["id"],
            "question": case["question"],
            "as_of": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
            "news_query": analysis["news_query"],
        })
    return {"model": os.getenv("GEMINI_MODEL") or "gemini-flash-latest", "queries": rows}


# ---------------------------------------------------------------- 2. retrieve

def search_at(question: str, query: str, as_of: datetime, top_k: int) -> list[dict[str, Any]]:
    from src import news_retriever as news

    class ReplayClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return as_of.astimezone(tz) if tz is not None else as_of.replace(tzinfo=None)

    with patch.object(news, "datetime", ReplayClock):
        articles = news.search_financial_news(
            query=query,
            top_k=top_k,
            news_path=news.CHROMA_PATH.parent / "offline-replay-no-raw-news.json",
            original_query=question,
            prefer_recent=news.has_recency_intent(question) or news.has_recency_intent(query),
        )
    return [
        {
            "rank": rank,
            "title": article["title"],
            "original_url": article["original_url"],
            "domain": domain_of(article["original_url"]),
            "published_at": article["published_at"],
            "retrieval_score": round(float(article["retrieval_score"]), 4),
            "summary": str(article.get("summary") or "")[:SUMMARY_CHARS],
        }
        for rank, article in enumerate(articles, start=1)
    ]


def retrieve(chroma: Path, queries: dict[str, Any], top_k: int) -> dict[str, Any]:
    from src import news_retriever as news

    with TemporaryDirectory(prefix="finflow-cause-eval-") as temp:
        copied = shutil.copytree(chroma, Path(temp) / "chroma")
        with (
            patch.object(news, "CHROMA_PATH", copied),
            patch.dict(os.environ, {"NEWS_RETENTION_DAYS": str(news.DEFAULT_NEWS_RETENTION_DAYS)}),
            redirect_stdout(sys.stderr),
        ):
            news.load_news_articles.cache_clear()
            cases = [
                {
                    "id": row["id"],
                    "question": row["question"],
                    "as_of": row["as_of"],
                    "news_query": row["news_query"],
                    "news_sources": search_at(
                        row["question"], row["news_query"], datetime.fromisoformat(row["as_of"]), top_k,
                    ),
                }
                for row in queries["queries"]
            ]
            news.load_news_articles.cache_clear()
    return {"top_k": top_k, "cases": cases}


# ---------------------------------------------------------------- 3. score

def score(ranking: dict[str, Any], labels: dict[str, Any]) -> dict[str, Any]:
    for case_id, by_url in labels["labels"].items():
        for url, item in by_url.items():
            if item.get("label") not in LABELS:
                raise ValueError(f"라벨은 {LABELS} 중 하나여야 합니다: {case_id} {url}")

    cases, unlabeled = [], []
    domains: Counter[str] = Counter()
    for case in ranking["cases"]:
        sources = case["news_sources"]
        by_url = labels["labels"].get(case["id"], {})
        case_labels = []
        for article in sources:
            item = by_url.get(article["original_url"])
            if item is None:
                unlabeled.append({"id": case["id"], "rank": article["rank"], "title": article["title"],
                                  "original_url": article["original_url"]})
            case_labels.append(item["label"] if item else None)
            domains[article["domain"]] += 1
        top3, top5 = case_labels[:3], case_labels[:5]
        reciprocal_rank = next((1 / rank for rank, label in enumerate(top3, 1) if label == CAUSE), 0.0)
        cases.append({
            "id": case["id"],
            "question": case["question"],
            "labels": [
                {"rank": a["rank"], "label": label, "domain": a["domain"], "title": a["title"]}
                for a, label in zip(sources, case_labels, strict=True)
            ],
            "cause_ratio_top3": top3.count(CAUSE) / len(top3) if top3 else 0.0,
            "cause_ratio_top5": top5.count(CAUSE) / len(top5) if top5 else 0.0,
            "hit_at_3": CAUSE in top3,
            "reciprocal_rank_at_3": reciprocal_rank,
            "template_duplicates_top5": template_duplicates([a["title"] for a in sources[:5]]),
        })

    count = len(cases) or 1
    return {
        "complete": not unlabeled,
        "unlabeled": unlabeled,
        "overall": {
            "cases": len(cases),
            "cause_ratio_top3": round(sum(c["cause_ratio_top3"] for c in cases) / count, 3),
            "cause_ratio_top5": round(sum(c["cause_ratio_top5"] for c in cases) / count, 3),
            "hit_at_3": sum(c["hit_at_3"] for c in cases),
            "mrr_at_3": round(sum(c["reciprocal_rank_at_3"] for c in cases) / count, 3),
            "template_duplicates_top5": sum(c["template_duplicates_top5"] for c in cases),
        },
        "domains": dict(domains.most_common()),
        "cases": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    q = sub.add_parser("queries", help="질문 분석으로 뉴스 검색어를 만들어 저장(Gemini 호출)")
    q.add_argument("--cases", type=Path, default=DEFAULT_CASES)

    r = sub.add_parser("retrieve", help="고정 색인에서 저장한 검색어로 상위 기사 추출")
    r.add_argument("--chroma", type=Path, required=True)
    r.add_argument("--queries", type=Path, required=True)
    r.add_argument("--top-k", type=int, default=5)

    s = sub.add_parser("score", help="라벨로 원인 설명 비율·Hit@3 계산")
    s.add_argument("--ranking", type=Path, required=True)
    s.add_argument("--labels", type=Path, required=True)

    args = parser.parse_args()
    if args.command == "queries":
        result = collect_queries(load_cases(args.cases))
    elif args.command == "retrieve":
        queries = json.loads(args.queries.read_text(encoding="utf-8"))
        result = retrieve(args.chroma, queries, args.top_k)
    else:
        result = score(
            json.loads(args.ranking.read_text(encoding="utf-8")),
            json.loads(args.labels.read_text(encoding="utf-8")),
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if args.command != "score" or result["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
