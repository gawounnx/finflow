"""원인 질문 답변 규칙과 측정 도구 테스트(#101). 모두 오프라인."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from scripts.rag.cause_grounding import (
    cause_questions,
    judge,
    load_runs,
    missing_runs,
    parse_judgement,
    run,
    score,
    write_json,
)
from src.prompt import CAUSE_QUESTION_RULES, build_rag_prompt


def test_cause_question_prompt_carries_cause_rules():
    prompt = build_rag_prompt("외국인 순매도가 이어지는 이유", [], [])

    assert CAUSE_QUESTION_RULES in prompt
    assert "일반적으로는" in prompt
    assert "간접적으로 관련된 뉴스" in prompt
    assert "예외 없이" in prompt
    # 근거가 있는 원인까지 흐리게 말하지 않도록(과잉 유보 방지)
    assert "빠짐없이" in prompt


def test_non_cause_prompt_is_unchanged():
    prompt = build_rag_prompt("기준금리가 뭐야?", [], [])

    assert "[원인 질문 규칙]" not in prompt
    assert "권유하지 마세요.\n\n[답변 작성 방식]" in prompt


def test_long_stock_question_adds_retention_and_holding_rules(monkeypatch):
    monkeypatch.setenv("NEWS_RETENTION_DAYS", "7")
    prompt = build_rag_prompt(
        "몇달동안 예시조선 주가가 하락한 이유는 뭐야? 계속 넣어놓는 게 맞을까?",
        [],
        [{"title": "다른 시장 소식"}, {"title": "예시조선 수주 소식"}],
    )

    assert '첫 문장은 "FinFlow의 뉴스 검색 범위는 최근 7일입니다."' in prompt
    assert "가격 변동 구간과 폭, 같은 기간 공시·실적·수주 변화" in prompt
    assert "①을 만족하지 않는 기사나 그 주제는 답변과 목록 모두에서 빼세요" in prompt
    assert "질문 방향: 하락" in prompt
    assert "[뉴스 자료 2]\n제목: 예시조선 수주 소식" in prompt
    assert "원인 근거 뉴스: [N], [N] 또는 없음" in prompt
    assert "최근 관련 동향: [N], [N] 또는 없음" in prompt
    assert "참고한 뉴스: 기사 제목" not in prompt


@pytest.mark.parametrize(
    "query",
    ["최근 주가 하락 이유", "지난 7일간 하락 이유", "국채 10년물 금리가 오른 이유", "주식 30주를 보유할까?"],
)
def test_news_scope_does_not_confuse_other_numbers_with_an_explicit_long_period(monkeypatch, query):
    monkeypatch.setenv("NEWS_RETENTION_DAYS", "7")
    assert "FinFlow의 뉴스 검색 범위" not in build_rag_prompt(query, [], [])


def test_period_notice_uses_configured_retention(monkeypatch):
    monkeypatch.setenv("NEWS_RETENTION_DAYS", "10")
    assert "최근 10일입니다" in build_rag_prompt("지난 2주 동안 주가 하락 이유", [], [])
    monkeypatch.setenv("NEWS_RETENTION_DAYS", "14")
    assert "FinFlow의 뉴스 검색 범위" not in build_rag_prompt("지난 2주 동안 주가 하락 이유", [], [])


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


AS_OF = datetime.fromisoformat("2026-12-07T12:03:35+09:00")
VERDICT = json.dumps({"claims": [{"sentence": "s", "type": "news"}], "states_insufficient": False})


def test_missing_runs_skips_saved_answers():
    saved = {"runs": [{"question": "q1", "attempt": 1}, {"question": "q1", "attempt": 2}]}

    assert missing_runs(saved, ["q1", "q2"], 2) == [("q2", 1), ("q2", 2)]
    assert missing_runs(saved, ["q1"], 3) == [("q1", 3)]


def test_run_reuses_saved_answers_without_generating(tmp_path):
    out = tmp_path / "runs.json"
    write_json(out, {"as_of": AS_OF.isoformat(), "repeats": 1, "runs": [row("저장된 답변")]})

    # 새로 만들 답변이 없으면 색인도 열지 않는다(없는 경로를 줘도 된다).
    result = run(tmp_path / "no-chroma", tmp_path / "analysis.json",
                 ["외국인 순매도가 이어지는 이유"], 1, AS_OF, out)

    assert [r["answer"] for r in result["runs"]] == ["저장된 답변"]
    assert not (tmp_path / "analysis.json").exists()


def test_load_runs_refuses_other_as_of(tmp_path):
    out = tmp_path / "runs.json"
    write_json(out, {"as_of": "2026-12-01T00:00:00+09:00", "repeats": 1, "runs": []})

    with pytest.raises(ValueError):
        load_runs(out, AS_OF, 1)


def test_judge_refuses_file_without_sources():
    judged_like = {"as_of": "x", "runs": [{"question": "q", "attempt": 1, "answer": "a"}]}

    with pytest.raises(ValueError, match="근거 자료"):
        judge(judged_like, lambda prompt: VERDICT)


def test_judge_reuses_previous_verdicts_and_retries_only_failures():
    runs = {"as_of": "x", "runs": [row("a"), {**row("b"), "attempt": 2}, {**row("c"), "attempt": 3}]}
    previous = judge(runs, lambda prompt: VERDICT)
    previous["judged"][1]["verdict"] = None  # 2회차는 분류 실패였다고 치자
    runs["runs"][2]["answer"] = "c가 바뀜"     # 3회차는 답변이 달라졌다

    calls = []
    again = judge(runs, lambda prompt: calls.append(prompt) or VERDICT, previous)

    assert len(calls) == 2
    assert again["judged"][0] is previous["judged"][0]
    assert all(r["verdict"] is not None for r in again["judged"])


def test_judge_does_not_reuse_other_judge_version():
    runs = {"as_of": "x", "runs": [row("a")]}
    previous = {**judge(runs, lambda prompt: VERDICT), "judge_version": "old"}

    calls = []
    judge(runs, lambda prompt: calls.append(prompt) or VERDICT, previous)

    assert len(calls) == 1
