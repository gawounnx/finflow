"""원인 질문 답변 규칙과 측정 도구 테스트(#101). 모두 오프라인."""

from __future__ import annotations

import json

import pytest

from scripts.rag.cause_grounding import cause_questions, judge, parse_judgement, score
from src.prompt import CAUSE_QUESTION_RULES, build_rag_prompt


def test_cause_question_prompt_carries_cause_rules():
    prompt = build_rag_prompt("외국인 순매도가 이어지는 이유", [], [])

    assert CAUSE_QUESTION_RULES in prompt
    assert "일반적으로는" in prompt
    # 근거가 있는 원인까지 흐리게 말하지 않도록(과잉 유보 방지)
    assert "빠짐없이" in prompt


def test_non_cause_prompt_is_unchanged():
    prompt = build_rag_prompt("기준금리가 뭐야?", [], [])

    assert "[원인 질문 규칙]" not in prompt
    assert "권유하지 마세요.\n\n[답변 작성 방식]" in prompt


def test_cause_questions_dedupe_and_skip_non_cause():
    cases = [
        {"question": "이번 주 코스피 변동 원인"},
        {"question": "환율 상승과 물가"},
        {"question": "이번 주 코스피 변동 원인"},
    ]
    assert cause_questions(cases) == ["이번 주 코스피 변동 원인"]


def test_parse_judgement_rejects_unknown_type():
    with pytest.raises(ValueError):
        parse_judgement('{"claims": [{"sentence": "a", "type": "maybe"}], "states_insufficient": false}')


def row(answer: str) -> dict:
    return {"question": "외국인 순매도가 이어지는 이유", "attempt": 1, "answer": answer,
            "sources": [], "news_sources": [{"title": "기사", "summary": "외국인 자금 이탈"}]}


def test_judge_and_score_count_unsupported_answers():
    verdicts = iter([
        {"claims": [{"sentence": "주요 원인은 환차손 우려 때문입니다", "type": "unsupported"},
                    {"sentence": "기사에 따르면 환율 변동성이 변수", "type": "news"}],
         "states_insufficient": False},
        {"claims": [{"sentence": "일반적으로는 환차손을 우려해 팔기도 합니다", "type": "general"}],
         "states_insufficient": True},
    ])
    runs = {"as_of": "2026-12-07T12:03:35+09:00", "runs": [row("a"), row("b")]}

    judged = judge(runs, lambda prompt: json.dumps(next(verdicts), ensure_ascii=False))
    summary = score(judged)

    assert summary["judge_errors"] == 0
    assert summary["overall"]["answers"] == 2
    assert summary["overall"]["answers_with_unsupported"] == 1
    assert summary["overall"]["general_claims"] == 1
    assert summary["overall"]["news_claims_mean"] == 0.5
    assert summary["overall"]["states_insufficient"] == 1


def test_judge_records_error_after_two_bad_responses():
    judged = judge({"as_of": "x", "runs": [row("a")]}, lambda prompt: "not json")

    assert judged["judged"][0]["verdict"] is None
    assert score(judged)["judge_errors"] == 1
