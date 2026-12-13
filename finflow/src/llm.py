"""Gemini API를 호출해 금융용어 답변을 생성한다."""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable
from functools import lru_cache

from dotenv import load_dotenv
from google import genai
from google.genai import types


load_dotenv()

DEFAULT_MODEL_NAME = "gemini-flash-latest"
# gemini-flash-latest 별칭은 v1beta에서만 제공된다.
# google-genai 3.x의 기본 API 버전은 v1이라 명시하지 않으면 404가 난다.
DEFAULT_API_VERSION = "v1beta"
# JSON만 돌려받는 호출(질문 분석·재정렬)의 사고 수준.
# 기본값 대비 응답이 약 40% 빨라지고 출력 길이는 비슷했다(gemini-3.8-flash, 2026-12-06).
STRUCTURED_THINKING_LEVEL = "low"
# 호출별 사고 수준. None이면 모델 기본값이다.
# 질문 분석·재정렬·답변 생성의 지연과 품질을 따로 비교할 수 있게 나눠 둔다.
QUERY_ANALYSIS_THINKING_LEVEL: str | None = STRUCTURED_THINKING_LEVEL
TERM_RERANK_THINKING_LEVEL: str | None = STRUCTURED_THINKING_LEVEL
# 원인·관계·복합 질문 등 일반 답변.
# LOW로 첫 답변 조각이 15.6초에서 6.0초로 줄고 E2E 품질 기준은 유지됐다(2026-12-13).
# gemini-3.8-flash는 MINIMAL을 거절하므로 LOW가 가장 낮은 수준이다.
ANSWER_THINKING_LEVEL: str | None = "low"
# 금융용어 정의형 질문(원인 의도 없음) 답변
DEFINITION_ANSWER_THINKING_LEVEL: str | None = "low"
# 호출 한 번을 기다리는 최대 시간(초). 응답 없이 멈춘 호출이 화면을 무한히 붙잡지 않게 한다.
# 2026-11-28~12-06 평가에서 관측한 최대치(질문 분석 9.3초, 재정렬 15.0초, 답변 생성 30.9초)의 약 2배다.
# 세 호출이 모두 제한에 걸려도 120초로 Cloud Run 요청 제한(300초) 안에 끝난다.
STRUCTURED_TIMEOUT_SECONDS = 30
ANSWER_TIMEOUT_SECONDS = 60


class GeminiTimeoutError(RuntimeError):
    """Gemini 호출이 제한 시간 안에 응답하지 않았다."""


