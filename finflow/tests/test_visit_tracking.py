"""방문 집계용 표시(자동화 접속, heartbeat 간격) 테스트."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import utils.event_logger as event_logger
from conftest import PROJECT_ROOT, make_chroma

APP = PROJECT_ROOT / "app_ui.py"


def load_helpers() -> dict:
    """app_ui.py를 실행하지 않고(Streamlit 화면 없이) 순수 함수와 상수만 꺼낸다."""
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    wanted = {
        "AUTOMATED_USER_AGENT_MARKERS", "HEARTBEAT_SECONDS", "HEARTBEAT_IDLE_LIMIT_SECONDS",
        "is_automated_user_agent", "heartbeat_idle_seconds",
    }
    nodes = [
        node for node in tree.body
        if (isinstance(node, ast.FunctionDef) and node.name in wanted)
        or (isinstance(node, ast.Assign) and any(getattr(t, "id", None) in wanted for t in node.targets))
    ]
    namespace: dict = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), namespace)
    return namespace


H = load_helpers()


@pytest.mark.parametrize(
    ("user_agent", "automated"),
    [
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36", False),
        ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
         "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1", False),
        ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
         "(KHTML, like Gecko) HeadlessChrome/131.0.0.0 Safari/537.36", True),
        ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", True),
        (None, False),
    ],
)
def test_automated_user_agent(user_agent, automated):
    assert H["is_automated_user_agent"](user_agent) is automated


def test_heartbeat_skips_right_after_interaction_and_after_idle_limit():
    idle = H["heartbeat_idle_seconds"]
    limit = H["HEARTBEAT_IDLE_LIMIT_SECONDS"]

    assert idle(None, 1000.0) is None                   # 아직 화면 실행 전
    assert idle(1000.0, 1000.5) is None                  # 화면 전체 실행과 함께 돈 fragment
    assert idle(1000.0, 1060.0) == 60.0                  # 1분 뒤 heartbeat
    assert idle(1000.0, 1000.0 + limit) == limit
    assert idle(1000.0, 1000.0 + limit + 60) is None     # 30분 넘게 조작 없음 → 멈춤


def test_first_render_logs_page_view_without_heartbeat(isolated, monkeypatch):
    """첫 화면에서는 page_view만 남고, 함께 도는 heartbeat fragment는 아무것도 남기지 않는다."""
    _, local_chroma = isolated
    make_chroma(local_chroma, terms=3, news=2)
    monkeypatch.chdir(PROJECT_ROOT)
    sent: list[dict] = []
    monkeypatch.setattr(event_logger, "send_event", lambda *a, **k: sent.append(k) or True)

    at = AppTest.from_file(str(APP), default_timeout=120).run()

    assert not at.exception
    assert [k["event_type"] for k in sent] == ["page_view"]
    assert sent[0]["automated"] is False   # 테스트 실행에는 User-Agent가 없다.
