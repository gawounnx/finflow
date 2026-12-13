"""src/llm.py의 Gemini 클라이언트 설정 회귀 테스트 (외부 호출 없음).

google-genai 3.x는 API 버전을 지정하지 않으면 v1을 쓰고,
gemini-flash-latest 별칭은 v1에서 404가 난다. 앱은 GOOGLE_GENAI_API_VERSION이
비어 있으면 v1beta를 쓴다.

HTTP 전송 계층(httpx / httpx2의 HTTPTransport)을 가짜 응답으로 바꿔
실제 요청은 보내지 않는다. 앱 코드는 수정 없이 그대로 실행된다.
"""

from __future__ import annotations

import json
from unittest import mock

import pytest

from src import llm

FAKE_KEY = "test-key-not-real"
TIMEOUT = "timeout"  # fake_gemini에 넣으면 전송 계층이 시간 초과 예외를 낸다.


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("GOOGLE_GENAI_API_VERSION", "GEMINI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    llm.load_gemini_client.cache_clear()
    yield
    llm.load_gemini_client.cache_clear()


def _transport_modules():
    import httpx

    modules = [httpx]
    try:
        import httpx2
    except ImportError:
        return modules
    return modules + [httpx2]


@pytest.fixture
def fake_gemini(monkeypatch):
    """전송 계층을 가로채 요청을 기록하고, 미리 정한 응답을 순서대로 돌려준다."""
    sent: list = []
    responses: list[tuple[int, dict]] = []

    for module in _transport_modules():
        def handle_request(self, request, _module=module):
            request.read()
            sent.append(request)
            status, body = responses.pop(0)
            if status == TIMEOUT:
                raise _module.ReadTimeout("가짜 시간 초과", request=request)
            return _module.Response(status, json=body, request=request)

        monkeypatch.setattr(module.HTTPTransport, "handle_request", handle_request)

    def run(*queued: tuple[int, dict], **kwargs):
        responses.extend(queued)
        try:
            return llm.generate_answer("기준금리가 뭐야?", **kwargs), sent
        except RuntimeError as error:
            return error, sent

    return run


def ok_body(text: str = "확인") -> dict:
    return {
        "candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2},
    }


def error_body(code: int, status: str) -> dict:
    return {"error": {"code": code, "status": status, "message": "mocked"}}


# ---------- 실제 동작: 요청 경로 ----------


def test_default_request_uses_v1beta(fake_gemini):
    answer, sent = fake_gemini((200, ok_body()))

    assert answer == "확인"
    assert len(sent) == 1
    assert sent[0].url.path == "/v1beta/models/gemini-flash-latest:generateContent"


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_env_request_uses_v1beta(monkeypatch, fake_gemini, value):
    monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", value)

    _, sent = fake_gemini((200, ok_body()))

    assert sent[0].url.path.startswith("/v1beta/")


def test_env_override_request_uses_given_version(monkeypatch, fake_gemini):
    monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "v1")

    _, sent = fake_gemini((200, ok_body()))

    assert sent[0].url.path.startswith("/v1/")


def test_key_sent_in_header_not_url(fake_gemini):
    _, sent = fake_gemini((200, ok_body()))

    assert FAKE_KEY not in str(sent[0].url)
    assert sent[0].headers["x-goog-api-key"] == FAKE_KEY
    assert json.loads(sent[0].content)["contents"][0]["parts"][0]["text"] == "기준금리가 뭐야?"


# ---------- 실제 동작: 재시도는 기존(SDK 기본)과 같아야 함 ----------


@pytest.mark.parametrize(
    ("code", "status"),
    [(503, "UNAVAILABLE"), (429, "RESOURCE_EXHAUSTED"), (402, "RESOURCE_EXHAUSTED"), (404, "NOT_FOUND")],
)
def test_error_sent_once_without_retry(fake_gemini, code, status):
    error, sent = fake_gemini(*[(code, error_body(code, status))] * 5)

    assert isinstance(error, RuntimeError)
    assert len(sent) == 1


# ---------- 설정 함수 ----------


def test_api_version_defaults():
    assert llm.get_api_version() == "v1beta"
    options = llm.build_http_options()
    assert options.api_version == "v1beta"
    assert options.retry_options is None


