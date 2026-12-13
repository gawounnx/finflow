"""단계별 응답 시간 측정과 집계를 Gemini·ChromaDB 없이 검증한다."""

import json
import time
from pathlib import Path

import pytest

from scripts.rag import evaluate, latency_table
from src import rag
from src.timing import StageTimer

STAGES = ["query_analysis", "term_search", "term_rerank", "news_search", "answer_generation"]


def fake_pipeline(monkeypatch, slow_stage: str | None = None, fail_stage: str | None = None):
    """ask_finflow가 부르는 외부 호출을 가짜로 바꾼다."""

    def step(stage, value):
        def inner(*args, **kwargs):
            if stage == fail_stage:
                raise RuntimeError(f"{stage} 실패")
            if stage == slow_stage:
                time.sleep(0.03)
            return value
        return inner

    monkeypatch.setattr(rag, "analyze_user_query", step("query_analysis", {
        "financial_term_query": "기준금리", "financial_term_queries": [], "news_query": "기준금리",
        "used_fallback": False,
    }))
    monkeypatch.setattr(rag, "search_financial_terms", step("term_search", [
        {"term": "기준금리", "document": "정의", "distance": 0.1, "metadata": {"term_id": "t1"}},
    ]))
    monkeypatch.setattr(rag, "rerank_financial_terms", step("term_rerank", {
        "results": [{"rank": 1, "term": "기준금리", "document": "정의"}],
        "reason": "", "used_fallback": False,
    }))
    monkeypatch.setattr(rag, "search_financial_news", step("news_search", []))
    monkeypatch.setattr(rag, "generate_answer", step("answer_generation", "답변"))
    # 재정렬 단계 시간도 재도록 정의형 재정렬 생략을 끈다.
    monkeypatch.setattr(rag, "SKIP_RERANK_FOR_EXACT_DEFINITION", False)


def test_ask_finflow_reports_every_stage_and_total(monkeypatch):
    fake_pipeline(monkeypatch, slow_stage="term_rerank")

    timings = rag.ask_finflow("기준금리가 뭐야?")["timings_ms"]

    assert set(timings) == set(STAGES) | {"total"}
    assert timings["term_rerank"] >= 25
    assert timings["total"] >= sum(timings[name] for name in STAGES) - 1


def test_stage_timer_keeps_time_of_failed_stage():
    timer = StageTimer()
    with pytest.raises(RuntimeError):
        with timer.stage("news_search"):
            time.sleep(0.01)
            raise RuntimeError("검색 실패")

    assert timer.as_dict()["news_search"] >= 5


def make_report(timings: list[dict[str, float]]) -> dict:
    reports = [{"status": "passed", "result": {"timings_ms": t}} for t in timings]
    reports.insert(1, {"status": "error", "latency_ms": 1.0})
    return {"summary": {"latency": evaluate.summarize_latency(reports)}}


def test_failed_first_question_is_still_the_only_cold_request():
    cold_error = {"query_analysis": 900.0, "term_search": 4000.0, "total": 4900.0}
    warm = {"query_analysis": 100.0, "term_search": 50.0, "total": 150.0}
    reports = [{"status": "error", "timings_ms": cold_error}] + [
        {"status": "passed", "result": {"timings_ms": warm}}
    ] * 2

    latency = evaluate.summarize_latency(reports)

    assert latency["cold_request_ms"] == cold_error
    assert latency["warm_count"] == 2
    assert latency["warm_stages_ms"]["term_search"]["mean"] == 50.0


def test_latency_summary_separates_cold_request_and_finds_bottleneck():
    cold = {"query_analysis": 900.0, "term_rerank": 100.0, "total": 3000.0}
    warm = [{"query_analysis": 100.0, "term_rerank": 300.0, "total": 500.0}] * 3

    latency = make_report([cold, *warm])["summary"]["latency"]

    assert latency["cold_request_ms"] == cold
    assert latency["warm_count"] == 3
    assert latency["bottleneck"] == "term_rerank"
    assert latency["warm_stages_ms"]["term_rerank"]["share_of_total"] == 0.6


def test_latency_summary_is_none_without_timings():
    assert evaluate.summarize_latency([{"status": "passed", "result": {}}]) is None


def test_latency_table_compares_before_and_after(tmp_path, capsys, monkeypatch):
    before = make_report([{"term_rerank": 1.0, "total": 1.0}, {"term_rerank": 2000.0, "total": 4000.0}] * 2)
    after = make_report([{"term_rerank": 1.0, "total": 1.0}, {"term_rerank": 1000.0, "total": 3000.0}] * 2)
    paths = []
    for name, report in (("before.json", before), ("after.json", after)):
        path = tmp_path / name
        path.write_text(json.dumps(report), encoding="utf-8")
        paths.append(str(path))

    monkeypatch.setattr("sys.argv", ["latency_table.py", *paths])
    assert latency_table.main() == 0
    table = capsys.readouterr().out

    assert "| 용어 재정렬 (Gemini) |" in table and "-50%" in table
    assert "병목: **용어 재정렬 (Gemini)** → **용어 재정렬 (Gemini)**" in table


