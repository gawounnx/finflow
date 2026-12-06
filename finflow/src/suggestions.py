"""첫 화면 예시 질문과, 뉴스 예시의 근거 기사 수 점검.

예시 질문은 앱(app_ui.py)과 뉴스 Job의 점검 단계(scripts/checks/check_suggestion_evidence.py)가
같이 쓴다. 현재 데이터로 답과 근거를 확인한 질문만 둔다(#87). 시장 변동의 원인을 묻는
질문은 근거 품질(#86)을 고치기 전까지 넣지 않는다.

뉴스는 최근 N일치만 보관하므로, 뉴스 예시의 근거 기사는 시간이 지나면 빠진다.
Job이 실행될 때마다 보관 기간 안의 근거 기사 수를 세고, 기준보다 적으면 경고한다.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class EvidenceRule:
    """뉴스 예시의 근거 기사를 세는 규칙.

    keyword_groups의 각 묶음에서 하나 이상이 들어 있어야 근거로 센다.
    - strong: 제목에 들어 있는 기사. 답변의 1순위 근거가 되는 기사다.
    - any: 제목이나 본문에 들어 있는 기사.
    """

    keyword_groups: tuple[tuple[str, ...], ...]
    min_strong: int
    min_any: int


@dataclass(frozen=True)
class Suggestion:
    question: str
    kind: str  # 정의 / 뉴스 / 비교
    evidence: EvidenceRule | None = None


SUGGESTIONS: tuple[Suggestion, ...] = (
    Suggestion("기준금리가 뭐야?", "정의"),
    Suggestion("소비자물가지수(CPI)는 무엇을 측정하나요?", "정의"),
    # 뉴스 예시는 매일 기사가 나오는 주제로 고른다. 2026-12-07 스냅샷(최근 8일)에서
    # 제목에 "환율"이 든 기사는 하루 3~8건, 본문까지는 하루 24건 이상으로 매일 있었다.
    # 기준은 7일 합계의 하한(하루 최소치 × 7 = 21건, 168건)보다 낮게 잡았다.
    Suggestion(
        "최근 원·달러 환율 흐름을 알려줘.",
        "뉴스",
        EvidenceRule(
            keyword_groups=(("환율",),),
            min_strong=10,
            min_any=100,
        ),
    ),
    Suggestion("대출의 고정금리와 변동금리는 이자 부담이 어떻게 달라지나요?", "비교"),
)

SUGGESTED_QUESTIONS: tuple[str, ...] = tuple(s.question for s in SUGGESTIONS)


def _matches(text: str, groups: tuple[tuple[str, ...], ...]) -> bool:
    return all(any(keyword in text for keyword in group) for group in groups)


def count_evidence_articles(
    articles: Iterable[Mapping[str, Any]],
    rule: EvidenceRule,
    *,
    now: datetime,
    retention_days: int,
    parse_published_at,
) -> dict[str, int]:
    """보관 기간 안의 기사 중 규칙에 맞는 기사 수를 센다(기사 단위, 중복 없음)."""
    since = now - timedelta(days=retention_days)
    strong = any_count = 0

    for article in articles:
        if parse_published_at(article.get("published_at")) < since:
            continue
        title = str(article.get("title") or "")
        text = f"{title}\n{article.get('summary') or ''}"
        if _matches(title, rule.keyword_groups):
            strong += 1
        if _matches(text, rule.keyword_groups):
            any_count += 1

    return {"strong": strong, "any": any_count}


def evidence_report(
    articles: list[Mapping[str, Any]],
    *,
    now: datetime,
    retention_days: int,
    parse_published_at,
) -> list[dict[str, Any]]:
    """뉴스 예시마다 근거 기사 수와 기준 충족 여부를 돌려준다."""
    report = []
    for index, suggestion in enumerate(SUGGESTIONS):
        rule = suggestion.evidence
        if rule is None:
            continue
        counts = count_evidence_articles(
            articles, rule, now=now, retention_days=retention_days,
            parse_published_at=parse_published_at,
        )
        report.append({
            "suggestion_index": index,
            "question": suggestion.question,
            "strong": counts["strong"],
            "any": counts["any"],
            "min_strong": rule.min_strong,
            "min_any": rule.min_any,
            "ok": counts["strong"] >= rule.min_strong and counts["any"] >= rule.min_any,
        })
    return report
