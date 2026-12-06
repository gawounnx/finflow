"""뉴스 예시 질문의 근거 기사 수를 점검한다(뉴스 Job 마지막 단계).

뉴스는 최근 N일치만 보관하므로 첫 화면 뉴스 예시의 근거 기사는 시간이 지나면 빠진다.
방금 만든 ChromaDB에서 보관 기간 안의 근거 기사 수를 세어 JSON 한 줄로 남긴다.
기준보다 적으면 severity=WARNING으로 남긴다. Logs Explorer에서
"[예시 질문 근거]"나 severity로 찾을 수 있다.

스냅샷 업로드가 끝난 뒤에 실행되며, 기준 미달이어도 Job을 실패시키지 않는다
(뉴스 반영은 정상이므로). 예시를 바꿀지는 사람이 판단한다.

    python scripts/checks/check_suggestion_evidence.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src import news_retriever  # noqa: E402
from src.suggestions import evidence_report  # noqa: E402

LOG_PREFIX = "[예시 질문 근거]"


def load_indexed_articles() -> list[dict]:
    """ChromaDB 뉴스 컬렉션을 기사 단위로 읽는다(청크는 기사 ID로 합침)."""
    collection = news_retriever.open_chroma_client().get_collection(
        name=news_retriever.NEWS_COLLECTION_NAME
    )
    result = collection.get(include=["documents", "metadatas"])
    articles: dict[str, dict] = {}
    for chunk_id, document, metadata in zip(
        result.get("ids", []), result.get("documents", []), result.get("metadatas", []),
        strict=True,
    ):
        metadata = metadata or {}
        article_id = str(metadata.get("article_id", chunk_id))
        article = articles.setdefault(article_id, {
            "title": metadata.get("title", ""),
            "published_at": metadata.get("published_at", ""),
            "summary": "",
        })
        article["summary"] += f"{document or ''}\n"
    return list(articles.values())


def log_report(report: list[dict], *, article_count: int, retention_days: int) -> None:
    for item in report:
        record = {
            "severity": "INFO" if item["ok"] else "WARNING",
            "message": f"{LOG_PREFIX} {'충분' if item['ok'] else '기준 미달'}: {item['question']}",
            "check": "suggestion_evidence",
            "indexed_articles": article_count,
            "retention_days": retention_days,
            **item,
        }
        print(json.dumps(record, ensure_ascii=False), flush=True)


def main() -> int:
    retention_days = news_retriever.get_news_retention_days()
    articles = load_indexed_articles()
    report = evidence_report(
        articles,
        now=datetime.now(timezone.utc),
        retention_days=retention_days,
        parse_published_at=news_retriever.parse_published_at,
    )
    log_report(report, article_count=len(articles), retention_days=retention_days)
    return 0


if __name__ == "__main__":
    sys.exit(main())