def _timeout_exception_types() -> tuple[type[BaseException], ...]:
    """SDK가 쓰는 HTTP 라이브러리의 시간 초과 예외를 모은다.

    google-genai 2.x는 httpx, 3.x는 httpx2의 ReadTimeout을 낸다.
    두 라이브러리의 예외는 서로 상속 관계가 아니라 둘 다 등록한다.
    """
    exception_types = []
    for module_name in ("httpx", "httpx2"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        exception_types.append(module.TimeoutException)
    return tuple(exception_types)


TIMEOUT_EXCEPTIONS = _timeout_exception_types()


def validate_prompt(prompt: str) -> str:
    """Gemini에 전달할 프롬프트를 검증한다."""
    clean_prompt = prompt.strip()

    if not clean_prompt:
        raise ValueError("Gemini에 전달할 프롬프트가 비어 있습니다.")

    return clean_prompt


def get_api_key() -> str:
    """환경변수에서 Gemini API 키를 읽는다."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not api_key:
        raise EnvironmentError(
            "GEMINI_API_KEY가 설정되지 않았습니다. "
            "finflow/.env 파일을 확인하세요."
        )

    return api_key


def get_model_name() -> str:
    """환경변수에서 Gemini 모델 이름을 읽는다."""
    model_name = os.getenv(
        "GEMINI_MODEL",
        DEFAULT_MODEL_NAME,
    ).strip()

    if not model_name:
        return DEFAULT_MODEL_NAME

    return model_name


def get_api_version() -> str:
    """GOOGLE_GENAI_API_VERSION을 읽는다. 비어 있으면 기본값(v1beta)을 쓴다."""
    return os.getenv("GOOGLE_GENAI_API_VERSION", "").strip() or DEFAULT_API_VERSION


def build_http_options() -> types.HttpOptions:
    """API 버전을 명시한 HTTP 옵션을 만든다. 재시도 정책은 SDK 기본 동작을 따른다."""
    return types.HttpOptions(api_version=get_api_version())


@lru_cache(maxsize=1)
def load_gemini_client() -> genai.Client:
    """Gemini API 클라이언트를 생성한다."""
    api_key = get_api_key()

    return genai.Client(
        api_key=api_key,
        http_options=build_http_options(),
    )


def build_generate_config(
    thinking_level: str | None,
    timeout_seconds: float,
) -> types.GenerateContentConfig:
    """호출 제한 시간과 thinking 수준을 담은 생성 설정을 만든다.

    thinking_level이 None이면 모델 기본 사고 수준을 쓴다.
    """
    return types.GenerateContentConfig(
        http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000)),
        thinking_config=(
            None
            if thinking_level is None
            else types.ThinkingConfig(thinking_level=thinking_level)
        ),
    )


def is_thinking_config_rejected(error: Exception) -> bool:
    """모델이 thinking 설정을 지원하지 않아 400으로 거절했는지 확인한다."""
    message = str(error)
    return "INVALID_ARGUMENT" in message and "hinking" in message


def generate_answer(
    prompt: str,
    *,
    thinking_level: str | None = None,
    timeout_seconds: float = ANSWER_TIMEOUT_SECONDS,
) -> str:
    """프롬프트를 Gemini에 전달하고 답변을 반환한다.

    thinking_level을 주면 모델의 사고 단계를 줄여 응답을 빠르게 한다.
    JSON만 돌려받는 질문 분석·재정렬처럼 깊은 추론이 필요 없는 호출에 쓴다.
    gemini-flash-latest 별칭이 그 수준을 지원하지 않는 모델로 바뀌면
    한 번만 기본 설정으로 다시 호출한다.

    timeout_seconds 안에 응답이 없으면 GeminiTimeoutError를 낸다.
    """
    clean_prompt = validate_prompt(prompt)
    client = load_gemini_client()
    model_name = get_model_name()
    config = build_generate_config(thinking_level, timeout_seconds)

    try:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=clean_prompt,
                config=config,
            )
        except Exception as error:
            if thinking_level is None or not is_thinking_config_rejected(error):
                raise
            response = client.models.generate_content(
                model=model_name,
                contents=clean_prompt,
                config=build_generate_config(None, timeout_seconds),
            )
    except TIMEOUT_EXCEPTIONS as error:
        raise GeminiTimeoutError(
            f"Gemini가 {timeout_seconds:g}초 안에 응답하지 않았습니다."
        ) from error
    except Exception as error:
        raise RuntimeError(
            f"Gemini 답변 생성 중 오류가 발생했습니다: {error}"
        ) from error

    answer = (response.text or "").strip()

    if not answer:
        raise RuntimeError("Gemini가 빈 답변을 반환했습니다.")

    return answer


def generate_answer_stream(
    prompt: str,
    on_chunk: Callable[[str], None],
    *,
    thinking_level: str | None = None,
    timeout_seconds: float = ANSWER_TIMEOUT_SECONDS,
) -> str:
    """답변을 스트리밍으로 받아 조각마다 on_chunk를 부르고, 전체 답변을 반환한다.

    timeout_seconds는 조각 사이에 기다리는 최대 시간이다. 그 안에 다음 조각이
    오지 않으면 GeminiTimeoutError를 낸다.
    thinking_level을 모델이 거절하면, 아직 조각을 하나도 받지 않았을 때만
    기본 설정으로 한 번 다시 호출한다.
    """
    clean_prompt = validate_prompt(prompt)
    client = load_gemini_client()
    pieces: list[str] = []

    def consume(level: str | None) -> None:
        stream = client.models.generate_content_stream(
            model=get_model_name(),
            contents=clean_prompt,
            config=build_generate_config(level, timeout_seconds),
        )
        for response in stream:
            piece = response.text or ""
            if piece:
                pieces.append(piece)
                on_chunk(piece)

    try:
        try:
            consume(thinking_level)
        except Exception as error:
            if (
                thinking_level is None
                or pieces
                or not is_thinking_config_rejected(error)
            ):
                raise
            consume(None)
    except TIMEOUT_EXCEPTIONS as error:
        raise GeminiTimeoutError(
            f"Gemini가 {timeout_seconds:g}초 안에 응답하지 않았습니다."
        ) from error
    except Exception as error:
        raise RuntimeError(
            f"Gemini 답변 생성 중 오류가 발생했습니다: {error}"
        ) from error

    answer = "".join(pieces).strip()

    if not answer:
        raise RuntimeError("Gemini가 빈 답변을 반환했습니다.")

    return answer
