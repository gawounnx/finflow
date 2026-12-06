"""첫 화면 단계별 시간 로그(src/startup_timing.py) 테스트. 외부 호출 없음."""

from __future__ import annotations

import json

import pytest
from streamlit.testing.v1 import AppTest

import utils.event_logger as event_logger
from conftest import PROJECT_ROOT, make_chroma
from src import startup_timing


@pytest.fixture
def fresh_timing(monkeypatch):
    monkeypatch.setattr(startup_timing, "_stages", {})
    monkeypatch.setattr(startup_timing, "_reported", False)


def logged_stages(output: str) -> list[dict]:
    return [
        json.loads(line.split(startup_timing.LOG_PREFIX, 1)[1])
        for line in output.splitlines()
        if line.startswith(startup_timing.LOG_PREFIX)
    ]


def test_first_value_is_kept_and_reported_once(fresh_timing, capsys):
    startup_timing.record_once("app_imports_ms", 1234.56)
    startup_timing.record_once("app_imports_ms", 5.0)

    assert startup_timing.report_once() == {"app_imports_ms": 1234.6}
    assert startup_timing.report_once() is None
    assert logged_stages(capsys.readouterr().out) == [{"app_imports_ms": 1234.6}]


def test_values_after_report_are_ignored(fresh_timing):
    startup_timing.report_once()
    startup_timing.record_once("snapshot_sync_ms", 10)

    assert startup_timing._stages == {}


def test_app_first_run_logs_stage_timings_once(isolated, monkeypatch, fresh_timing, capsys):
    _, local_chroma = isolated
    make_chroma(local_chroma, terms=3, news=2)
    monkeypatch.chdir(PROJECT_ROOT)
    monkeypatch.setattr(event_logger, "send_event", lambda *a, **k: False)

    at = AppTest.from_file(str(PROJECT_ROOT / "app_ui.py"), default_timeout=120).run()
    at.run()

    assert not at.exception
    reports = logged_stages(capsys.readouterr().out)
    assert len(reports) == 1
    assert {"app_imports_ms", "snapshot_sync_ms", "page_view_event_ms", "first_render_ms"} <= reports[0].keys()
    assert reports[0]["first_render_ms"] >= reports[0]["snapshot_sync_ms"]
