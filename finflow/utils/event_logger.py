"""FinFlow 사용자 행동 이벤트를 남긴다.

1. 표준 출력에 JSON 한 줄(log_type=finflow_event)을 남긴다. Cloud Run이 이 줄을
   구조화 로그(jsonPayload)로 모으고, 로그 싱크 finflow-app-events가 BigQuery
   finflow_analytics 데이터셋으로 옮긴다. 수집 서버가 없어도 방문 기록이 쌓인다.
   익명 세션 ID·이벤트 종류·질문 길이 같은 값만 남기고, 질문 원문·IP·User-Agent는 남기지 않는다.
2. 로그 수집 서버로도 보낸다(#51). send_event는 이벤트를 대기열에 넣고 바로 돌아오고,
   전송은 백그라운드 스레드 하나가 순서대로 맡으므로 화면 처리 시간이 늘지 않는다.
"""

import json
import os
import queue
import threading
from datetime import datetime, timezone
from typing import Any

import requests


LOG_COLLECTOR_URL = (
    os.getenv("LOG_COLLECTOR_URL", "").strip()
    or "http://127.0.0.1:8080"
)
# 수집 서버가 멈춰도 메모리가 계속 늘지 않도록 대기 이벤트 수에 상한을 둔다.
# 넘치면 새 이벤트를 버린다. 분석용 이벤트라 화면 응답보다 우선하지 않는다.
MAX_PENDING_EVENTS = 1000
REQUEST_TIMEOUT_SECONDS = 2
# 로그 싱크가 이 값으로 앱 이벤트 줄만 골라 BigQuery로 보낸다. 바꾸면 싱크 필터도 바꿔야 한다.
EVENT_LOG_TYPE = "finflow_event"

_pending: "queue.Queue[dict[str, Any]]" = queue.Queue(maxsize=MAX_PENDING_EVENTS)
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()


def _post_event(payload: dict[str, Any]) -> bool:
    """이벤트 하나를 수집 서버에 보낸다. 실패는 로그만 남긴다."""
    try:
        response = requests.post(
            f"{LOG_COLLECTOR_URL}/events",
            json=payload,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

        if not response.ok:
            print(f"[로그 전송 실패] 상태 코드: {response.status_code}")
            print(f"[전송 payload] {payload}")
            print(f"[API 응답] {response.text}")
            return False

        print(f"[로그 전송 성공] {response.status_code}")
        return True

    except requests.RequestException as error:
        print(f"[로그 전송 오류] {error}")
        return False


def _drain_forever() -> None:
    while True:
        payload = _pending.get()
        try:
            _post_event(payload)
        except Exception as error:  # 예상 못 한 오류로 전송 스레드가 멈추지 않게 한다.
            print(f"[로그 전송 오류] {type(error).__name__}: {error}")
        finally:
            _pending.task_done()


def _ensure_worker() -> None:
    global _worker

    if _worker is not None and _worker.is_alive():
        return

    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            # 데몬 스레드라 프로세스가 끝날 때 남은 이벤트는 보내지 못할 수 있다.
            _worker = threading.Thread(
                target=_drain_forever,
                name="finflow-event-sender",
                daemon=True,
            )
            _worker.start()


def log_event_line(
    payload: dict[str, Any], *, automated: bool = False, internal_device: bool = False
) -> dict[str, Any]:
    """이벤트를 Cloud Logging이 구조화 로그로 읽는 JSON 한 줄로 출력하고 그 내용을 반환한다."""
    record = {
        "log_type": EVENT_LOG_TYPE,
        "message": f"[이벤트] {payload['event_type']}",
        **payload,
        "automated": automated,
        "internal_device": internal_device,
    }
    print(json.dumps(record, ensure_ascii=False), flush=True)
    return record


def send_event(
    event_type: str,
    session_id: str,
    page: str = "finflow",
    properties: dict[str, Any] | None = None,
    *,
    automated: bool = False,
    internal_device: bool = False,
) -> bool:
    """이벤트를 로그 한 줄로 남기고 수집 서버 전송 대기열에 넣는다.

    automated는 헤드리스 브라우저 같은 자동화 접속이면 True다. 로그 줄에만 남겨
    방문 집계에서 뺄 수 있게 하고, 수집 서버로 보내는 형식은 바꾸지 않는다.
    internal_device는 운영자 본인의 기기로 표시한 브라우저면 True다(src/internal_device.py).
    automated와 같이 로그 줄에만 남긴다.
    대기열에 넣었으면 True, 대기열이 가득 차 버렸으면 False(로그 줄은 그래도 남는다).
    """

    payload = {
        "event_type": event_type,
        "session_id": session_id,
        "page": page,
        "properties": properties or {},
        "occurred_at": datetime.now(timezone.utc).isoformat(),
    }

    log_event_line(payload, automated=automated, internal_device=internal_device)

    try:
        _pending.put_nowait(payload)
    except queue.Full:
        print(
            f"[로그 전송 생략] 대기 이벤트가 {MAX_PENDING_EVENTS}건을 넘었습니다: "
            f"{event_type}"
        )
        return False

    _ensure_worker()
    return True


def flush(timeout: float = 5.0) -> bool:
    """대기 중인 이벤트를 모두 보낼 때까지 최대 timeout초 기다린다. 다 보냈으면 True."""
    done = threading.Event()

    def wait() -> None:
        _pending.join()
        done.set()

    threading.Thread(target=wait, daemon=True).start()
    return done.wait(timeout)
