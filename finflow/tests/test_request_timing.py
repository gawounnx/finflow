"""질문별 단계 시간 로그가 Cloud Run에서 찾기 쉬운 한 줄 JSON인지 확인한다."""

from __future__ import annotations

import json

from src import request_timing


def parse_log_line(output: str) -> dict:
    lines = [line for line in output.splitlines() if line.startswith(request_timing.LOG_PREFIX)]
    assert len(lines) == 1
    return json.loads(lines[0][len(request_timing.LOG_PREFIX):])


def test_success_log_is_one_json_line(capsys):
    timings = {"query_analysis": 812.3, "news_search": 40.0, "answer_first_chunk_at": 9000.5, "total": 12000.0}

    request_timing.log_question_timings("ok", timings, question_length=12, reference_count=3, news_count=5)

    record = parse_log_line(capsys.readouterr().out)
    assert record == {
        "outcome": "ok",
        "question_length": 12,
        "reference_count": 3,
        "news_count": 5,
        "timings_ms": timings,
    }


def test_error_without_timings_still_logs(capsys):
    request_timing.log_question_timings("error", None, question_length=4, error_type="GeminiTimeoutError")

    record = parse_log_line(capsys.readouterr().out)
    assert record["outcome"] == "error"
    assert record["error_type"] == "GeminiTimeoutError"
    assert record["timings_ms"] == {}


def test_timing_properties_are_flat_numbers():
    assert request_timing.timing_properties({"term_search": 31.2, "total": 900.0}) == {
        "term_search_ms": 31.2,
        "total_ms": 900.0,
    }
    assert request_timing.timing_properties(None) == {}
