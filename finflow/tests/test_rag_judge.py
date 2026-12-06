"""scripts/rag/judge.py 오프라인 테스트. 채점기는 가짜 함수로 바꿔 외부 호출이 없다."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.rag import judge


PROJECT = Path(__file__).resolve().parents[1]


def case_report(status: str = "passed", **result_overrides) -> dict:
    result = {
        "answer": "기준금리는 한국은행이 정하는 정책금리입니다.",
        "sources": [{"rank": 1, "term": "기준금리", "similarity": 0.9, "document": "한국은행 금융통화위원회가 결정하는 금리"}],
        "news_sources": [{"rank": 1, "title": "한은, 기준금리 동결", "summary": "금통위가 동결했다", "published_at": "2026-11-26", "category": "금융", "original_url": "http://example.com/a"}],
    }
    result.update(result_overrides)
    return {
        "case": {"id": "rate", "category": "정의", "question": "기준금리가 뭐야?", "manual_review": "정책금리라는 점을 설명하는지 본다."},
        "status": status,
        "result": result,
    }


def reply(claims: list[bool], relevance: int = 5) -> str:
    return json.dumps({
        "claims": [{"claim": f"주장 {i}", "supported": value, "evidence": "1"} for i, value in enumerate(claims)],
        "relevance": relevance,
        "relevance_reason": "이유",
    }, ensure_ascii=False)


def queued(*replies: str):
    pending = list(replies)
    prompts: list[str] = []

    def fake(prompt: str) -> str:
        prompts.append(prompt)
        value = pending.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    fake.prompts = prompts
    return fake


def test_prompt_uses_same_contexts_as_answer_generation():
    prompt = judge.build_judge_prompt(case_report()["case"], case_report()["result"])

    assert "한국은행 금융통화위원회가 결정하는 금리" in prompt
    assert "요약: 금통위가 동결했다" in prompt
    assert "정책금리라는 점을 설명하는지 본다." in prompt
    assert "[채점할 답변]\n기준금리는 한국은행이 정하는 정책금리입니다." in prompt


def test_faithfulness_is_share_of_supported_claims():
    parsed = judge.parse_judgement(reply([True, True, False, True], relevance=4))

    assert parsed["faithfulness"] == 0.75
    assert parsed["claim_count"] == 4
    assert parsed["unsupported_claims"] == ["주장 2"]
    assert parsed["relevance"] == 4


def test_answer_without_claims_has_no_faithfulness():
    assert judge.parse_judgement(reply([], relevance=5))["faithfulness"] is None


def test_code_fenced_json_is_accepted():
    assert judge.parse_judgement("```json\n" + reply([True]) + "\n```")["faithfulness"] == 1.0


@pytest.mark.parametrize("bad", [
    '{"claims": [], "relevance": 6}',
    '{"claims": [], "relevance": "5"}',
    '{"claims": [], "relevance": true}',
    '{"claims": [{"claim": "x", "supported": "yes"}], "relevance": 3}',
    '{"claims": "none", "relevance": 3}',
    "채점할 수 없습니다",
])
def test_malformed_judgement_is_rejected(bad):
    with pytest.raises(ValueError):
        judge.parse_judgement(bad)


def test_repeats_average_and_spread():
    fake = queued(reply([True, True]), reply([True, False]), reply([True, True], relevance=3))

    report = judge.judge_report({"cases": [case_report()]}, fake, repeats=3)
    case = report["cases"][0]

    assert len(fake.prompts) == 3 and len(set(fake.prompts)) == 1
    assert case["faithfulness"] == round((1 + 0.5 + 1) / 3, 4)
    assert case["faithfulness_spread"] == 0.5
    assert case["relevance"] == round((5 + 5 + 3) / 3, 4)
    assert case["relevance_spread"] == 2
    assert report["summary"]["mean_faithfulness"] == case["faithfulness"]


def test_judge_failure_is_recorded_not_scored_as_zero():
    fake = queued(RuntimeError("Gemini 오류"), "JSON 아님", reply([True]))

    report = judge.judge_report({"cases": [case_report()]}, fake, repeats=3)
    case = report["cases"][0]

    assert case["errors"] == 2
    assert case["faithfulness"] == 1.0
    assert report["summary"]["cases_with_judge_errors"] == 1


def test_error_cases_are_skipped():
    report = judge.judge_report({"cases": [case_report(), case_report(status="error")]}, queued(reply([True])), repeats=1)

    assert report["summary"]["judged_cases"] == 1
    assert report["summary"]["skipped_error_cases"] == 1


def test_repeats_must_be_positive():
    with pytest.raises(ValueError):
        judge.judge_report({"cases": []}, queued(), repeats=0)


@pytest.mark.parametrize("content", ["{", '{"summary": {}}'])
def test_cli_rejects_bad_report(tmp_path, content):
    path = tmp_path / "report.json"
    path.write_text(content, encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, "-m", "scripts.rag.judge", str(path)],
        cwd=PROJECT, capture_output=True, text=True,
    )

    assert completed.returncode == 2


def test_gemini_judge_sets_per_call_timeout(monkeypatch):
    from types import SimpleNamespace

    from src import llm

    calls = []

    def generate_content(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(text=" {\"claims\": [], \"relevance\": 5} ")

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    monkeypatch.setattr(llm, "load_gemini_client", lambda: client)

    assert judge.gemini_judge("채점해 주세요") == '{"claims": [], "relevance": 5}'
    assert calls[0]["config"].http_options.timeout == judge.JUDGE_TIMEOUT_MS


def test_gemini_judge_rejects_empty_reply(monkeypatch):
    from types import SimpleNamespace

    from src import llm

    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_: SimpleNamespace(text="")))
    monkeypatch.setattr(llm, "load_gemini_client", lambda: client)

    with pytest.raises(RuntimeError):
        judge.gemini_judge("채점해 주세요")
