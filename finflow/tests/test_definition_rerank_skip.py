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


def terms(rows: list[dict]) -> list[str]:
    return [row["term"] for row in rows]


def test_shorter_term_inside_longer_term_is_not_counted():
    candidates = [candidate("금리", 0.1), candidate("기준금리", 0.2), candidate("환율", 0.3)]

    assert terms(rag.single_exact_term("기준금리가 뭐야?", candidates)) == ["기준금리"]


def test_abbreviation_term_beats_its_substring():
    candidates = [candidate("물가지수", 0.1), candidate("소비자물가지수(CPI)", 0.2)]

    matches = rag.single_exact_term("소비자물가지수(CPI)는 무엇을 측정하나요?", candidates)

    assert terms(matches) == ["소비자물가지수(CPI)"]


def test_two_separate_terms_are_not_a_single_match():
    candidates = [candidate("기준금리", 0.1), candidate("시장금리", 0.2), candidate("금리", 0.3)]

    assert rag.single_exact_term("기준금리와 시장금리는 무엇인가요?", candidates) == []


def test_short_term_named_separately_is_counted():
    candidates = [candidate("금리", 0.1), candidate("기준금리", 0.2)]

    assert rag.single_exact_term("금리와 기준금리는 무엇인가요?", candidates) == []


def test_term_inside_another_word_is_not_a_match():
    candidates = [candidate("금리", 0.1), candidate("환율", 0.2)]

    assert rag.single_exact_term("금리스왑이란 무엇인가요?", candidates) == []


def test_multi_word_term_beats_its_last_word():
    candidates = [candidate("물가지수", 0.1), candidate("소비자 물가지수", 0.2)]

    matches = rag.single_exact_term("소비자 물가지수는 무엇인가요?", candidates)

    assert terms(matches) == ["소비자 물가지수"]


@pytest.mark.parametrize(
    "question",
    ["듀레이션이란 무엇인가요?", "듀레이션은 무엇인가요?", "듀레이션 뜻", "채권의 듀레이션이란?"],
)
def test_term_followed_by_particle_is_a_match(question):
    assert terms(rag.single_exact_term(question, CANDIDATES)) == ["듀레이션"]


def test_no_exact_term_is_not_a_match():
    assert rag.single_exact_term("채권 만기 민감도란?", CANDIDATES) == []


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("듀레이션이란 무엇인가요?", True),
        ("채권의 듀레이션이란 무엇이고 어떻게 해석하나요?", True),
        ("기준금리가 뭐야?", True),
        ("기준금리 뜻 알려줘", True),
        ("소비자물가지수(CPI)는 무엇을 측정하나요?", True),
        # 원인·관계
        ("코스피가 떨어진 이유는?", False),
        ("환율과 물가의 관계", False),
        # 시점·사건
        ("오늘 한국은행 기준금리 결정 내용은 무엇인가요?", False),
        ("최근 기준금리는 무엇인가요?", False),
        ("이번 달 소비자물가지수는 무엇을 보여주나요?", False),
        ("2024년 기준금리 결정은 무엇이었나요?", False),
        # 비교·복합
        ("기준금리와 시장금리의 차이는 무엇인가요?", False),
        ("고정금리와 변동금리를 비교하면 무엇이 다른가요?", False),
        ("듀레이션 및 볼록성의 의미", False),
    ],
)
def test_is_definition_question(question, expected):
    assert rag.is_definition_question(question) is expected


@pytest.mark.parametrize(
    "question",
    [
        "오늘 한국은행 기준금리 결정 내용은 무엇인가요?",
        "기준금리와 시장금리의 차이는 무엇인가요?",
    ],
)
def test_time_and_comparison_questions_are_reranked(monkeypatch, pipeline, question):
    rate_candidates = [candidate("기준금리", 0.1), candidate("금리", 0.2), candidate("시장금리", 0.3)]
    monkeypatch.setattr(rag, "search_financial_terms", lambda **kwargs: list(rate_candidates))

    result = rag.ask_finflow(question)

    assert len(pipeline["rerank"]) == 1
    assert result["rerank_info"]["skipped"] is False


@pytest.mark.parametrize(
    ("question", "terms_found"),
    [
        # 짧은 용어가 따로 나오면 두 용어로 보고 재정렬한다.
        ("금리와 기준금리는 무엇인가요?", ["금리", "기준금리"]),
        # 질문의 대상(금리스왑)이 후보에 없고 다른 단어 속 일치뿐이면 재정렬한다.
        ("금리스왑이란 무엇인가요?", ["금리", "환율"]),
    ],
)
def test_ambiguous_matches_fall_back_to_rerank(monkeypatch, pipeline, question, terms_found):
    found = [candidate(term, 0.1 * (order + 1)) for order, term in enumerate(terms_found)]
    monkeypatch.setattr(rag, "search_financial_terms", lambda **kwargs: list(found))

    result = rag.ask_finflow(question)

    assert pipeline["rerank"] == [question]
    assert result["rerank_info"]["skipped"] is False


def test_single_term_definition_drops_substring_term(monkeypatch, pipeline):
    rate_candidates = [candidate("금리", 0.1), candidate("기준금리", 0.2), candidate("환율", 0.3)]
    monkeypatch.setattr(rag, "search_financial_terms", lambda **kwargs: list(rate_candidates))

    result = rag.ask_finflow("기준금리가 뭐야?")

    assert pipeline["rerank"] == []
    assert result_terms(result) == ["기준금리"]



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
