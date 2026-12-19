"""종목 우선 검색과 원인 근거 규칙 보완(#126 두 번째 PR)을 Gemini 없이 검증한다.

- 종목명: 질문 분석이 제안한 이름 중 질문 원문에 있고 지수·기관·업종이 아닌 것만 쓴다.
- 기사 매칭: 영문 종목명은 앞뒤 알파벳 경계를 지킨다(risk 속 SK는 일치가 아니다).
- 질문 방향: 상승·하락이 함께 있거나 중립 표현이면 방향 없음.
- 검색: 종목 질문이면 그 종목 기사만, 없으면 빈 목록. 종목이 없는 질문은 그대로.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import src.news_retriever as nr
from src import prompt, rag
from src.stock_entities import (
    article_company_match,
    mentions,
    question_direction,
    verify_companies,
)


def iso_hours_ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


# ---------- 종목명 검증 ----------


def test_only_names_written_in_the_question_are_kept():
    question = "몇 달 동안 예시조선 주가가 하락한 이유는?"

    assert verify_companies(question, ["예시조선", "삼성중공업", "", 3, None]) == ["예시조선"]


def test_spacing_difference_is_allowed_and_duplicates_are_removed():
    assert verify_companies("예시 조선 주가 왜 빠졌어?", ["예시조선", "예시 조선"]) == ["예시조선"]


@pytest.mark.parametrize(
    "name",
    [
        # 지수·시장·기관
        "코스피", "코스닥", "나스닥", "한국은행", "한은", "연준", "Fed", "금통위",
        # 업종·테마
        "반도체 관련주", "2차전지테마주", "은행주", "반도체주", "조선주", "항공주", "반도체", "조선",
    ],
)
def test_index_institution_and_sector_expressions_are_not_companies(name):
    question = f"{name}와 예시전자 주가가 오른 이유"

    assert verify_companies(question, [name, "예시전자"]) == ["예시전자"]


# ---------- 영문 종목명 경계 ----------


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("SK", "AI investment risk is rising", False),
        ("SK", "the task force met", False),
        ("SK", "SK하이닉스 주가가 올랐다", True),
        ("SK", "SK, 배터리 사업 재편", True),
        ("LG", "LG전자 실적 발표", True),
        ("LG", "BLG 지수", False),
        ("KT", "KTX 운행 재개", False),
        ("KT", "KT 주가 반등", True),
        ("GS", "GS리테일과 GS건설", True),
        ("GS", "LNG shipments", False),
        ("SK하이닉스", "sk하이닉스 신고가", True),
        # 한글로 끝나는 이름 뒤에는 조사만 붙을 수 있다.
        ("현대차", "셀트리온, 현대차증권 목표가 유지", False),
        ("현대차", "현대차그룹 인사", False),
        ("카카오", "카카오페이 결제 확대", False),
        ("현대차", "고점 대비 64% 폭락, 현대차 주가", True),
        ("현대차", "현대차는 美 판매량이 줄었다", True),
        ("현대차", "현대차·기아 판매 실적", True),
        ("현대차", "현대차주가가 하락했다", True),
        ("삼성중공업", "삼성중공업이 LNG선을 수주했다", True),
        ("SK하이닉스", "SK하이닉스의 HBM", True),
        ("SK", "SK네트웍스 주가", True),
    ],
)
def test_latin_names_respect_letter_boundaries(name, text, expected):
    assert mentions(name, text) is expected


def test_article_match_prefers_title_over_body():
    title_hit = {"title": "예시조선, 함정 수주", "summary": "..."}
    body_hit = {"title": "조선주 일제히 하락", "summary": "예시조선도 2% 내렸다."}
    miss = {"title": "조선주 일제히 하락", "summary": "업종 전반이 약세였다."}

    assert article_company_match(title_hit, ["예시조선"])[0] == 2
    assert article_company_match(body_hit, ["예시조선"])[0] == 1
    assert article_company_match(miss, ["예시조선"]) == (0, set())


# ---------- 질문 방향 ----------


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("최근 원·달러 환율이 오른 이유", "상승"),
        ("반도체 주가 상승 이유", "상승"),
        ("몇 달 동안 예시조선 주가가 하락한 이유는?", "하락"),
        ("코스피가 떨어진 배경", "하락"),
        # 상승·하락이 함께 있으면 방향 없음
        ("기준금리가 오르면 주식은 왜 떨어질까", None),
        ("주가가 올랐다가 내린 이유", None),
        # 중립 표현
        ("이번 주 코스피 등락 원인", None),
        ("환율 변동성이 커진 이유", None),
        ("이번 주 코스피 변동 원인", None),
        ("오늘 국채 금리가 움직인 배경", None),
        # 원인을 묻지 않는 영향·관계 질문
        ("환율 상승이 물가에 미치는 영향", None),
        ("금리와 은행주의 관계", None),
    ],
)
def test_question_direction(question, expected):
    assert question_direction(question) == expected


# ---------- 프롬프트 규칙 ----------


def build(query: str, companies: list[str] | None = None, news=None) -> str:
    return prompt.build_rag_prompt(query, [], news or [], companies=companies)


def test_cause_prompt_excludes_opposite_direction_and_conditional_outlooks():
    text = build("최근 원·달러 환율이 오른 이유")

    assert "질문 방향: 상승" in text
    assert "하락했다고 보도한 기사는 원인 근거에 넣지 마세요" in text
    assert "가정해서 주장한 내용뿐" in text
    assert "투자자 우려라도 원인 근거가 될 수 있습니다" in text
    assert "세 조건을 모두 만족하는 기사만 원인 근거" in text
    assert '반드시 "일반적으로는"으로 시작하세요' in text


def test_neutral_cause_prompt_has_no_direction_line():
    text = build("이번 주 코스피 변동 원인")

    assert "질문 방향:" not in text
    assert "가정해서 주장한 내용뿐" in text


def test_non_cause_prompt_has_no_cause_classification_rules():
    text = build("기준금리가 뭐야?")

    assert "질문 방향:" not in text
    assert "세 조건" not in text


def test_company_prompt_names_the_company_and_forbids_filler():
    text = build("예시조선 주가가 하락한 이유", companies=["예시조선"])

    assert "질문 대상 종목: 예시조선" in text
    assert "관련 기사를 찾지 못했다고 밝히고" in text


def test_prompt_without_company_has_no_company_rule():
    assert "질문 대상 종목" not in build("반도체 주가 상승 이유")


# ---------- 검색 ----------


COMPANY_TITLE = {
    "article_id": "company-title",
    "title": "예시조선, 해외 함정 사업 수주",
    "summary": "예시조선이 함정 건조 계약을 따냈다.",
    "published_at": iso_hours_ago(30),
    "financial_relevance_score": 1,
}
COMPANY_BODY = {
    "article_id": "company-body",
    "title": "조선주 일제히 약세",
    "summary": "예시조선과 다른 조선사 주가가 함께 내렸다.",
    "published_at": iso_hours_ago(10),
    "financial_relevance_score": 3,
}
OTHER_COMPANY = {
    "article_id": "other-company",
    "title": "예시전자 주가 하락 원인은 AI 투자 우려",
    "summary": "예시전자 주가가 AI 투자 우려로 하락했다.",
    "published_at": iso_hours_ago(2),
    "financial_relevance_score": 3,
}
MARKET = {
    "article_id": "market",
    "title": "코스피 하락 원인, 외국인 매도",
    "summary": "외국인 매도로 코스피와 주가가 하락했다.",
    "published_at": iso_hours_ago(1),
    "financial_relevance_score": 3,
}


@pytest.fixture
def news_pool(monkeypatch):
    articles = [COMPANY_TITLE, COMPANY_BODY, OTHER_COMPANY, MARKET]
    monkeypatch.setattr(nr, "load_news_articles", lambda *a, **k: articles)
    monkeypatch.setattr(nr, "search_vector_candidates", lambda **k: [])
    monkeypatch.delenv("NEWS_RETENTION_DAYS", raising=False)
    return articles


def ids(results):
    return [article["article_id"] for article in results]


def test_company_question_returns_only_company_articles_title_first(news_pool):
    question = "예시조선 주가가 하락한 이유"
    results = nr.search_financial_news(
        "예시조선 주가 하락 원인", top_k=5, prefer_recent=False,
        original_query=question, companies=["예시조선"],
    )

    assert ids(results) == ["company-title", "company-body"]
    assert [article["company_match"] for article in results] == [2, 1]


def test_company_article_with_low_keyword_score_is_still_found(news_pool):
    # 검색어에 '하락 원인'만 있어도 종목명이 든 기사는 후보에 들어간다.
    results = nr.search_financial_news(
        "주가 하락 원인", top_k=5, prefer_recent=False,
        original_query="예시조선 주가가 하락한 이유", companies=["예시조선"],
    )

    assert set(ids(results)) == {"company-title", "company-body"}


def test_company_without_articles_returns_nothing_instead_of_filler(news_pool):
    results = nr.search_financial_news(
        "없는종목 주가 하락 원인", top_k=5, prefer_recent=False,
        original_query="없는종목 주가가 하락한 이유", companies=["없는종목"],
    )

    assert results == []


def test_question_without_company_keeps_previous_results(news_pool):
    kwargs = dict(top_k=5, prefer_recent=False, original_query="주가가 하락한 이유")
    before = nr.search_financial_news("주가 하락 원인", **kwargs)
    after = nr.search_financial_news("주가 하락 원인", companies=[], **kwargs)

    assert ids(before) == ids(after)
    assert "market" in ids(after)


def test_each_company_gets_a_leading_article(news_pool):
    results = nr.search_financial_news(
        "예시조선 예시전자 주가", top_k=2, prefer_recent=False,
        original_query="예시조선과 예시전자 주가 비교", companies=["예시조선", "예시전자"],
    )

    assert set(ids(results)) == {"company-title", "other-company"}


# ---------- 파이프라인 연결 ----------


def test_pipeline_verifies_companies_and_passes_them_on(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(rag, "analyze_user_query", lambda q: {
        "financial_term_query": "주가 하락", "financial_term_queries": [],
        "news_query": "예시조선 주가 하락", "keywords": [],
        # 질문에 없는 이름과 업종 표현은 버려야 한다.
        "companies": ["예시조선", "삼성중공업", "조선주"], "used_fallback": False,
    })
    monkeypatch.setattr(rag, "search_financial_terms", lambda **k: [])
    monkeypatch.setattr(rag, "rerank_financial_terms", lambda **k: {
        "results": [], "reason": "", "used_fallback": False,
    })

    def fake_news(**kwargs):
        captured["news"] = kwargs
        return []

    def fake_prompt(**kwargs):
        captured["prompt"] = kwargs
        return "프롬프트"

    monkeypatch.setattr(rag, "search_financial_news", fake_news)
    monkeypatch.setattr(rag, "build_rag_prompt", fake_prompt)
    monkeypatch.setattr(rag, "generate_answer", lambda prompt, **_: "답변")

    result = rag.ask_finflow("예시조선 주가가 조선주 중에서 하락한 이유")

    assert captured["news"]["companies"] == ["예시조선"]
    assert captured["prompt"]["companies"] == ["예시조선"]
    assert result["query_analysis"]["companies"] == ["예시조선"]


def test_fallback_analysis_has_no_companies(monkeypatch):
    from src import query_analyzer

    assert query_analyzer.create_fallback_analysis("예시조선 주가")["companies"] == []
