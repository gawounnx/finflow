"""Generate suggestion answers for the current snapshot and save them locally."""

from __future__ import annotations

import argparse
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.checks.check_suggestion_evidence import load_indexed_articles
from src import llm, news_retriever, news_snapshot, rag, suggestion_answers
from src.suggestions import SUGGESTIONS, evidence_report

logger = logging.getLogger(__name__)

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BASE_DELAY_SECONDS = 2.0
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
NON_RETRYABLE_STATUS_PATTERN = re.compile(r"\b(?:400|401|402|403|404)\b")
RETRYABLE_MESSAGE_PATTERN = re.compile(
    r"\b(?:429|500|502|503|504)\b|DEADLINE_EXCEEDED|UNAVAILABLE|TIMED OUT",
    re.IGNORECASE,
)


def is_retryable_error(error: BaseException) -> bool:
    """Gemini 504·일시 장애·시간 초과만 재시도 대상으로 본다."""
    current: BaseException | None = error
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (llm.GeminiTimeoutError, TimeoutError, ConnectionError)):
            return True
        status_code = getattr(current, "code", None)
        if status_code is None:
            status_code = getattr(current, "status_code", None)
        if isinstance(status_code, int):
            return status_code in RETRYABLE_STATUS_CODES
        message = str(current)
        if NON_RETRYABLE_STATUS_PATTERN.search(message):
            return False
        if RETRYABLE_MESSAGE_PATTERN.search(message):
            return True
        current = current.__cause__ or current.__context__
    return False


def generate_answers(
    answer_question: Callable[[str], dict[str, Any]],
    excluded_ids: set[str],
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_delay_seconds: float = DEFAULT_RETRY_BASE_DELAY_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    attempts = max(1, max_attempts)
    answers = {}
    for suggestion in SUGGESTIONS:
        if suggestion.question_id in excluded_ids:
            continue
        result: dict[str, Any] | None = None
        for attempt in range(1, attempts + 1):
            try:
                candidate = answer_question(suggestion.question)
                if not suggestion_answers.valid_result(candidate):
                    raise ValueError("Incomplete RAG result")
                json.dumps(candidate, allow_nan=False)
                result = candidate
                break
            except Exception as error:
                if attempt < attempts and is_retryable_error(error):
                    delay = base_delay_seconds * (2 ** (attempt - 1))
                    logger.warning(
                        "예시 답변 생성 일시 오류 (%s, %s) · %.1f초 후 재시도 (%d/%d)",
                        suggestion.question_id,
                        type(error).__name__,
                        delay,
                        attempt + 1,
                        attempts,
                    )
                    sleep(delay)
                    continue
                logger.warning(
                    "예시 답변 생성 실패 (%s, %s, 시도 %d/%d)",
                    suggestion.question_id,
                    type(error).__name__,
                    attempt,
                    attempts,
                )
                break
        if result is None:
            continue
        answers[suggestion.question_id] = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "result": result,
        }
    return answers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=suggestion_answers.cache_path())
    args = parser.parse_args(argv)

    status = news_snapshot.sync_latest_news_snapshot(force=True)
    generation = suggestion_answers.snapshot_generation(status)
    if not generation or status.updated_at is None or status.error:
        parser.error("사전 생성에 사용할 스냅샷이 준비되지 않았습니다.")

    # 뉴스 예시는 기존 #87 기준을 충족할 때만 저장한다.
    checks = evidence_report(
        load_indexed_articles(),
        now=datetime.now(timezone.utc),
        retention_days=news_retriever.get_news_retention_days(),
        parse_published_at=news_retriever.parse_published_at,
    )
    excluded_ids = {SUGGESTIONS[check["suggestion_index"]].question_id for check in checks if not check["ok"]}
    for question_id in sorted(excluded_ids):
        logger.warning("예시 답변 근거 부족 (%s)", question_id)

    answers = generate_answers(rag.ask_finflow, excluded_ids)
    current = news_snapshot.sync_latest_news_snapshot(force=True)
    if current.error or suggestion_answers.snapshot_generation(current) != generation:
        parser.error("답변 생성 중 스냅샷이 변경되어 결과를 저장하지 않았습니다.")

    suggestion_answers.write_cache(args.output, {
        "schema_version": suggestion_answers.CACHE_SCHEMA_VERSION,
        "snapshot_generation": generation,
        "snapshot_updated_at": status.updated_at.isoformat(),
        "suggestion_list_hash": suggestion_answers.suggestion_list_hash(SUGGESTIONS),
        "pipeline_version": suggestion_answers.pipeline_version(),
        "answers": answers,
    })
    print(f"예시 답변 {len(answers)}/{len(SUGGESTIONS)}개 저장 · {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
