"""Gemini API를 호출해 금융용어 답변을 생성한다."""

from __future__ import annotations

import os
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
) -> types.GenerateContentConfig | None:
    """thinking 수준을 지정한 생성 설정을 만든다. 없으면 모델 기본값을 쓴다."""
    if thinking_level is None:
        return None

    return types.GenerateContentConfig(
        thinking_config=types.ThinkingConfig(thinking_level=thinking_level),
    )


def is_thinking_config_rejected(error: Exception) -> bool:
    """모델이 thinking 설정을 지원하지 않아 400으로 거절했는지 확인한다."""
    message = str(error)
    return "INVALID_ARGUMENT" in message and "hinking" in message


def generate_answer(
    prompt: str,
    *,
    thinking_level: str | None = None,
) -> str:
    """프롬프트를 Gemini에 전달하고 답변을 반환한다.

    thinking_level을 주면 모델의 사고 단계를 줄여 응답을 빠르게 한다.
    JSON만 돌려받는 질문 분석·재정렬처럼 깊은 추론이 필요 없는 호출에 쓴다.
    gemini-flash-latest 별칭이 그 수준을 지원하지 않는 모델로 바뀌면
    한 번만 기본 설정으로 다시 호출한다.
    """
    clean_prompt = validate_prompt(prompt)
    client = load_gemini_client()
    model_name = get_model_name()
    config = build_generate_config(thinking_level)

    try:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=clean_prompt,
                config=config,
            )
        except Exception as error:
            if config is None or not is_thinking_config_rejected(error):
                raise
            response = client.models.generate_content(
                model=model_name,
                contents=clean_prompt,
            )
    except Exception as error:
        raise RuntimeError(
            f"Gemini 답변 생성 중 오류가 발생했습니다: {error}"
        ) from error

    answer = (response.text or "").strip()

    if not answer:
        raise RuntimeError("Gemini가 빈 답변을 반환했습니다.")

    return answer