def test_client_receives_api_version(monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_API_VERSION", "v1alpha")

    with mock.patch.object(llm.genai, "Client") as client_cls:
        llm.load_gemini_client()

    kwargs = client_cls.call_args.kwargs
    assert kwargs["api_key"] == FAKE_KEY
    assert kwargs["http_options"].api_version == "v1alpha"



# ---------- thinking 수준 ----------


def thinking_config(request) -> dict | None:
    return json.loads(request.content).get("generationConfig", {}).get("thinkingConfig")


def test_default_call_sends_no_thinking_config(fake_gemini):
    _, sent = fake_gemini((200, ok_body()))

    assert thinking_config(sent[0]) is None


def test_thinking_level_sent_in_generation_config(fake_gemini):
    answer, sent = fake_gemini((200, ok_body()), thinking_level="low")

    assert answer == "확인"
    assert len(sent) == 1
    config = thinking_config(sent[0])
    # SDK 버전에 따라 thinkingLevel 또는 thinking_level로 직렬화된다.
    assert (config.get("thinkingLevel") or config.get("thinking_level")).lower() == "low"


def test_rejected_thinking_level_retries_once_without_it(fake_gemini):
    rejected = {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                          "message": "Thinking level LOW is not supported for this model."}}

    answer, sent = fake_gemini((400, rejected), (200, ok_body()), thinking_level="low")

    assert answer == "확인"
    assert len(sent) == 2
    assert thinking_config(sent[0]) is not None
    assert thinking_config(sent[1]) is None


def test_other_invalid_argument_is_not_retried(fake_gemini):
    error, sent = fake_gemini((400, error_body(400, "INVALID_ARGUMENT")), thinking_level="low")

    assert isinstance(error, RuntimeError)
    assert len(sent) == 1


def test_structured_calls_use_low_thinking(monkeypatch):
    from src import query_analyzer, reranker

    calls: list = []

    def fake_generate(prompt, **kwargs):
        calls.append(kwargs)
        return '{"selected_indices": [0], "reason": "r", "news_query": "q"}'

    monkeypatch.setattr(query_analyzer, "generate_answer", fake_generate)
    monkeypatch.setattr(reranker, "generate_answer", fake_generate)

    query_analyzer.analyze_user_query("기준금리가 뭐야?")
    reranker.rerank_financial_terms("기준금리가 뭐야?", [{"metadata": {"term": "기준금리"}, "document": "d"}])

    assert calls == [{
        "thinking_level": llm.STRUCTURED_THINKING_LEVEL,
        "timeout_seconds": llm.STRUCTURED_TIMEOUT_SECONDS,
    }] * 2


# ---------- 호출 시간 제한 ----------


def read_timeout(request) -> float:
    return request.extensions["timeout"]["read"]


def test_answer_call_waits_at_most_answer_timeout(fake_gemini):
    _, sent = fake_gemini((200, ok_body()))

    assert read_timeout(sent[0]) == llm.ANSWER_TIMEOUT_SECONDS


def test_given_timeout_is_sent(fake_gemini):
    _, sent = fake_gemini((200, ok_body()), timeout_seconds=llm.STRUCTURED_TIMEOUT_SECONDS)

    assert read_timeout(sent[0]) == llm.STRUCTURED_TIMEOUT_SECONDS


def test_retry_without_thinking_keeps_timeout(fake_gemini):
    rejected = {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                          "message": "Thinking level LOW is not supported for this model."}}

    _, sent = fake_gemini((400, rejected), (200, ok_body()), thinking_level="low", timeout_seconds=30)

    assert [read_timeout(request) for request in sent] == [30, 30]


def test_timeout_raises_gemini_timeout_error_once(fake_gemini):
    error, sent = fake_gemini((TIMEOUT, {}), timeout_seconds=30)

    assert isinstance(error, llm.GeminiTimeoutError)
    assert "30초" in str(error)
    assert len(sent) == 1


def test_timeout_exceptions_cover_installed_http_libraries():
    for module in _transport_modules():
        assert module.TimeoutException in llm.TIMEOUT_EXCEPTIONS


def test_structured_calls_fall_back_on_timeout(monkeypatch):
    from src import query_analyzer, reranker

    def too_slow(prompt, **kwargs):
        raise llm.GeminiTimeoutError("늦음")

    monkeypatch.setattr(query_analyzer, "generate_answer", too_slow)
    monkeypatch.setattr(reranker, "generate_answer", too_slow)
    candidates = [{"metadata": {"term": "기준금리"}, "document": "d"}]

    analysis = query_analyzer.analyze_user_query("기준금리가 뭐야?")
    rerank = reranker.rerank_financial_terms("기준금리가 뭐야?", candidates)

    assert analysis["used_fallback"] is True
    assert rerank["used_fallback"] is True and rerank["results"] == candidates


