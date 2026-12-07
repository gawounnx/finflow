"""운영자 본인 기기(내부 기기) 표시 테스트: 비밀 파라미터 → 쿠키 → 이벤트의 internal_device."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

import utils.event_logger as event_logger
from conftest import PROJECT_ROOT, make_chroma
from src import internal_device

APP = PROJECT_ROOT / "app_ui.py"
KEY = "test-internal-key-123"


def test_param_marks_device_only_with_the_exact_key():
    assert internal_device.classify(param=KEY, cookies=None, key=KEY) == (True, True)
    assert internal_device.classify(param=f" {KEY} ", cookies=None, key=KEY) == (True, True)
    assert internal_device.classify(param="wrong", cookies=None, key=KEY) == (False, False)
    assert internal_device.classify(param="", cookies=None, key=KEY) == (False, False)


def test_cookie_marks_device_on_later_visits_without_param():
    cookies = {internal_device.INTERNAL_COOKIE_NAME: internal_device.cookie_value(KEY)}

    assert internal_device.classify(param=None, cookies=cookies, key=KEY) == (True, False)
    assert internal_device.classify(param=None, cookies={}, key=KEY) == (False, False)
    # 키를 바꾸면 이전에 표시한 기기는 풀린다.
    assert internal_device.classify(param=None, cookies=cookies, key="new-key") == (False, False)


def test_feature_is_off_without_key():
    cookies = {internal_device.INTERNAL_COOKIE_NAME: internal_device.cookie_value(KEY)}

    assert internal_device.classify(param=KEY, cookies=cookies, key=None) == (False, False)


def test_cookie_holds_a_derived_value_not_the_key():
    value = internal_device.cookie_value(KEY)
    script = internal_device.set_cookie_script(KEY)

    assert KEY not in value and KEY not in script
    assert f"{internal_device.INTERNAL_COOKIE_NAME}={value}" in script
    assert f"Max-Age={internal_device.INTERNAL_COOKIE_MAX_AGE_SECONDS}" in script


@pytest.fixture
def app_with_events(isolated, monkeypatch):
    _, local_chroma = isolated
    make_chroma(local_chroma, terms=3, news=2)
    monkeypatch.chdir(PROJECT_ROOT)
    sent: list[dict] = []
    monkeypatch.setattr(event_logger, "send_event", lambda *a, **k: sent.append(k) or True)
    return sent


def run_app(query_params: dict[str, str] | None = None) -> AppTest:
    at = AppTest.from_file(str(APP), default_timeout=120)
    for name, value in (query_params or {}).items():
        at.query_params[name] = value
    return at.run()


def test_secret_param_marks_session_and_is_removed_from_url(app_with_events, monkeypatch):
    monkeypatch.setenv(internal_device.INTERNAL_KEY_ENV, KEY)

    at = run_app({internal_device.INTERNAL_QUERY_PARAM: KEY})

    assert not at.exception
    page_view = app_with_events[0]
    assert page_view["event_type"] == "page_view"
    assert page_view["internal_device"] is True
    assert internal_device.INTERNAL_QUERY_PARAM not in at.query_params
    assert [t.value for t in at.toast] == [
        "이 브라우저를 내부 기기로 기억했어요. 이후 접속은 방문 집계에서 빠집니다."
    ]


@pytest.mark.parametrize("key", [KEY, None])
def test_wrong_or_unset_key_leaves_session_external(app_with_events, monkeypatch, key):
    if key:
        monkeypatch.setenv(internal_device.INTERNAL_KEY_ENV, key)
    else:
        monkeypatch.delenv(internal_device.INTERNAL_KEY_ENV, raising=False)

    at = run_app({internal_device.INTERNAL_QUERY_PARAM: "wrong"})

    assert not at.exception
    assert app_with_events[0]["internal_device"] is False
    assert internal_device.INTERNAL_QUERY_PARAM not in at.query_params
    assert not at.toast


def test_plain_visit_is_external(app_with_events, monkeypatch):
    monkeypatch.setenv(internal_device.INTERNAL_KEY_ENV, KEY)

    at = run_app()

    assert not at.exception
    assert app_with_events[0]["internal_device"] is False