def test_failed_request_carries_stage_timings_to_evaluation_report(monkeypatch):
    fake_pipeline(monkeypatch, slow_stage="query_analysis", fail_stage="news_search")

    report = evaluate.evaluate([{"id": "q1", "question": "기준금리?"}], rag.ask_finflow)

    error_report = report["cases"][0]
    assert error_report["status"] == "error"
    assert error_report["timings_ms"]["query_analysis"] >= 25
    assert "news_search" in error_report["timings_ms"]
    assert "answer_generation" not in error_report["timings_ms"]


@pytest.mark.parametrize(("count", "p50_rank", "p95_rank"), [(4, 2, 4), (17, 9, 17), (20, 10, 19), (40, 20, 38)])
def test_percentile_uses_nearest_rank(count, p50_rank, p95_rank):
    values = list(range(1, count + 1))
    assert evaluate.percentile(values, 0.5) == p50_rank
    assert evaluate.percentile(values, 0.95) == p95_rank


def test_table_shows_when_bottleneck_moves():
    def latency(rerank, answer):
        stages = {"term_rerank": {"mean": rerank}, "answer_generation": {"mean": answer}}
        stages = {k: {**v, "p50": v["mean"], "p95": v["mean"], "share_of_total": 0.5} for k, v in stages.items()}
        stages["total"] = {"mean": rerank + answer, "p50": 0, "p95": 0, "share_of_total": 1.0}
        bottleneck = "term_rerank" if rerank > answer else "answer_generation"
        return {"cold_request_ms": None, "warm_count": 3, "warm_stages_ms": stages, "bottleneck": bottleneck}

    table = latency_table.build_table(latency(3000, 2000), latency(500, 2000))

    assert "병목: **용어 재정렬 (Gemini)** → **답변 생성 (Gemini)**" in table


def test_streaming_reports_first_chunk_time_and_same_result(monkeypatch):
    fake_pipeline(monkeypatch, slow_stage="term_rerank")

    def fake_stream(prompt, on_chunk, **kwargs):
        for piece in ("기준금리는 ", "정책금리", "입니다."):
            on_chunk(piece)
            time.sleep(0.01)
        return "기준금리는 정책금리입니다."

    monkeypatch.setattr(rag, "generate_answer_stream", fake_stream)
    monkeypatch.setattr(rag, "generate_answer", lambda **_: pytest.fail("스트리밍인데 일반 호출을 썼다"))
    pieces: list[str] = []

    result = rag.ask_finflow("기준금리가 뭐야?", on_answer_chunk=pieces.append)
    timings = result["timings_ms"]

    assert pieces == ["기준금리는 ", "정책금리", "입니다."]
    assert result["answer"] == "기준금리는 정책금리입니다."
    before_answer = sum(timings[name] for name in STAGES[:-1])
    assert before_answer - 1 <= timings["answer_first_chunk_at"] <= timings["total"]
    assert timings["answer_first_chunk_at"] < timings["total"] - 15  # 마지막 조각보다 먼저


def test_stage_timer_mark_keeps_first_time():
    timer = StageTimer()
    timer.mark("first")
    time.sleep(0.01)
    timer.mark("first")

    assert timer.as_dict()["first"] < 5


def test_sources_are_passed_before_answer_generation(monkeypatch):
    fake_pipeline(monkeypatch)
    order: list[str] = []

    def fake_stream(prompt, on_chunk, **kwargs):
        order.append("answer")
        on_chunk("답변")
        return "답변"

    monkeypatch.setattr(rag, "generate_answer_stream", fake_stream)
    shown: list = []

    def on_sources(sources, news_sources):
        order.append("sources")
        shown.append((sources, news_sources))

    result = rag.ask_finflow("기준금리가 뭐야?", on_answer_chunk=lambda piece: None, on_sources=on_sources)
    timings = result["timings_ms"]

    assert order == ["sources", "answer"]
    assert shown == [(result["sources"], result["news_sources"])]
    assert timings["sources_ready_at"] <= timings["answer_first_chunk_at"] <= timings["total"]


def test_without_callbacks_result_has_no_marks(monkeypatch):
    fake_pipeline(monkeypatch)

    timings = rag.ask_finflow("기준금리가 뭐야?")["timings_ms"]

    assert "sources_ready_at" not in timings and "answer_first_chunk_at" not in timings


def test_on_stage_reports_each_stage_in_order(monkeypatch):
    fake_pipeline(monkeypatch)
    seen: list[str] = []

    rag.ask_finflow("기준금리가 뭐야?", on_stage=seen.append)

    assert seen == STAGES


def test_app_has_progress_text_for_every_stage():
    import ast

    source = (Path(__file__).resolve().parents[1] / "app_ui.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    labels = next(
        ast.literal_eval(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(getattr(t, "id", None) == "STAGE_PROGRESS_TEXT" for t in node.targets)
    )

    assert set(labels) == set(STAGES)
