"""기준금리 결정 카드 데이터를 읽는다(#55).

카드 데이터(data/rate_decisions/cards.json)는 scripts/rate_decisions/build.py가 만든다.
결정 이유 요약도 거기서 결정마다 한 번 만들어 저장한다. 앱은 읽기만 하고 Gemini를 부르지 않는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CARDS_PATH = Path(__file__).resolve().parents[1] / "data" / "rate_decisions" / "cards.json"
DIRECTIONS = ("인상", "인하")
CARDS_SHOWN = 3
DISCLAIMER = (
    "변화율은 발표 전후 시장이 움직인 정도일 뿐, 금리 결정 때문이라고 단정할 수 없습니다. "
    "같은 기간의 다른 사건도 함께 영향을 줍니다."
)
MARKET_LABELS = {"kospi": "코스피", "usdkrw": "원/달러 환율"}
HORIZON_LABELS = {"1d": "1일", "1w": "1주", "1m": "1달"}


def load_cards(path: Path = CARDS_PATH) -> dict[str, Any]:
    return json.loads(path.read_text())


def latest_direction(cards: list[dict[str, Any]]) -> str:
    """가장 최근 결정의 방향."""
    return max(cards, key=lambda c: c["decision_date"])["direction"]


def recent_same_direction(cards: list[dict[str, Any]], direction: str, n: int = CARDS_SHOWN) -> list[dict[str, Any]]:
    """같은 방향(인상/인하)의 가장 최근 결정 n건, 최근 순."""
    same = [c for c in cards if c["direction"] == direction]
    return sorted(same, key=lambda c: c["decision_date"], reverse=True)[:n]


def format_pct(value: float | None) -> str:
    if value is None:
        return "기간 진행 중"
    return f"{value:+.2f}%"


def format_date(value: str) -> str:
    year, month, day = value.split("-")
    return f"{year}년 {int(month)}월 {int(day)}일"


def rate_headline(card: dict[str, Any]) -> str:
    change = card["change_bp"] / 100
    return f"{card['previous_rate']:.2f}% → {card['new_rate']:.2f}% ({change:+.2f}%p {card['direction']})"


def decision_text(card: dict[str, Any]) -> tuple[str, str]:
    """(제목, 본문). 이유가 한 문단이면 그 문단, 아니면 의결문 전체를 보여준다."""
    if card["reason_format"] == "reason_paragraph":
        return "결정 이유 문단", card["reason_text"]
    return "의결문(통화정책방향) 전체", card["statement_text"]


def market_rows(card: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for key, label in MARKET_LABELS.items():
        market = card[key]
        row = {"지표": label}
        for horizon, horizon_label in HORIZON_LABELS.items():
            row[horizon_label] = format_pct(market[f"{horizon}_pct"])
        rows.append(row)
    return rows


def base_caption(card: dict[str, Any]) -> str:
    """기준값(발표 직전 종가) 설명. 좁은 화면에서 표가 잘리지 않게 표 밖에 둔다."""
    parts = [f"{label} {card[key]['base']:,.2f}({card[key]['base_date']})" for key, label in MARKET_LABELS.items()]
    return "기준: 발표 직전 종가 · " + ", ".join(parts)
