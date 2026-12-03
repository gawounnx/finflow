"""평가 보고서(JSON)의 단계별 응답 시간을 PR·README용 마크다운 표로 출력한다.

python -m scripts.rag.latency_table before.json            # 한 번의 측정
python -m scripts.rag.latency_table before.json after.json # 개선 전후 비교
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


STAGE_LABELS = {
    "query_analysis": "질문 분석 (Gemini)",
    "term_search": "용어 벡터 검색",
    "term_rerank": "용어 재정렬 (Gemini)",
    "news_search": "뉴스 하이브리드 검색",
    "answer_generation": "답변 생성 (Gemini)",
    "total": "**전체**",
}


def load_latency(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    latency = report.get("summary", {}).get("latency")
    if not latency or not latency.get("warm_stages_ms"):
        raise ValueError(f"{path}에 warm 요청 시간 기록이 없습니다. 질문이 2개 이상인 평가 결과가 필요합니다.")
    return latency


def format_ms(stage: dict[str, Any] | None) -> str:
    if stage is None:
        return "—"
    share = stage.get("share_of_total")
    share_text = f" ({share:.0%})" if share is not None and share < 1 else ""
    return f"{stage['mean'] / 1000:.2f}s{share_text}"


def build_table(before: dict[str, Any], after: dict[str, Any] | None = None) -> str:
    stages = list(before["warm_stages_ms"])
    if after:
        stages += [name for name in after["warm_stages_ms"] if name not in stages]
    stages.sort(key=lambda name: name == "total")

    if after:
        lines = ["| 단계 | Before 평균 | After 평균 | 변화 |", "|---|---|---|---|"]
    else:
        lines = ["| 단계 | 평균 (비중) | p50 | p95 |", "|---|---|---|---|"]

    for name in stages:
        label = STAGE_LABELS.get(name, name)
        b = before["warm_stages_ms"].get(name)
        if after:
            a = after["warm_stages_ms"].get(name)
            change = f"{(a['mean'] - b['mean']) / b['mean']:+.0%}" if a and b and b["mean"] else "—"
            lines.append(f"| {label} | {format_ms(b)} | {format_ms(a)} | {change} |")
        else:
            lines.append(f"| {label} | {format_ms(b)} | {b['p50'] / 1000:.2f}s | {b['p95'] / 1000:.2f}s |")

    note = f"warm 요청 {before['warm_count']}건 기준"
    if after:
        note += f" → {after['warm_count']}건"
    cold_total = (before["cold_request_ms"] or {}).get("total")
    if cold_total is not None:
        note += f" · 첫 요청(cold) {cold_total / 1000:.2f}s 별도"
    def label(name: str | None) -> str:
        return STAGE_LABELS.get(name, name) if name else "—"

    bottleneck = f"병목: **{label(before['bottleneck'])}**"
    if after:
        bottleneck = f"병목: **{label(before['bottleneck'])}** → **{label(after['bottleneck'])}**"
    lines.append("")
    lines.append(f"{bottleneck} · {note}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="평가 보고서의 단계별 응답 시간을 마크다운 표로 출력합니다.")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        before = load_latency(args.before)
        after = load_latency(args.after) if args.after else None
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(build_table(before, after))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
