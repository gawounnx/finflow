"""검색 폼(st.form) 제출 동작 회귀 테스트.

검색 함수(src.rag.ask_finflow)는 호출 기록용 대역으로 바꾸고,
혹시 대역을 우회해 실제 Gemini 경로에 닿으면 바로 실패하도록 막아 둔다.
이벤트 로그 전송도 네트워크 없이 기록만 한다.

AppTest에는 키보드 입력이 없어 Enter 키 자체를 누를 수는 없다. 대신
- 폼에 enter_to_submit=True가 설정되어 있고 입력창과 같은 폼에 제출 버튼이 있는지
  (Streamlit 프런트엔드는 Enter를 받으면 이 폼의 제출 버튼으로 제출한다)
- 값만 바뀌고 제출되지 않은 실행에서는 검색하지 않는지
를 확인한다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

import src.llm as llm
import src.rag as rag
import src.request_timing as request_timing
import utils.event_logger as event_logger
from conftest import PROJECT_ROOT, make_chroma
from src.suggestions import SUGGESTED_QUESTIONS

APP_PATH = str(PROJECT_ROOT / "app_ui.py")


SUGGESTION_INDEX = 0
SUGGESTION = SUGGESTED_QUESTIONS[SUGGESTION_INDEX]
SUGGESTION_KEY = f"suggestion_{SUGGESTION_INDEX}"


@dataclass
class SearchSpy:
    """ask_finflow 대역. 질문별 응답 또는 예외를 정할 수 있다."""

    calls: list[str] = field(default_factory=list)
    responses: dict[str, Any] = field(default_factory=dict)

    streamed: list[str] = field(default_factory=list)

    sources_shown: list[tuple[list, list]] = field(default_factory=list)

    stages: list[str] = field(default_factory=list)

    def __call__(self, question: str, on_answer_chunk=None, on_sources=None, on_stage=None) -> Any:
        self.calls.append(question)
        for stage in ("query_analysis", "term_search", "term_rerank", "news_search", "answer_generation"):
            if on_stage is not None:
                self.stages.append(stage)
                on_stage(stage)
        response = self.responses.get(
            question,
            {"answer": f"{question}에 대한 답변", "references": []},
        )

        if isinstance(response, Exception):
            raise response

        # 실제 흐름처럼 근거를 먼저 넘긴 뒤 답변을 조각으로 넘긴다.
        if on_sources is not None and isinstance(response, dict):
            shown = (response.get("sources", []), response.get("news_sources", []))
            self.sources_shown.append(shown)
            on_sources(*shown)

        # 실제 스트리밍처럼 답변을 조각으로 나눠 콜백에 넘긴다.
        if on_answer_chunk is not None and isinstance(response, dict):
            answer = str(response.get("answer", ""))
            for start in range(0, len(answer), 5):
                piece = answer[start:start + 5]
                self.streamed.append(piece)
                on_answer_chunk(piece)

        return response


def _no_real_llm(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("테스트에서 실제 Gemini 경로가 호출되었습니다.")


@pytest.fixture
def search_app(isolated, monkeypatch):
    """검색 데이터가 준비된 앱 + 검색 대역 + 이벤트 기록."""
    _, local_chroma = isolated
    make_chroma(local_chroma, terms=3, news=2)
    monkeypatch.chdir(PROJECT_ROOT)

    events: list[str] = []
    monkeypatch.setattr(
        event_logger,
        "send_event",
        lambda *a, **k: events.append(k.get("event_type")) or False,
    )
    monkeypatch.setattr(llm, "generate_answer", _no_real_llm)
    monkeypatch.setattr(llm, "load_gemini_client", _no_real_llm)

    spy = SearchSpy()
    monkeypatch.setattr(rag, "ask_finflow", spy)

    at = AppTest.from_file(APP_PATH, default_timeout=120).run()
    assert not at.exception
    return at, spy, events


def page_text(at: AppTest) -> str:
    parts = [m.value for m in at.markdown]
    parts += [c.value for c in at.caption]
    parts += [t.label for t in at.tabs]
    return "\n".join(str(p) for p in parts)


def test_search_form_submits_on_enter_with_its_own_button(search_app):
    at, _, _ = search_app

    button = at.button(key="analyze_button")
    assert button.proto.is_form_submitter
    assert button.proto.form_id == "search_form"
    assert at.text_input(key="search_question").proto.form_id == "search_form"
    assert _form_enter_to_submit(at, "search_form") is True


def _form_enter_to_submit(at: AppTest, form_id: str) -> bool | None:
    stack = [at._tree]

    while stack:
        node = stack.pop()

        if getattr(node, "type", None) == "form" and node.proto.form.form_id == form_id:
            return node.proto.form.enter_to_submit

        children = getattr(node, "children", None)

        if isinstance(children, dict):
            stack.extend(children.values())

    return None


def test_typing_without_submit_does_not_search(search_app):
    at, spy, _ = search_app

    at.text_input(key="search_question").input("환율 상승과 물가").run()

    assert spy.calls == []


def test_click_right_after_typing_searches_exactly_once(search_app):
    at, spy, events = search_app

    at.text_input(key="search_question").input("  금리 인상 영향  ")
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert spy.calls == ["금리 인상 영향"]
    assert events.count("record_search") == 1
    assert "금리 인상 영향에 대한 답변" in page_text(at)

    # 다른 위젯 조작으로 다시 실행돼도 같은 질문을 다시 검색하지 않는다.
    at.run()
    assert spy.calls == ["금리 인상 영향"]


def test_enter_submission_searches_exactly_once(search_app):
    """Enter 제출 = 프런트엔드가 입력값과 함께 폼 제출 버튼을 트리거한 실행."""
    at, spy, _ = search_app

    at.text_input(key="search_question").input("환율 상승과 물가")
    at.button(key="analyze_button").click()
    at.run()

    assert spy.calls == ["환율 상승과 물가"]

    at.run()
    assert spy.calls == ["환율 상승과 물가"]


@pytest.mark.parametrize("blank", ["", "   "])
def test_empty_question_warns_without_calling_search(search_app, blank):
    at, spy, events = search_app

    at.text_input(key="search_question").input(blank)
    at.button(key="analyze_button").click().run()

    assert not at.exception
    assert spy.calls == []
    assert "record_search" not in events
    assert [w.value for w in at.warning] == ["질문을 입력해 주세요."]


def test_suggestion_click_searches_right_away_exactly_once(search_app):
    """예시 질문은 한 번 누르면 입력창에 들어가고 바로 답이 나온다(#87)."""
    at, spy, events = search_app

    at.button(key=SUGGESTION_KEY).click().run()

    assert not at.exception
    assert at.text_input(key="search_question").value == SUGGESTION
    assert spy.calls == [SUGGESTION]
    assert events.count("suggestion_click") == 1
    assert events.count("record_search") == 1
    assert f"{SUGGESTION}에 대한 답변" in page_text(at)

    # 다시 실행돼도 같은 예시를 다시 검색하지 않는다.
    at.run()
    assert spy.calls == [SUGGESTION]


def test_suggestion_and_typed_questions_are_logged_with_origin(search_app, monkeypatch):
    """예시로 시작한 질문과 직접 입력한 질문을 구분해 남긴다. 질문 원문은 남기지 않는다."""
    at, _, _ = search_app
    sent: list[dict] = []
    monkeypatch.setattr(event_logger, "send_event", lambda *a, **k: sent.append(k) or True)
    at.run()  # 버튼 콜백이 바꾼 send_event를 쓰도록 화면을 한 번 다시 실행한다.

    at.button(key=SUGGESTION_KEY).click().run()
    at.text_input(key="search_question").input("환율 상승과 물가")
    at.button(key="analyze_button").click().run()

    by_type = [(k["event_type"], k.get("properties")) for k in sent
               if k["event_type"] in ("suggestion_click", "record_search")]
    assert by_type == [
        ("suggestion_click", {"suggestion_index": SUGGESTION_INDEX, "question_length": len(SUGGESTION)}),
        ("record_search", {"question_length": len(SUGGESTION), "origin": "suggestion",
                           "suggestion_index": SUGGESTION_INDEX, "precomputed": False}),
        ("record_search", {"question_length": len("환율 상승과 물가"), "origin": "typed", "precomputed": False}),
    ]
    for kwargs in sent:
        assert SUGGESTION not in json.dumps(kwargs, ensure_ascii=False)
        assert "환율 상승과 물가" not in json.dumps(kwargs, ensure_ascii=False)


def test_every_suggestion_button_is_shown(search_app):
    at, _, _ = search_app

    labels = [at.button(key=f"suggestion_{i}").label for i in range(len(SUGGESTED_QUESTIONS))]

    assert labels == list(SUGGESTED_QUESTIONS)


def test_answer_is_streamed_then_replaced_by_formatted_result(search_app):
    """생성 중에는 조각을 흘려 보여 주고, 끝나면 서식 있는 결과 하나만 남는다."""
    at, spy, _ = search_app
    question = "기준금리 인상 효과"
    spy.responses[question] = {"answer": "기준금리가 오르면 대출 이자가 늘어납니다.", "references": []}

    at.text_input(key="search_question").input(question)
    at.button(key="analyze_button").click()
    at.run()

    assert not at.exception
    assert len(spy.streamed) > 1
    assert "".join(spy.streamed) == "기준금리가 오르면 대출 이자가 늘어납니다."
    assert page_text(at).count("기준금리가 오르면 대출 이자가 늘어납니다.") == 1


def test_sources_are_shown_before_answer_then_replaced(search_app):
    """근거를 먼저 그린 뒤 최종 결과로 바뀌고, 미리보기 문구는 남지 않는다."""
    at, spy, _ = search_app
    question = "기준금리 인상 효과"
    spy.responses[question] = {
        "answer": "기준금리가 오르면 대출 이자가 늘어납니다.",
        "sources": [{"rank": 1, "term": "기준금리", "document": "한국은행이 정하는 정책금리"}],
        "news_sources": [{"rank": 1, "title": "한은, 기준금리 인상", "summary": "0.25%p 인상", "original_url": "http://example.com/a"}],
    }

    at.text_input(key="search_question").input(question)
    at.button(key="analyze_button").click()
    at.run()

    assert not at.exception
    assert len(spy.sources_shown) == 1
    text = page_text(at)
    assert "먼저 보여 드려요" not in text
    # '기준금리'는 근거 용어라 강조 표시가 들어가므로 나머지 부분으로 확인한다.
    assert text.count("오르면 대출 이자가 늘어납니다.") == 1


def test_progress_text_is_cleared_after_answer(search_app):
    at, spy, _ = search_app

    at.text_input(key="search_question").input("환율 상승과 물가")
    at.button(key="analyze_button").click()
    at.run()

    assert not at.exception
    assert spy.stages[-1] == "answer_generation"
    assert len(at.status) == 0  # 진행 표시는 완료 후 지운다.
    assert "답변을 작성하고 있어요" not in page_text(at)


def test_stage_timings_are_logged_and_sent_with_events(search_app, monkeypatch):
    at, spy, _ = search_app
    logged: list[tuple[str, dict, dict]] = []
    sent: list[dict] = []
    monkeypatch.setattr(
        request_timing,
        "log_question_timings",
        lambda outcome, timings, **fields: logged.append((outcome, dict(timings or {}), fields)),
    )
    monkeypatch.setattr(event_logger, "send_event", lambda *a, **k: sent.append(k) or False)
    timings = {"query_analysis": 800.0, "term_search": 30.0, "total": 5000.0}
    spy.responses["금리"] = {"answer": "금리 답변", "references": [], "timings_ms": timings}
    failure = RuntimeError("gemini down")
    failure.timings_ms = {"query_analysis": 700.0, "total": 60100.0}
    spy.responses["환율"] = failure

    for question in ("금리", "환율"):
        at.text_input(key="search_question").input(question)
        at.button(key="analyze_button").click()
        at.run()
        assert not at.exception

    assert logged[0][:2] == ("ok", timings)
    assert {key: value for key, value in logged[0][2].items() if key != "latency_ms"} == {
        "question_length": 2, "reference_count": 0, "news_count": 0, "answer_source": "realtime",
    }
    assert logged[0][2]["latency_ms"] >= 0
    assert logged[1][0] == "error"
    assert logged[1][1] == {"query_analysis": 700.0, "total": 60100.0}
    assert logged[1][2]["error_type"] == "RuntimeError"
    assert logged[1][2]["answer_source"] == "realtime"
    assert logged[1][2]["latency_ms"] >= 0
    # 로그에 질문 원문은 남기지 않는다.
    assert "금리" not in json.dumps(logged, ensure_ascii=False)

    loaded = next(k for k in sent if k["event_type"] == "data_loaded")
    assert loaded["properties"]["query_analysis_ms"] == 800.0
    assert loaded["properties"]["total_ms"] == 5000.0
    failed = next(k for k in sent if k["event_type"] == "client_error")
    assert failed["properties"]["total_ms"] == 60100.0


def test_cause_suggestions_are_only_the_verified_cause_examples():
    """원인을 묻는 예시는 근거 없는 단정을 확인한 '원인' 예시만 둔다(#86, #101)."""
    from src.suggestions import SUGGESTIONS

    cause_words = ("원인", "이유", "왜", "배경")
    assert SUGGESTED_QUESTIONS
    for suggestion in SUGGESTIONS:
        asks_cause = any(word in suggestion.question for word in cause_words)
        assert asks_cause == (suggestion.kind == "원인"), suggestion.question


def answer_anchor_count(at: AppTest) -> int:
    """답변 자리로 스크롤하는 요소(#84) 수. 진행용 자리는 답변이 끝나면 비워진다."""
    return sum("ff-answer-anchor" in e.proto.body for e in at.get("html"))


def test_scrolls_to_answer_only_on_the_run_that_answers(search_app):
    """모바일에서 답변 자리가 화면 밖이라, 답을 만든 실행에서만 그 자리로 스크롤한다(#84)."""
    at, _, _ = search_app
    assert answer_anchor_count(at) == 0          # 첫 화면은 움직이지 않는다.

    at.button(key=SUGGESTION_KEY).click().run()
    assert not at.exception
    assert answer_anchor_count(at) == 1          # 결과 카드 바로 위

    at.run()                                     # 탭 이동 같은 다른 조작
    assert answer_anchor_count(at) == 0          # 이미 본 답으로 다시 끌어당기지 않는다.
