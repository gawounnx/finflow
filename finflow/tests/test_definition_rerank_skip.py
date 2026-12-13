"""정의형 질문의 재정렬 생략과 호출별 사고 수준을 Gemini 없이 검증한다."""

import pytest

from src import llm, rag


def candidate(term: str, distance: float) -> dict:
    return {
        "term": term,
        "document": f"{term} 정의",
        "distance": distance,
        "metadata": {"term": term, "term_id": term},
    }


CANDIDATES = [
    candidate("금리스왑", 0.10),
    candidate("듀레이션", 0.12),
    candidate("본드포워드거래", 0.20),
]


@pytest.fixture
def pipeline(monkeypatch):
    """외부 호출을 가짜로 바꾸고, 재정렬·답변 호출 인자를 기록한다."""
    calls: dict[str, list] = {"rerank": [], "answer": []}

    monkeypatch.setattr(rag, "analyze_user_query", lambda query: {
        "financial_term_query": query,
        "financial_term_queries": [],
        "news_query": query,
        "used_fallback": False,
    })
    monkeypatch.setattr(rag, "search_financial_terms", lambda **kwargs: list(CANDIDATES))
    monkeypatch.setattr(rag, "search_financial_news", lambda *args, **kwargs: [])

    def fake_rerank(query, candidates, top_k):
        calls["rerank"].append(query)
        return {"results": candidates[:top_k], "reason": "재정렬", "used_fallback": False}

    def fake_answer(prompt, **kwargs):
        calls["answer"].append(kwargs)
        return "답변"

    monkeypatch.setattr(rag, "rerank_financial_terms", fake_rerank)
    monkeypatch.setattr(rag, "generate_answer", fake_answer)
    return calls


def result_terms(result: dict) -> list[str]:
    return [row["term"] for row in result["sources"]]


def test_exact_definition_keeps_only_matched_terms(pipeline):
    result = rag.ask_finflow("채권의 듀레이션이란 무엇이고 어떻게 해석하나요?")

    assert pipeline["rerank"] == []
    assert result_terms(result) == ["듀레이션"]
    assert result["rerank_info"]["skipped"] is True


def test_definition_without_exact_match_is_reranked(pipeline):
    result = rag.ask_finflow("채권 만기 민감도란 무엇인가요?")

    assert len(pipeline["rerank"]) == 1
    assert result["rerank_info"]["skipped"] is False


def test_cause_question_is_reranked_even_with_exact_term(pipeline):
    rag.ask_finflow("듀레이션이 길어진 이유는 무엇인가요?")

    assert len(pipeline["rerank"]) == 1


def test_skip_can_be_turned_off(monkeypatch, pipeline):
    monkeypatch.setattr(rag, "SKIP_RERANK_FOR_EXACT_DEFINITION", False)

    rag.ask_finflow("듀레이션이란?")

    assert len(pipeline["rerank"]) == 1


def test_longer_exact_term_comes_first():
    candidates = [candidate("금리", 0.1), candidate("기준금리", 0.2), candidate("환율", 0.3)]

    matches = rag.exact_term_matches("기준금리란 무엇인가요?", candidates)

    assert [row["term"] for row in matches] == ["기준금리", "금리"]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("듀레이션이란 무엇인가요?", True),
        ("기준금리 뜻 알려줘", True),
        ("코스피가 떨어진 이유는?", False),
        ("환율과 물가의 관계", False),
    ],
)
def test_is_definition_question(question, expected):
    assert rag.is_definition_question(question) is expected


def test_answers_use_low_thinking_by_default(pipeline):
    rag.ask_finflow("듀레이션이란?")
    rag.ask_finflow("이번 주 코스피 변동 원인은?")

    assert llm.ANSWER_THINKING_LEVEL == "low"
    assert llm.DEFINITION_ANSWER_THINKING_LEVEL == "low"
    assert pipeline["answer"] == [{"thinking_level": "low"}, {"thinking_level": "low"}]


def test_default_answer_level_sends_no_thinking_argument(monkeypatch, pipeline):
    monkeypatch.setattr(llm, "ANSWER_THINKING_LEVEL", None)

    rag.ask_finflow("이번 주 코스피 변동 원인은?")

    assert pipeline["answer"] == [{}]
