"""프로세스가 처음 화면을 그릴 때의 단계별 시간을 한 번만 로그로 남긴다.

Cloud Run은 접속이 없으면 인스턴스를 내리므로, 새 인스턴스의 첫 방문자는
무거운 모듈 import와 스냅샷 동기화를 모두 기다린다. Streamlit은 화면을 다시 그릴 때마다
app_ui.py를 다시 실행하지만 이 모듈은 프로세스 안에서 한 번만 불러와지므로,
첫 실행의 값만 남는다.
"""

from __future__ import annotations

import json
from threading import Lock

LOG_PREFIX = "[첫 화면 시간]"

_stages: dict[str, float] = {}
_reported = False
_lock = Lock()


def record_once(name: str, milliseconds: float) -> None:
    """단계 시간을 기록한다. 같은 이름이 이미 있으면 첫 값을 유지한다."""
    with _lock:
        if not _reported:
            _stages.setdefault(name, round(milliseconds, 1))


def report_once() -> dict[str, float] | None:
    """기록한 단계 시간을 표준 출력에 한 번만 남기고 반환한다."""
    global _reported

    with _lock:
        if _reported:
            return None
        _reported = True
        stages = dict(_stages)

    print(f"{LOG_PREFIX} {json.dumps(stages, ensure_ascii=False)}", flush=True)
    return stages
