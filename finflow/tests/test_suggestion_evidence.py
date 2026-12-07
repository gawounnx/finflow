"""첫 화면 예시 질문 목록과 뉴스 예시의 근거 기사 수 점검(뉴스 Job 마지막 단계) 테스트."""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone

import chromadb
import pytest

from conftest import EMBEDDING_DIM, PROJECT_ROOT
from src import news_retriever
from src.suggestions import SUGGESTIONS, EvidenceRule, count_evidence_articles, evidence_report

NOW = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
RULE = EvidenceRule(keyword_groups=(("기준금리",), ("한국은행", "한은")), min_strong=1, min_any=3)
SCRIPT = PROJECT_ROOT / "scripts" / "checks" / "check_suggestion_evidence.py"


def article(title: str, body: str = "", days_ago: float = 1) -> dict:
    published = (NOW - timedelta(days=days_ago)).isoformat()
    return {"title": title, "summary": body, "published_at": published}


def count(articles, rule=RULE):
    return count_evidence_articles(
        articles, rule, now=NOW, retention_days=7,
        parse_published_at=news_retriever.parse_published_at,
    )


def test_counts_title_and_body_matches_inside_retention_only():
    articles = [
        article("한국은행, 기준금리 3.25%로 인상"),                       # 제목: strong + any
        article("은행 예금금리 줄인상", "한은 기준금리 인상 뒤 예금금리가"),  # 본문: any
        article("일본은행 기준금리 인상 추진"),                            # 한국은행 아님
        article("한은 기준금리 동결", days_ago=8),                          # 보관 기간 밖
        article("코스피 마감"),                                             # 무관
    ]

    assert count(articles) == {"strong": 1, "any": 2}


def test_six_suggestions_without_duplicate_topics():
    assert len(SUGGESTIONS) == 6
    assert "최근 원·달러 환율 흐름을 알려줘." not in [s.question for s in SUGGESTIONS]


def test_every_news_suggestion_has_an_evidence_rule():
    for suggestion in SUGGESTIONS:
        if suggestion.kind in ("뉴스", "원인"):
            assert suggestion.evidence is not None, suggestion.question
            assert suggestion.evidence.min_strong >= 1 and suggestion.evidence.min_any >= 1


def test_cause_examples_are_cause_questions():
    """원인 예시는 원인 질문 순위 조정과 답변 규칙(#101)이 적용되는 질문이어야 한다."""
    from src.news_retriever import has_cause_intent

    causes = [s.question for s in SUGGESTIONS if s.kind == "원인"]
    assert causes == ["이번 주 코스피 변동 원인", "최근 반도체 주가가 움직인 이유", "최근 원·달러 환율이 움직인 이유"]
    assert all(has_cause_intent(q) for q in causes)


def test_report_flags_news_suggestion_when_evidence_ages_out():
    rule = next(s.evidence for s in SUGGESTIONS if s.evidence is not None)
    words = " ".join(group[0] for group in rule.keyword_groups)
    fresh = [article(f"{words} 기사") for _ in range(rule.min_strong)] + [
        article("무관한 제목", f"본문에 {words}") for _ in range(rule.min_any)
    ]
    aged = [dict(a, published_at=(NOW - timedelta(days=9)).isoformat()) for a in fresh]

    ok = evidence_report(fresh, now=NOW, retention_days=7,
                         parse_published_at=news_retriever.parse_published_at)
    low = evidence_report(aged, now=NOW, retention_days=7,
                          parse_published_at=news_retriever.parse_published_at)

    news_indexes = [i for i, s in enumerate(SUGGESTIONS) if s.evidence is not None]
    assert [r["suggestion_index"] for r in ok] == news_indexes
    # 근거 기사를 만든 첫 규칙의 예시는 기준을 채우고, 기간이 지나면 모든 예시가 기준 미달이다.
    assert ok[0]["ok"]
    assert not any(r["ok"] for r in low)
    assert all(r["strong"] == 0 and r["any"] == 0 for r in low)


def load_script():
    spec = importlib.util.spec_from_file_location("check_suggestion_evidence", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(("with_evidence", "severity"), [(True, "INFO"), (False, "WARNING")])
def test_job_check_logs_one_json_line_per_news_suggestion(isolated, capsys, with_evidence, severity):
    """방금 만든 ChromaDB를 읽어 기준 충족 여부를 JSON 한 줄로 남기고, 미달이어도 실패하지 않는다."""
    _, local_chroma = isolated
    rule = next(s.evidence for s in SUGGESTIONS if s.evidence is not None)
    count_needed = max(rule.min_strong, rule.min_any)
    # 규칙의 각 묶음에서 첫 키워드를 모아 제목을 만든다(예시가 바뀌어도 테스트는 그대로).
    matching_title = " ".join(group[0] for group in rule.keyword_groups) + " 기사"
    titles = [matching_title if with_evidence else "무관한 기사"] * count_needed
    now = datetime.now(timezone.utc)
    collection = chromadb.PersistentClient(path=str(local_chroma)).get_or_create_collection(
        news_retriever.NEWS_COLLECTION_NAME
    )
    # 한 기사가 청크 두 개로 나뉘어도 한 번만 센다.
    collection.add(
        ids=[f"news-{i}-{part}" for i in range(count_needed) for part in (0, 1)],
        documents=[f"{titles[i]} 본문 {part}" for i in range(count_needed) for part in (0, 1)],
        metadatas=[{"article_id": f"a{i}", "title": titles[i], "published_at": now.isoformat()}
                   for i in range(count_needed) for _ in (0, 1)],
        embeddings=[[0.1] * EMBEDDING_DIM for _ in range(count_needed * 2)],
    )

    assert load_script().main() == 0

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert len(lines) == sum(1 for s in SUGGESTIONS if s.evidence is not None)
    record = lines[0]
    assert record["severity"] == severity
    assert record["message"].startswith("[예시 질문 근거]")
    assert record["indexed_articles"] == count_needed
    assert record["any"] == (count_needed if with_evidence else 0)
