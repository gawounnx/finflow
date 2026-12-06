"""질문 한 건의 단계별 처리 시간을 로그 한 줄로 남긴다.

Cloud Run은 표준 출력을 그대로 로그로 모으므로, 수집 서버가 꺼져 있어도
Logs Explorer에서 "[질문 처리 시간]"으로 찾아 질문마다 어느 단계가 느렸는지 볼 수 있다.
질문 원문은 남기지 않는다(길이만 남김).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

LOG_PREFIX = "[질문 처리 시간]"


def log_question_timings(
    outcome: str,
    timings_ms: Mapping[str, float] | None,
    **fields: Any,
) -> dict[str, Any]:
    """결과(ok/error), 단계별 시간(ms), 추가 정보를 JSON 한 줄로 출력하고 반환한다.

    timings_ms는 ask_finflow의 결과나 예외에 붙은 값을 그대로 넘긴다.
    단계 시간(query_analysis 등), 시점(sources_ready_at, answer_first_chunk_at),
    전체 시간(total)이 들어 있다. 실패하면 실패 전까지의 단계만 들어 있다.
    """
    record: dict[str, Any] = {"outcome": outcome}
    record.update({key: value for key, value in fields.items() if value is not None})
    record["timings_ms"] = dict(timings_ms or {})

    print(f"{LOG_PREFIX} {json.dumps(record, ensure_ascii=False)}", flush=True)
    return record


def timing_properties(timings_ms: Mapping[str, float] | None) -> dict[str, float]:
    """이벤트 properties에 넣을 수 있게 단계 시간을 평평한 숫자 필드로 바꾼다.

    예: {"query_analysis": 812.3, "total": 9001.0}
    → {"query_analysis_ms": 812.3, "total_ms": 9001.0}
    기존 이벤트 필드가 모두 숫자·문자열이라 수집 서버 형식을 바꾸지 않으려고 중첩하지 않는다.
    """
    return {f"{name}_ms": value for name, value in (timings_ms or {}).items()}
