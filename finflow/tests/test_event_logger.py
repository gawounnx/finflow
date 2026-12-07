"""utils/event_logger.py 백그라운드 전송 테스트. 실제 수집 서버 호출 없음."""

from __future__ import annotations

import json
import queue
import time
from types import SimpleNamespace

import pytest

import utils.event_logger as event_logger


@pytest.fixture
def fresh_sender(monkeypatch):
    """테스트마다 빈 대기열과 새 전송 스레드를 쓴다."""
    monkeypatch.setattr(event_logger, "_pending", queue.Queue(maxsize=event_logger.MAX_PENDING_EVENTS))
    monkeypatch.setattr(event_logger, "_worker", None)
    posted: list[dict] = []
    return posted


def fake_post(posted, delay=0.0, fail_first=False):
    calls = {"n": 0}

    def post(url, json, timeout):
        calls["n"] += 1
        if fail_first and calls["n"] == 1:
            raise RuntimeError("예상 못 한 오류")
        time.sleep(delay)
        posted.append(json)
        return SimpleNamespace(ok=True, status_code=200, text="ok")

    return post


def test_send_event_returns_without_waiting_for_collector(fresh_sender, monkeypatch):
    monkeypatch.setattr(event_logger.requests, "post", fake_post(fresh_sender, delay=1.0))

    started = time.perf_counter()
    assert event_logger.send_event("record_search", "s1") is True
    assert event_logger.send_event("data_loaded", "s1") is True
    elapsed = time.perf_counter() - started

    assert elapsed < 0.1
    assert event_logger.flush(timeout=5)
    assert [p["event_type"] for p in fresh_sender] == ["record_search", "data_loaded"]


def test_payload_fields_are_kept(fresh_sender, monkeypatch):
    monkeypatch.setattr(event_logger.requests, "post", fake_post(fresh_sender))

    event_logger.send_event("page_view", "s1", page="finflow-home", properties={"app": "finflow"})
    event_logger.flush(timeout=5)

    payload = fresh_sender[0]
    assert payload["session_id"] == "s1" and payload["page"] == "finflow-home"
    assert payload["properties"] == {"app": "finflow"} and payload["occurred_at"]


def test_sender_survives_unexpected_error(fresh_sender, monkeypatch):
    monkeypatch.setattr(event_logger.requests, "post", fake_post(fresh_sender, fail_first=True))

    event_logger.send_event("first", "s1")
    event_logger.send_event("second", "s1")

    assert event_logger.flush(timeout=5)
    assert [p["event_type"] for p in fresh_sender] == ["second"]


def test_full_queue_drops_new_events_without_blocking(fresh_sender, monkeypatch):
    monkeypatch.setattr(event_logger, "_pending", queue.Queue(maxsize=2))
    monkeypatch.setattr(event_logger, "_ensure_worker", lambda: None)  # 전송하지 않아 대기열이 찬다.

    assert event_logger.send_event("a", "s1") is True
    assert event_logger.send_event("b", "s1") is True
    started = time.perf_counter()
    assert event_logger.send_event("c", "s1") is False
    assert time.perf_counter() - started < 0.1


def test_flush_reports_timeout_when_collector_is_slow(fresh_sender, monkeypatch):
    monkeypatch.setattr(event_logger.requests, "post", fake_post(fresh_sender, delay=0.5))

    event_logger.send_event("slow", "s1")

    assert event_logger.flush(timeout=0.05) is False
    assert event_logger.flush(timeout=5) is True


def test_send_event_writes_one_json_line_for_the_log_sink(fresh_sender, monkeypatch, capsys):
    monkeypatch.setattr(event_logger.requests, "post", fake_post(fresh_sender))

    event_logger.send_event(
        "record_search", "session-1", page="finflow-search",
        properties={"question_length": 12}, automated=True,
    )
    assert event_logger.flush(timeout=5)

    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert len(lines) == 1
    record = json.loads(lines[0])
    # 로그 싱크 필터(jsonPayload.log_type="finflow_event")와 맞아야 BigQuery로 간다.
    assert record["log_type"] == event_logger.EVENT_LOG_TYPE == "finflow_event"
    assert set(record) == {
        "log_type", "message", "event_type", "session_id", "page",
        "properties", "occurred_at", "automated", "internal_device",
    }
    assert record["event_type"] == "record_search"
    assert record["properties"] == {"question_length": 12}
    assert record["automated"] is True
    assert record["internal_device"] is False   # 기본값. 집계 뷰는 없거나 False면 외부 방문으로 센다.
    # 수집 서버로 보내는 형식은 바꾸지 않는다.
    assert "automated" not in fresh_sender[0] and "log_type" not in fresh_sender[0]
    assert "internal_device" not in fresh_sender[0]


def test_log_line_is_written_even_when_queue_is_full(fresh_sender, monkeypatch, capsys):
    monkeypatch.setattr(event_logger, "_pending", queue.Queue(maxsize=1))
    event_logger._pending.put_nowait({"event_type": "x"})
    monkeypatch.setattr(event_logger, "_ensure_worker", lambda: None)

    assert event_logger.send_event("page_view", "session-2") is False

    out = capsys.readouterr().out
    assert '"event_type": "page_view"' in out
