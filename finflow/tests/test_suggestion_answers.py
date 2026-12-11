"""Local CLI, generation-safe storage, and app hit/miss behavior for #91."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import chromadb
import pytest
from streamlit.testing.v1 import AppTest

from conftest import PROJECT_ROOT, make_chroma
from scripts.rag import precompute_suggestions
from src import llm, news_snapshot, rag, request_timing, suggestion_answers
from src.suggestions import SUGGESTIONS
from utils import event_logger


def answer_result(question: str) -> dict:
    return {
        "query": question,
        "answer": "기준금리를 설명한 예시 답변입니다.",
        "sources": [{"term": "기준금리", "document": "금융용어 근거"}],
        "news_sources": [{
            "title": "통화정책방향", "source": "bok.or.kr", "original_url": "https://www.bok.or.kr/example",
            "summary": "기사 근거",
        }],
        "query_analysis": {"intent": "정의"},
        "rerank_info": {"reason": "일치하는 용어"},
        "timings_ms": {"answer_generation": 700.0, "total": 1000.0},
    }


@pytest.fixture
def generated_cache(isolated, tmp_path, monkeypatch):
    _, chroma = isolated
    make_chroma(chroma, terms=3, news=2)
    path = tmp_path / "suggestion_answers.json"
    monkeypatch.setenv("FINFLOW_SUGGESTION_CACHE_PATH", str(path))
    calls = []

    def generate(question):
        calls.append(question)
        if question == SUGGESTIONS[1].question:
            raise TimeoutError("offline timeout")
        return answer_result(question)

    monkeypatch.setattr(rag, "ask_finflow", generate)
    monkeypatch.setattr(precompute_suggestions.time, "sleep", lambda _: None)
    assert precompute_suggestions.main([]) == 0
    # The fixture corpus passes the definition/comparison cases and fails the existing news-count rules.
    assert calls == [
        SUGGESTIONS[0].question,
        SUGGESTIONS[1].question,
        SUGGESTIONS[1].question,
        SUGGESTIONS[1].question,
        SUGGESTIONS[5].question,
    ]
    return path


def test_cli_stores_full_results_for_successful_questions(generated_cache: Path):
    status = news_snapshot.sync_latest_news_snapshot()
    generation = suggestion_answers.snapshot_generation(status)
    cache = json.loads(generated_cache.read_text())
    assert cache["snapshot_generation"] == generation
    assert cache["pipeline_version"] == suggestion_answers.pipeline_version()
    assert set(cache["answers"]) == {SUGGESTIONS[0].question_id, SUGGESTIONS[5].question_id}
    saved = suggestion_answers.lookup_answer(SUGGESTIONS[0].question_id, generation)
    assert saved is not None
    assert saved.result == answer_result(SUGGESTIONS[0].question)
    assert saved.generated_at.utcoffset() is not None
    assert saved.snapshot_updated_at == status.updated_at


def test_cli_writes_all_six_answers_and_reloads_them(isolated, tmp_path, monkeypatch):
    _, chroma = isolated
    make_chroma(chroma, terms=3)
    collection = chromadb.PersistentClient(path=str(chroma)).get_collection("financial_news")
    published_at = datetime.now(timezone.utc).isoformat()
    collection.add(
        ids=[f"news-{index}" for index in range(100)],
        documents=["코스피·반도체·환율 근거 기사"] * 100,
        metadatas=[{"title": "코스피·반도체·환율 뉴스", "published_at": published_at}] * 100,
        embeddings=[[0.1, 0.2, 0.3, 0.4]] * 100,
    )
    path = tmp_path / "suggestion_answers.json"
    calls = []

    def generate(question):
        calls.append(question)
        return answer_result(question)

    monkeypatch.setattr(rag, "ask_finflow", generate)
    assert precompute_suggestions.main(["--output", str(path)]) == 0
    assert calls == [item.question for item in SUGGESTIONS]
    generation = suggestion_answers.snapshot_generation(news_snapshot.sync_latest_news_snapshot())
    for item in SUGGESTIONS:
        saved = suggestion_answers.lookup_answer(item.question_id, generation, path=path)
        assert saved is not None
        assert saved.result == answer_result(item.question)


def test_cache_key_survives_copy_edits_but_detects_changed_suggestions():
    original = suggestion_answers.suggestion_list_hash(SUGGESTIONS)
    renamed = (replace(SUGGESTIONS[0], question="기준금리를 쉽게 설명해 줘"), *SUGGESTIONS[1:])
    assert suggestion_answers.suggestion_list_hash(renamed) == original
    assert suggestion_answers.suggestion_list_hash(renamed[1:]) != original


def test_pipeline_version_changes_when_model_changes(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-flash-latest")
    first = suggestion_answers.pipeline_version()
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-pro")
    second = suggestion_answers.pipeline_version()
    assert first != second


def test_generation_attempts_all_six_when_one_question_times_out():
    calls = []
    sleeps = []

    def generate(question):
        calls.append(question)
        if question == SUGGESTIONS[1].question:
            raise TimeoutError("offline timeout")
        return answer_result(question)

    answers = precompute_suggestions.generate_answers(generate, set(), sleep=sleeps.append)

    assert calls.count(SUGGESTIONS[1].question) == precompute_suggestions.DEFAULT_MAX_ATTEMPTS
    assert sleeps == [2.0, 4.0]
    assert set(answers) == {item.question_id for item in SUGGESTIONS if item != SUGGESTIONS[1]}


def test_generation_retries_504_and_recovers_with_exponential_backoff():
    attempts = {}
    sleeps = []

    def generate(question):
        attempts[question] = attempts.get(question, 0) + 1
        if question == SUGGESTIONS[0].question and attempts[question] < 3:
            raise RuntimeError("Gemini 답변 생성 중 오류가 발생했습니다: 504 DEADLINE_EXCEEDED")
        if question == SUGGESTIONS[2].question and attempts[question] == 1:
            raise llm.GeminiTimeoutError("timeout")
        return answer_result(question)

    answers = precompute_suggestions.generate_answers(generate, set(), sleep=sleeps.append)

    assert set(answers) == {item.question_id for item in SUGGESTIONS}
    assert attempts[SUGGESTIONS[0].question] == 3
    assert attempts[SUGGESTIONS[2].question] == 2
    assert sleeps == [2.0, 4.0, 2.0]


def test_generation_does_not_retry_permanent_errors():
    attempts = {}
    sleeps = []

    def generate(question):
        attempts[question] = attempts.get(question, 0) + 1
        if question == SUGGESTIONS[0].question:
            raise RuntimeError("Gemini 답변 생성 중 오류가 발생했습니다: 402 RESOURCE_EXHAUSTED")
        if question == SUGGESTIONS[1].question:
            raise ValueError("bad prompt")
        return answer_result(question)

    answers = precompute_suggestions.generate_answers(generate, set(), sleep=sleeps.append)

    assert attempts[SUGGESTIONS[0].question] == 1
    assert attempts[SUGGESTIONS[1].question] == 1
    assert sleeps == []
    assert set(answers) == {item.question_id for item in SUGGESTIONS[2:]}


@pytest.mark.parametrize(
    "state",
    [
        "hit",
        "missing_answer",
        "other_generation",
        "other_pipeline_version",
        "missing_file",
        "bad_file",
        "read_error",
    ],
)
def test_app_renders_saved_or_realtime_answer(generated_cache, state, monkeypatch):
    index = 1 if state == "missing_answer" else 0
    if state == "other_generation":
        payload = json.loads(generated_cache.read_text())
        payload["snapshot_generation"] = "different"
        suggestion_answers.write_cache(generated_cache, payload)
    if state == "other_pipeline_version":
        payload = json.loads(generated_cache.read_text())
        payload["pipeline_version"] = "stale-pipeline-version"
        suggestion_answers.write_cache(generated_cache, payload)
    if state == "missing_file":
        generated_cache.unlink()
    if state == "bad_file":
        generated_cache.write_text("{")
    if state == "read_error":
        read_text = Path.read_text

        def read_with_error(path, *args, **kwargs):
            if path == generated_cache:
                raise PermissionError("cache read denied")
            return read_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", read_with_error)

    calls = []
    events = []
    logs = []

    def realtime(question, **callbacks):
        calls.append(question)
        return {**answer_result(question), "answer": "실시간 응답입니다."}

    monkeypatch.setattr(rag, "ask_finflow", realtime)
    monkeypatch.setattr(event_logger, "send_event", lambda **event: events.append(event))
    monkeypatch.setattr(request_timing, "log_question_timings", lambda *args, **fields: logs.append((args, fields)))
    monkeypatch.chdir(PROJECT_ROOT)
    app = AppTest.from_file(str(PROJECT_ROOT / "app_ui.py"), default_timeout=120).run()
    app.button(key=f"suggestion_{index}").click().run()
    assert not app.exception

    hit = state == "hit"
    assert calls == ([] if hit else [SUGGESTIONS[index].question])
    loaded = next(event["properties"] for event in events if event["event_type"] == "data_loaded")
    recorded = next(event["properties"] for event in events if event["event_type"] == "record_search")
    assert recorded["precomputed"] is hit
    assert loaded["answer_source"] == ("precomputed" if hit else "realtime")
    assert loaded["question_id"] == SUGGESTIONS[index].question_id
    assert loaded["latency_ms"] >= 0
    assert logs[0][1]["latency_ms"] == loaded["latency_ms"]
    if hit:
        assert "answer_generation_ms" not in loaded
    else:
        assert loaded["answer_generation_ms"] == 700.0
    expected_answer = "설명한 예시 답변" if hit else "실시간 응답"
    assert any(expected_answer in item.value for item in app.markdown)
    assert any("통화정책방향" in item.value for item in app.markdown)
    assert any("미리 만든 답변" in item.value for item in app.caption) is hit
    if hit:
        assert any("bok.or.kr" in item.value for item in app.markdown)
        app.run()
        assert calls == []
        app.button(key="analyze_button").click().run()
        assert calls == [SUGGESTIONS[index].question]
        assert all("미리 만든 답변" not in item.value for item in app.caption)


def test_bundle_survives_tar_extract_and_invalidates_when_chroma_changes(
    isolated, tmp_path, monkeypatch,
):
    import tarfile

    _, chroma = isolated
    make_chroma(chroma, terms=3, news=2)
    # 뉴스 Job 환경처럼 FINFLOW_BUCKET이 설정돼 있어도 --bundle은 방금 만든 로컬 DB를 사용한다.
    monkeypatch.setenv("FINFLOW_BUCKET", "dbai-2026-project")
    monkeypatch.setattr(rag, "ask_finflow", lambda question: answer_result(question))

    assert precompute_suggestions.main(["--bundle"]) == 0
    bundled = chroma / suggestion_answers.BUNDLED_FILENAME
    assert bundled.exists()

    archive_path = tmp_path / "latest.tar.gz"
    with tarfile.open(archive_path, mode="w:gz") as archive:
        archive.add(chroma, arcname="chroma")

    extracted_root = tmp_path / "extracted" / "1796999999999999"
    extracted_root.mkdir(parents=True)
    with tarfile.open(archive_path, mode="r:gz") as archive:
        news_snapshot._safe_extract(archive, extracted_root)

    extracted_chroma = extracted_root / "chroma"
    news_snapshot._activate_snapshot(extracted_chroma)
    monkeypatch.setattr(news_snapshot, "_current_generation", "1796999999999999")

    saved = suggestion_answers.lookup_answer(SUGGESTIONS[0].question_id, "1796999999999999")
    assert saved is not None
    assert saved.result == answer_result(SUGGESTIONS[0].question)

    # 스냅샷 DB 내용이 바뀌면 번들 파일이 남아 있어도 캐시 미스로 처리한다.
    collection = chromadb.PersistentClient(path=str(extracted_chroma)).get_collection("financial_news")
    collection.add(
        ids=["news-extra"],
        documents=["새로 추가된 기사"],
        embeddings=[[0.5, 0.5, 0.5, 0.5]],
    )
    from chromadb.api.client import SharedSystemClient

    SharedSystemClient.clear_system_cache()
    assert suggestion_answers.lookup_answer(SUGGESTIONS[0].question_id, "1796999999999999") is None


def test_bundle_removes_stale_cache_when_all_questions_fail(isolated, monkeypatch):
    _, chroma = isolated
    make_chroma(chroma, terms=3, news=2)
    bundled = chroma / suggestion_answers.BUNDLED_FILENAME
    bundled.write_text('{"stale": true}', encoding="utf-8")

    def fail_permanently(question):
        raise ValueError("forced failure")

    monkeypatch.setattr(rag, "ask_finflow", fail_permanently)
    assert precompute_suggestions.main(["--bundle"]) == 0
    assert not bundled.exists()


def test_news_pipeline_continues_upload_when_precompute_fails(tmp_path, monkeypatch, capsys):
    import subprocess
    from scripts.pipelines import run_news_pipeline

    stale_cache = tmp_path / "suggestion_answers.json"
    stale_cache.write_text('{"stale": true}', encoding="utf-8")
    monkeypatch.setattr(run_news_pipeline, "BUNDLED_SUGGESTION_CACHE", stale_cache)

    executed = []

    def fake_run(cmd, cwd=None, check=False):
        executed.append(cmd)
        if "-m" in cmd and "scripts.rag.precompute_suggestions" in cmd:
            raise subprocess.CalledProcessError(returncode=1, cmd=cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(run_news_pipeline.subprocess, "run", fake_run)
    run_news_pipeline.main()

    assert not stale_cache.exists()
    out = capsys.readouterr().out
    assert '"severity": "WARNING"' in out
    assert "[예시 답변 사전 생성]" in out
    # 사전 생성은 업로드 직전에 호출되고, 실패해도 업로드 및 이후 점검 단계까지 끝까지 실행된다.
    upload_idx = next(i for i, cmd in enumerate(executed) if cmd[-1].endswith("upload_chroma_snapshot.py"))
    precompute_idx = next(i for i, cmd in enumerate(executed) if "scripts.rag.precompute_suggestions" in cmd)
    check_idx = next(i for i, cmd in enumerate(executed) if cmd[-1].endswith("check_suggestion_evidence.py"))
    assert precompute_idx == upload_idx - 1
    assert check_idx > upload_idx
