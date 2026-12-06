"""RAG 단계별 소요 시간을 측정한다."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from time import perf_counter


class StageTimer:
    """with timer.stage("이름"): 블록의 실행 시간을 밀리초로 기록한다."""

    def __init__(self, on_stage: Callable[[str], None] | None = None) -> None:
        self._started = perf_counter()
        self._stages: dict[str, float] = {}
        # 단계에 들어갈 때 이름을 알린다. 화면의 진행 문구를 바꾸는 데 쓴다.
        self._on_stage = on_stage

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        if self._on_stage is not None:
            self._on_stage(name)
        started = perf_counter()
        try:
            yield
        finally:
            # 예외가 나도 그때까지 걸린 시간을 남겨 어느 단계에서 실패했는지 보이게 한다.
            elapsed_ms = (perf_counter() - started) * 1000
            self._stages[name] = self._stages.get(name, 0.0) + elapsed_ms

    def mark(self, name: str) -> None:
        """요청 시작부터 지금까지의 시간을 name으로 한 번만 기록한다.

        단계 소요 시간이 아니라 시점이다. 예: 첫 답변 조각이 도착한 시점.
        """
        if name not in self._stages:
            self._stages[name] = (perf_counter() - self._started) * 1000

    def as_dict(self) -> dict[str, float]:
        """단계별 시간과 전체 시간(total)을 반올림해 반환한다."""
        result = {name: round(ms, 1) for name, ms in self._stages.items()}
        result["total"] = round((perf_counter() - self._started) * 1000, 1)
        return result
