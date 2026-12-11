"""원인 질문이면 대상이 맞고 원인을 서술하는 기사를 앞으로, 나열형·다른 대상 기사를 뒤로(#86 ③).

배경 (2026-12-07 평가, 스냅샷 1796612454094442):
"이번 주 코스피 변동 원인"의 상위 5건 중 3건이 대상이 다른 기사(환율 하락 원인, 용어 설명,
항공주)였다. 처음 문제를 알린 화면에서는 기관 순매수 종목 순위 기사가 근거로 올라왔다.

원칙: 기사를 빼지 않고 순위만 뒤로 미룬다. 모두 오프라인(벡터 후보 비움, Gemini 없음).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

import src.news_retriever as nr


def iso_hours_ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("이번 주 코스피 변동 원인", True),
        ("반도체 주가 상승 이유", True),
        ("금리와 은행주의 관계", True),
        ("오늘 국채 금리가 움직인 배경", True),
        ("요즘 환율 왜 이래", True),
        ("기준금리가 뭐야?", False),
        ("최근 원·달러 환율 흐름을 알려줘.", False),
    ],
)
def test_has_cause_intent(question, expected):
    assert nr.has_cause_intent(question) is expected


@pytest.mark.parametrize(
    ("question", "subjects"),
    [
        ("이번 주 코스피 변동 원인", ["코스피"]),
        ("금리와 은행주의 관계", ["금리", "은행주"]),
        ("반도체 주가 상승 이유", ["반도체"]),
        ("최근 원·달러 환율이 오른 이유", ["원달러", "환율"]),
        ("외국인 순매도가 이어지는 이유", ["외국인", "순매도"]),
        ("환율 상승이 물가에 미치는 영향", ["환율", "물가"]),
    ],
)
def test_subject_terms_drop_cause_and_movement_words(question, subjects):
    assert nr.cause_subject_terms(question) == subjects


def test_list_articles_are_detected_from_title_or_summary_head():
    assert nr.is_list_article("[마감시황] 기관 순매수 상위 종목")
    assert nr.is_list_article("외국인, 한 주간 키움증권 816억원 순매도",
                              "키움증권이 코스피 종목 가운데 외국인 순매도액 1위를 기록했다.")
    assert not nr.is_list_article("코스피, 외국인 매도에 하락", "환율 상승 우려에 외국인이 팔았다.")


def test_adjustment_prefers_subject_and_cause_and_demotes_others():
    subjects = ["코스피"]
    analysis = nr.cause_adjustment("코스피, 외국인 매도에 하락", "환율 상승 우려가 영향을 줬다.", subjects)
    other_subject = nr.cause_adjustment("항공주, 유가 하락에 기대감", "제주항공 상승", subjects)
    ranking = nr.cause_adjustment("기관 순매수 상위 종목", "코스피 기관 순매수 상위 종목", subjects)

    assert analysis > 0 > other_subject
    assert ranking < analysis


@pytest.mark.parametrize(
    ("title", "topic"),
    [
        ("[특징주] 항공주, 국제유가·환율 하락에 기대감…제주항공, 13%대 상승", "항공주"),
        ("원·달러 환율, 1318.2원…달러, 美 고용 부진에 하락", "원·달러 환율"),
        ("美 고용 쇼크에 꺾인 강달러…반도체 네고에 환율 추가 하락", "美 고용 쇼크에 꺾인 강달러…반도체 네고에 환율 추가 하락"),
        # 쉼표 앞이 길면 머리말이 아니라 문장의 일부다
        ("역대급 실적에도 주가 40~50% 급락…삼성전자·SK하이닉스 경영진, 자사주 매입",
         "역대급 실적에도 주가 40~50% 급락…삼성전자·SK하이닉스 경영진, 자사주 매입"),
    ],
)
def test_title_topic_is_short_head_before_comma(title, topic):
    assert nr.title_topic(title) == topic


def test_subject_outside_title_topic_is_demoted():
    """대상 말이 제목의 원인 부분이나 본문에만 있으면 그 대상을 다룬 기사로 보지 않는다(#86 ①).

    2026-12-07 실제 흐름 검증: '최근 원·달러 환율이 오른 이유'에 항공주 기사가 3위로 올라와 인용됐다.
    본문에 "원·달러 환율 하락도 항공사에 긍정적인 요인"이 있어 +4를 받았다.
    """
    subjects = nr.cause_subject_terms("최근 원·달러 환율이 오른 이유")
    airline = nr.cause_adjustment(
        "[특징주] 항공주, 국제유가·환율 하락에 기대감…제주항공, 13%대 상승",
        "원·달러 환율 하락도 항공사에 긍정적인 요인이다.", subjects)
    fx_market = nr.cause_adjustment(
        "원·달러 환율, 1318.2원…달러, 美 고용 부진에 하락",
        "미국 고용 부진에 달러가 약세를 보이며 원·달러 환율이 하락했다. 고용 쇼크 영향이다.", subjects)

    assert airline == 0.0          # 본문 원인 표현(+2)과 제목 주제 밖(-2)
    assert fx_market == 4.0        # 제목 주제(+2)와 원인 표현(+2)
    body_only = nr.cause_adjustment("증시 마감 시황", "코스피가 외국인 매도에 하락했다. 우려 영향.", ["코스피"])
    assert body_only == 0.0


def test_long_questions_skip_subject_scoring():
    """대상 말이 셋 이상이면 대상 점수를 쓰지 않는다(다른 나라 금리 결정 기사가 오르는 것 방지)."""
    subjects = nr.cause_subject_terms("최근 한국은행 기준금리 결정과 그 배경을 관련 뉴스 근거로 알려 주세요.")

    assert subjects == ["한국은행", "기준금리", "결정"]
    assert nr.cause_adjustment("일본은행, 기준금리 인상 결정", "엔저 우려", subjects) == 0.0


ANALYSIS = {
    "article_id": "analysis",
    "original_url": "https://m.newsis.com/article/1",
    "title": "코스피, 외국인 매도에 하락",
    "summary": "환율 상승 우려에 외국인이 매도하며 코스피가 내렸다.",
    "published_at": iso_hours_ago(6),
    "financial_relevance_score": 3,
}
RANKING = {
    "article_id": "ranking",
    "original_url": "https://vegannews.co.kr/article/2",
    "title": "코스피 기관 순매수 상위 종목",
    "summary": "코스피 기관 순매수 상위 종목은 삼성전자, SK하이닉스 순이다.",
    "published_at": iso_hours_ago(2),
    "financial_relevance_score": 3,
}
OTHER_SUBJECT = {
    "article_id": "other",
    "title": "환율 하락 원인, 이번 주 변동 요인",
    "summary": "달러 약세로 환율이 하락했다.",
    "published_at": iso_hours_ago(1),
    "financial_relevance_score": 3,
}


@pytest.fixture
def news_pool(monkeypatch):
    articles = [ANALYSIS, RANKING, OTHER_SUBJECT]
    monkeypatch.setattr(nr, "load_news_articles", lambda *a, **k: articles)
    monkeypatch.setattr(nr, "search_vector_candidates", lambda **k: [])
    monkeypatch.delenv("NEWS_RETENTION_DAYS", raising=False)
    return articles


def ids(results):
    return [article["article_id"] for article in results]


def test_cause_question_puts_on_subject_analysis_first_and_keeps_others(news_pool):
    query = "이번 주 코스피 변동 원인"
    plain = nr.search_financial_news(query, top_k=3, prefer_recent=False)
    cause = nr.search_financial_news(query, top_k=3, prefer_recent=False, original_query=query)

    assert ids(plain)[0] == "ranking"           # 조정 전: 키워드 점수가 같으면 더 새 나열형 기사가 앞
    assert ids(cause)[0] == "analysis"
    assert set(ids(cause)) == {"analysis", "ranking", "other"}   # 빼지 않고 순위만 바뀜
    assert {a["article_id"]: a["cause_adjustment"] for a in cause}["other"] < 0
    assert {a["article_id"]: a["source_tier_adjustment"] for a in cause} == {
        "analysis": 0.75, "ranking": -0.75, "other": 0.0,
    }


def test_non_cause_question_is_unchanged(news_pool):
    query = "코스피 기관 순매수"
    plain = nr.search_financial_news(query, top_k=3, prefer_recent=False)
    with_original = nr.search_financial_news(query, top_k=3, prefer_recent=False, original_query=query)

    assert ids(plain) == ids(with_original)
    assert all("cause_adjustment" not in a for a in with_original)
    assert all("source_tier_adjustment" not in a for a in with_original)


def test_relation_search_preserves_expanded_query_and_appends_only_missing_subjects():
    # 이미 두 대상(환율·물가)이 들어 있으면 확장 검색어(원달러·수입물가 등)를 그대로 보존한다.
    query, subjects = nr.relation_search("최근 원달러 환율 수입물가", "환율 상승과 물가")
    assert query == "최근 원달러 환율 수입물가"
    assert subjects == ["환율", "물가"]

    # 두 대상 중 하나가 누락됐을 때만 기존 확장어를 유지한 채 누락 대상을 뒤에 보강한다.
    appended, subjects = nr.relation_search("최근 원달러 환율 급등 외환시장", "환율 상승과 물가")
    assert appended == "최근 원달러 환율 급등 외환시장 물가"
    assert subjects == ["환율", "물가"]

    # Holdout 관계형 질문의 확장 키워드(삼성전자·SK하이닉스, 국제 금값 등)도 덮어쓰지 않는다.
    kept, subjects = nr.relation_search(
        "달러 강세 달러인덱스 상승 국제 금값 금 시세 전망",
        "달러 상승과 금값의 관계",
    )
    assert kept == "달러 강세 달러인덱스 상승 국제 금값 금 시세 전망"
    assert subjects == ["달러", "금값"]


@pytest.mark.parametrize("question", ["최근 원·달러 환율이 오른 이유", "성장주와 가치주"])
def test_relation_search_keeps_the_existing_query_for_other_intents(question):
    assert nr.relation_search("기존 검색어", question) == ("기존 검색어", [])


def test_relation_reranking_promotes_a_direct_explanation_without_dropping_candidates(monkeypatch):
    class FakeEmbedding:
        def encode(self, texts):
            return np.ones((len(texts), 1))

    monkeypatch.setattr(nr, "load_embedding_model", FakeEmbedding)
    different_subject = {
        "title": "항공주, 환율과 물가 영향 분석",
        "summary": "환율 상승 때문에 수입물가가 상승했다.",
    }
    reversed_direction = {
        "title": "물가 압력이 환율에 미친 영향",
        "summary": "물가 상승 때문에 환율이 올랐다.",
    }
    explanation = {
        "title": "수입물가 상승, 환율 전가 경로",
        "summary": "환율이 급등하면서 원자재 가격이 올라 물가가 상승했다.",
    }
    articles = [different_subject, reversed_direction, explanation]

    results = nr.rerank_relation_articles(articles, "환율 상승과 물가", ["환율", "물가"])

    assert results == [explanation, different_subject, reversed_direction]
    assert nr.rerank_relation_articles(results, "환율 상승과 물가", ["환율", "물가"]) == results