def test_structured_calls_still_raise_other_errors(monkeypatch):
    from src import query_analyzer

    def quota(prompt, **kwargs):
        raise RuntimeError("RESOURCE_EXHAUSTED")

    monkeypatch.setattr(query_analyzer, "generate_answer", quota)

    with pytest.raises(RuntimeError, match="RESOURCE_EXHAUSTED"):
        query_analyzer.analyze_user_query("기준금리가 뭐야?")


# ---------- 답변 스트리밍 ----------


def fake_stream_client(monkeypatch, pieces):
    from types import SimpleNamespace

    calls: list = []

    def generate_content_stream(**kwargs):
        calls.append(kwargs)
        for piece in pieces:
            if isinstance(piece, Exception):
                raise piece
            yield SimpleNamespace(text=piece)

    client = SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate_content_stream))
    def load_client():
        return client

    load_client.cache_clear = lambda: None  # clean_env 정리 단계가 호출한다.
    monkeypatch.setattr(llm, "load_gemini_client", load_client)
    return calls


def test_stream_forwards_pieces_and_returns_full_answer(monkeypatch):
    calls = fake_stream_client(monkeypatch, ["기준금리는 ", None, "", "정책금리입니다. "])
    received: list[str] = []

    answer = llm.generate_answer_stream("기준금리가 뭐야?", received.append)

    assert received == ["기준금리는 ", "정책금리입니다. "]
    assert answer == "기준금리는 정책금리입니다."
    assert calls[0]["config"].http_options.timeout == llm.ANSWER_TIMEOUT_SECONDS * 1000


def test_stream_stall_raises_gemini_timeout_error(monkeypatch):
    import httpx

    fake_stream_client(monkeypatch, ["앞부분", httpx.ReadTimeout("멈춤")])

    with pytest.raises(llm.GeminiTimeoutError):
        llm.generate_answer_stream("기준금리가 뭐야?", lambda piece: None, timeout_seconds=60)


def test_empty_stream_is_an_error(monkeypatch):
    fake_stream_client(monkeypatch, [None, ""])

    with pytest.raises(RuntimeError, match="빈 답변"):
        llm.generate_answer_stream("기준금리가 뭐야?", lambda piece: None)


THINKING_REJECTED = RuntimeError(
    "400 INVALID_ARGUMENT. Thinking level LOW is not supported for this model."
)


def fake_stream_calls(monkeypatch, *runs):
    """호출마다 다른 조각 순서를 돌려주는 스트리밍 대역. 각 호출의 config를 기록한다."""
    from types import SimpleNamespace

    configs: list = []
    remaining = list(runs)

    def generate_content_stream(**kwargs):
        configs.append(kwargs["config"])
        for piece in remaining.pop(0):
            if isinstance(piece, Exception):
                raise piece
            yield SimpleNamespace(text=piece)

    client = SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate_content_stream))

    def load_client():
        return client

    load_client.cache_clear = lambda: None
    monkeypatch.setattr(llm, "load_gemini_client", load_client)
    return configs


def test_stream_retries_once_without_thinking_before_first_piece(monkeypatch):
    configs = fake_stream_calls(monkeypatch, [THINKING_REJECTED], ["기본값 ", "답변"])
    received: list[str] = []

    answer = llm.generate_answer_stream("질문", received.append, thinking_level="low")

    assert answer == "기본값 답변"
    assert received == ["기본값 ", "답변"]
    assert len(configs) == 2
    assert configs[0].thinking_config is not None
    assert configs[1].thinking_config is None


def test_stream_does_not_retry_after_a_piece_was_sent(monkeypatch):
    configs = fake_stream_calls(monkeypatch, ["앞부분", THINKING_REJECTED], ["중복될 답변"])
    received: list[str] = []

    with pytest.raises(RuntimeError):
        llm.generate_answer_stream("질문", received.append, thinking_level="low")

    assert received == ["앞부분"]
    assert len(configs) == 1


def test_stream_without_thinking_level_does_not_retry(monkeypatch):
    configs = fake_stream_calls(monkeypatch, [THINKING_REJECTED], ["답변"])

    with pytest.raises(RuntimeError):
        llm.generate_answer_stream("질문", lambda piece: None)

    assert len(configs) == 1
