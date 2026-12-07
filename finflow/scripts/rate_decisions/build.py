"""기준금리 결정 카드 데이터를 만든다(#55).

2004년 이후 기준금리가 바뀐 결정마다 다음을 모은다.
- 금통위 결정·발표일과 적용일(ECOS 변경일), 이전·새 금리
- 한국은행 '통화정책방향' 보도자료(국문보도자료 HWP)의 본문 전체(raw_text)와 결정 이유 문단(reason_text)
- ECOS 코스피·원/달러 종가의 발표일 기준 1일·1주·1달 변화율
- 결정 이유 요약(Gemini). 결정마다 한 번만 만들어 summaries.json에 저장하고 다시 만들지 않는다.

단계:
    python -m scripts.rate_decisions.build collect     # 한국은행·ECOS에서 수집 → work/decisions.json
    python -m scripts.rate_decisions.build summarize   # 요약이 없거나 지침이 바뀐 결정만 요약 → summaries.json (Gemini)
    python -m scripts.rate_decisions.build export      # 합쳐서 검증 → cards.json(앱) · work/rows.jsonl(BigQuery)
    python -m scripts.rate_decisions.build load        # BigQuery 적재. 기본 dry-run
    python -m scripts.rate_decisions.build load --execute --confirm-table <project>.<dataset>.<table>

사건 날짜는 값이 바뀐 날(적용일)이 아니라 금통위 결정·발표일이다.
발표일은 한국은행 '통화정책방향 결정회의 일정 및 자료'에서 가져온다. 적용일과 같거나 그보다 앞선
가장 가까운 결정회의 날짜로 정하고, 차이가 MAX_ANNOUNCEMENT_GAP_DAYS를 넘으면 실패로 처리한다.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

FINFLOW_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = FINFLOW_ROOT / "data" / "rate_decisions"
WORK_DIR = DATA_DIR / "work"  # 원본 HTML·HWP·ECOS 응답과 중간 산출물. 저장소에 넣지 않는다.
SUMMARIES_PATH = DATA_DIR / "summaries.json"
CARDS_PATH = DATA_DIR / "cards.json"

PROJECT_ID = "melodic-furnace-501500-g4"
DATASET_ID = "finflow"
TABLE_NAME = "rate_decisions"
BQ_LOCATION = "asia-northeast3"

FIRST_DATE = date(2004, 1, 1)  # 2000~2003년 9건은 HWP 3.0이라 아직 넣지 않는다(#109).
MAX_ANNOUNCEMENT_GAP_DAYS = 3

ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/{start}/{end}/{stat}/D/{since}/{until}/{item}"
BASE_RATE = ("722Y001", "0101000")  # 한국은행 기준금리(일별, 적용일 기준)
MARKETS = {
    # 코스피 종가
    "kospi": ("802Y001", "0001000"),
    # 원/달러 종가(15:30). 매매기준율(731Y001)은 아침에 전날 시세로 정해져 발표일 반응을 담지 못한다.
    "usdkrw": ("731Y003", "0000003"),
}

BOK = "https://www.bok.or.kr"
MEETING_PAGE = BOK + "/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755&pYear={year}"
USER_AGENT = "Mozilla/5.0 (FinFlow rate decision collector)"

# 장 마감 뒤 발표한 결정(예외 목록). 여기 없는 결정은 장중 발표로 본다.
# 장 마감 뒤 발표면 발표일 종가가 발표 전 값이라, 그 종가를 기준값으로 쓴다.
AFTER_CLOSE_ANNOUNCEMENTS: dict[str, dict[str, str]] = {
    "2020-03-16": {
        "time": "16:30 임시회의",
        "source": "https://www.newsis.com/view/NISX20200316_0000957725",
        "note": "뉴시스: '한은은 16일 오후 4시30분 임시 금융통화위원회를 열고 기준금리를 이같이 인하했다'. 적용은 3월 17일.",
    },
}
# 장중 발표인지 따로 확인한 임시회의. 예외 목록에는 넣지 않고 근거만 남긴다.
CHECKED_INTRADAY_ANNOUNCEMENTS: dict[str, dict[str, str]] = {
    "2008-10-27": {
        "time": "오전(10:02 이전) 임시회의",
        "source": "https://www.etoday.co.kr/news/view/191133",
        "note": "이투데이 '한은, 기준금리 연4.25%로 0.75%p 전격 인하(종합)' 입력 2008-10-27 10:02. 당시 장 09:00~15:00.",
    },
}

# ---------------------------------------------------------------- 순수 함수(테스트 대상)

@dataclass(frozen=True)
class RateChange:
    effective_date: date
    previous_rate: float
    new_rate: float


@dataclass(frozen=True)
class Meeting:
    meeting_date: date
    statement_hwp_path: str | None  # 국문보도자료 HWP 내려받기 경로
    statement_pdf_path: str | None  # 국문보도자료 PDF 직접 경로(/fileSrc/...)


def rate_changes(rows: list[tuple[date, float]]) -> list[RateChange]:
    """일별 기준금리에서 값이 바뀐 날만. 첫 값은 변경이 아니다."""
    out: list[RateChange] = []
    previous: float | None = None
    for day, value in rows:
        if previous is not None and value != previous:
            out.append(RateChange(day, previous, value))
        previous = value
    return out


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def parse_meetings(page: str, year: int) -> list[Meeting]:
    """결정회의 일정 페이지 한 해치에서 회의 날짜와 결정문(국문보도자료) 첨부를 읽는다."""
    meetings: list[Meeting] = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        found = re.search(r"(\d{2})월\s*(\d{2})일\s*\(([월화수목금토일])\)", _text(row))
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if not found or not cells:
            continue
        statement = cells[0]
        hwp = pdf = None
        for href, label in re.findall(r'<a[^>]*href="([^"]*fileDown[^"]*)"[^>]*>(.*?)</a>', statement, re.S):
            if _text(label).lower().endswith(".hwp") and hwp is None:
                hwp = html.unescape(href)
        viewer = re.search(r'viewer\.html\?file=([^"&]+)', statement)
        if viewer:
            pdf = urllib.parse.unquote(html.unescape(viewer.group(1)))
        meetings.append(Meeting(date(year, int(found.group(1)), int(found.group(2))), hwp, pdf))
    return meetings


def match_announcement(effective: date, meetings: list[Meeting]) -> Meeting:
    """적용일과 같거나 그보다 앞선 가장 가까운 결정회의. 너무 멀면 실패."""
    earlier = [m for m in meetings if m.meeting_date <= effective]
    if not earlier:
        raise ValueError(f"{effective} 이전 결정회의가 없습니다.")
    meeting = max(earlier, key=lambda m: m.meeting_date)
    gap = (effective - meeting.meeting_date).days
    if gap > MAX_ANNOUNCEMENT_GAP_DAYS:
        raise ValueError(f"{effective} 변경과 가장 가까운 결정회의({meeting.meeting_date})가 {gap}일 떨어져 있습니다.")
    return meeting


REASON_MARKERS = ("판단하였다", "판단하였음", "판단했다")
STATEMENT_END = re.compile(r"^(\(\s*붙\s*임|\(\s*별\s*첨|<\s*참\s*고|\[\s*참\s*고|[ⅠⅡⅢⅣⅤ])")


def _compact(text: str) -> str:
    return re.sub(r"[\s「」『』<>]", "", text)


def extract_statement(paragraphs: list[str]) -> list[str]:
    """붙임의 '통화정책방향'(의결문) 문단들.

    표지(보도자료 첫 장)에도 결정 문장이 있어서, 표지 뒤 '(붙임…)'이 나온 다음의 '통화정책방향' 제목부터 읽는다.
    끝은 다음 붙임·별첨·참고 또는 로마숫자 제목(예: 'Ⅱ. 공개시장조작 대상증권 확대')이다.
    """
    attached = next(
        (i for i, p in enumerate(paragraphs) if _compact(p).startswith("(붙임") and "참조" not in p),
        None,
    )
    if attached is None:
        raise ValueError("붙임을 찾지 못했습니다.")
    title = next((i for i in range(attached, len(paragraphs)) if _compact(paragraphs[i]) == "통화정책방향"), None)
    if title is None:
        raise ValueError("붙임에서 '통화정책방향' 제목을 찾지 못했습니다.")
    out: list[str] = []
    for paragraph in paragraphs[title + 1:]:
        if STATEMENT_END.match(paragraph):
            break
        out.append(paragraph)
    if not out or not out[0].startswith("□"):
        raise ValueError("의결문 첫 문단이 '□'로 시작하지 않습니다.")
    return out


def choose_reason(statement: list[str]) -> tuple[str, str]:
    """(reason_text, reason_format).

    - reason_paragraph: 결정과 이유를 한 문단에 쓴 형식(2020-03-16, 2022-07 이후). "판단하였다"가 든 첫 '□' 문단.
    - first_paragraph: 그 밖의 형식. 의결문의 '□' 첫 문단이다. 2007~2022-05는 결정 문장뿐이고,
      2004~2006은 경기 평가로 시작한다. 이유가 여러 문단에 나뉘어 있어 요약은 의결문 전체로 만든다.
    """
    for paragraph in statement:
        if paragraph.startswith("□") and any(marker in paragraph for marker in REASON_MARKERS):
            return paragraph.removeprefix("□").strip(), "reason_paragraph"
    return statement[0].removeprefix("□").strip(), "first_paragraph"


def summary_source(row: dict[str, Any]) -> str:
    """요약을 만들 글. 이유가 한 문단이면 그 문단, 아니면 의결문 전체."""
    return row["reason_text"] if row["reason_format"] == "reason_paragraph" else row["statement_text"]


def add_month(day: date) -> date:
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


HORIZONS = ("1d", "1w", "1m")


def market_changes(series: list[tuple[date, float]], decision: date, after_close: bool) -> dict[str, Any]:
    """발표일 기준 1일·1주·1달 변화율(%).

    - 기준값: 발표 직전 종가. 장중 발표는 전 영업일, 장 마감 뒤 발표는 발표일 종가.
    - 1일: 발표 뒤 첫 종가
    - 1주·1달: 발표일 +7일, +1개월과 같거나 그 직전인 마지막 영업일 종가
    - 아직 기간이 끝나지 않았으면(시세가 그 날짜까지 없으면) 값을 비운다.
    """
    series = sorted(series)
    before = [x for x in series if (x[0] <= decision if after_close else x[0] < decision)]
    after = [x for x in series if (x[0] > decision if after_close else x[0] >= decision)]
    if not before:
        raise ValueError(f"{decision} 이전 시세가 없습니다.")
    base_date, base = before[-1]
    last_day = series[-1][0]
    limits = {"1w": decision + timedelta(days=7), "1m": add_month(decision)}
    ends: dict[str, tuple[date, float] | None] = {"1d": after[0] if after else None}
    for horizon, limit in limits.items():
        window = [x for x in after if x[0] <= limit]
        ends[horizon] = window[-1] if window and last_day >= limit else None
    out: dict[str, Any] = {"base_date": base_date.isoformat(), "base": base}
    for horizon, end in ends.items():
        out[f"{horizon}_date"] = end[0].isoformat() if end else None
        out[f"{horizon}_value"] = end[1] if end else None
        out[f"{horizon}_pct"] = round((end[1] / base - 1) * 100, 2) if end else None
    return out


def reason_digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


SUMMARY_MAX_CHARS = 150
# 요약 지침. 이 글이 바뀌면 PROMPT_DIGEST가 바뀌고, summarize가 저장된 요약을 모두 다시 만든다.
SUMMARY_INSTRUCTIONS = f"""
이 글에 쓰인 결정 이유만 금융을 잘 모르는 사람도 이해할 수 있게 한두 문장({SUMMARY_MAX_CHARS}자 이내)으로 요약하세요.
- 글에 없는 내용(시장 반응, 이후 전망, 평가)은 넣지 마세요.
- 경기·물가 현황을 나열하지 말고, 금리를 바꾼 까닭이 드러나게 쓰세요.
- 원문의 정도 표현(예: 둔화 흐름, 다소, 점진적)을 더 센 말로 바꾸지 마세요. 원문이 '둔화 흐름'이면 '안정'으로, '하방 위험'이면 '침체'로 쓰지 마세요.
- 결정문이 '…하지만', '…지만'처럼 결정과 함께 경계한 위험을 적었다면 그 위험을 짧게 덧붙이세요.
- 금리 수치는 다시 쓰지 마세요.
- 요약 문장만 출력하세요.
""".strip()
SUMMARY_HEADER = (
    "다음은 한국은행 금융통화위원회가 {decision_date}에 기준금리를 {previous_rate:.2f}%에서 "
    "{new_rate:.2f}%로 {direction}하며 발표한 {source_label}입니다."
)
PROMPT_DIGEST = reason_digest(SUMMARY_HEADER + "\n" + SUMMARY_INSTRUCTIONS)


def build_summary_prompt(row: dict[str, Any]) -> str:
    header = SUMMARY_HEADER.format(
        decision_date=row["decision_date"], previous_rate=row["previous_rate"], new_rate=row["new_rate"],
        direction="인상" if row["new_rate"] > row["previous_rate"] else "인하",
        source_label="결정문의 결정 이유 문단" if row["reason_format"] == "reason_paragraph" else "의결문(통화정책방향)",
    )
    return f"{header}\n\n[결정문]\n{summary_source(row)}\n\n{SUMMARY_INSTRUCTIONS}"


def merge(decisions: list[dict[str, Any]], summaries: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """수집 결과에 저장된 요약을 붙인다. 요약이 없거나 이유 문단·요약 지침이 바뀌었으면 실패."""
    rows = []
    for decision in decisions:
        summary = summaries.get(decision["decision_date"])
        if summary is None:
            raise ValueError(f"{decision['decision_date']} 요약이 없습니다. summarize를 먼저 실행하세요.")
        if summary["source_digest"] != reason_digest(summary_source(decision)):
            raise ValueError(
                f"{decision['decision_date']} 결정 이유 문단이 요약을 만든 때와 다릅니다. "
                "요약을 다시 만들려면 summarize --redo <날짜>로 명시하세요."
            )
        if summary.get("prompt_digest") != PROMPT_DIGEST:
            raise ValueError(
                f"{decision['decision_date']} 요약 지침이 요약을 만든 때와 다릅니다. summarize를 다시 실행하세요."
            )
        rows.append({
            **decision,
            "reason_summary": summary["summary"],
            "summary_model": summary["model"],
            "summary_created_at": summary["created_at"],
            "summary_source": "reason_text" if decision["reason_format"] == "reason_paragraph" else "statement_text",
        })
    return rows


def card(row: dict[str, Any]) -> dict[str, Any]:
    """앱이 읽는 카드 필드. 본문 전체(raw_text)는 BigQuery에만 둔다."""
    keep = (
        "decision_date", "effective_date", "previous_rate", "new_rate", "change_bp", "direction",
        "announced_after_close", "reason_text", "reason_format", "statement_text", "reason_summary",
        "source_page_url", "press_release_pdf_url",
    )
    return {key: row[key] for key in keep} | {name: row[name] for name in MARKETS}


# ---------------------------------------------------------------- 수집(네트워크)

def _session():
    import requests

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def _cached(path: Path, fetch) -> bytes:
    if path.exists():
        return path.read_bytes()
    data = fetch()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    time.sleep(0.3)  # 한국은행 서버에 연달아 요청하지 않는다.
    return data


def ecos_daily(session, stat: str, item: str, since: date, until: date) -> list[tuple[date, float]]:
    key = os.environ["ECOS_API_KEY"]
    cache = WORK_DIR / "ecos" / f"{stat}_{item}_{since:%Y%m%d}_{until:%Y%m%d}.json"

    def fetch() -> bytes:
        rows, start = [], 1
        while True:
            url = ECOS_URL.format(key=key, start=start, end=start + 999, stat=stat,
                                  since=f"{since:%Y%m%d}", until=f"{until:%Y%m%d}", item=item)
            body = session.get(url, timeout=60).json()
            block = body.get("StatisticSearch")
            if block is None:
                raise RuntimeError(f"ECOS {stat}/{item} 응답 오류: {body.get('RESULT')}")
            rows += [{"TIME": r["TIME"], "DATA_VALUE": r["DATA_VALUE"]} for r in block["row"]]
            start += 1000
            if start > int(block["list_total_count"]):
                return json.dumps(rows).encode()

    rows = json.loads(_cached(cache, fetch))
    return [(datetime.strptime(r["TIME"], "%Y%m%d").date(), float(r["DATA_VALUE"])) for r in rows if r["DATA_VALUE"]]


def meetings_for(session, year: int) -> list[Meeting]:
    page = _cached(WORK_DIR / "bok" / f"meetings_{year}.html",
                   lambda: session.get(MEETING_PAGE.format(year=year), timeout=60).content)
    return parse_meetings(page.decode("utf-8", "ignore"), year)


def statement_hwp(session, meeting: Meeting) -> Path:
    path = WORK_DIR / "bok" / f"statement_{meeting.meeting_date}.hwp"
    if meeting.statement_hwp_path is None:
        raise ValueError(f"{meeting.meeting_date} 결정문 HWP 첨부가 없습니다.")
    page = MEETING_PAGE.format(year=meeting.meeting_date.year)

    def fetch() -> bytes:
        session.get(page, timeout=60)  # 내려받기에는 같은 페이지의 쿠키와 Referer가 필요하다.
        response = session.get(BOK + meeting.statement_hwp_path, headers={"Referer": page}, timeout=60)
        if not response.content.startswith(b"\xd0\xcf\x11\xe0"):
            raise RuntimeError(f"{meeting.meeting_date} 결정문이 HWP 5.x가 아닙니다(받은 앞부분 {response.content[:8]!r}).")
        return response.content

    _cached(path, fetch)
    return path


def collect() -> list[dict[str, Any]]:
    from dotenv import load_dotenv

    from .hwp import paragraphs

    load_dotenv(FINFLOW_ROOT / ".env")
    session = _session()
    today = date.today()
    changes = [c for c in rate_changes(ecos_daily(session, *BASE_RATE, date(1999, 5, 6), today))
               if c.effective_date >= FIRST_DATE]
    meetings = [m for year in range(FIRST_DATE.year - 1, today.year + 1) for m in meetings_for(session, year)]
    print(f"금리 변경 {len(changes)}건, 결정회의 {len(meetings)}회", file=sys.stderr)

    markets = {name: ecos_daily(session, stat, item, FIRST_DATE - timedelta(days=30), today)
               for name, (stat, item) in MARKETS.items()}
    collected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    for change in changes:
        meeting = match_announcement(change.effective_date, meetings)
        decided = meeting.meeting_date
        key = decided.isoformat()
        after_close = key in AFTER_CLOSE_ANNOUNCEMENTS
        timing = AFTER_CLOSE_ANNOUNCEMENTS.get(key) or CHECKED_INTRADAY_ANNOUNCEMENTS.get(key)
        texts = paragraphs(statement_hwp(session, meeting))
        statement = extract_statement(texts)
        reason_text, reason_format = choose_reason(statement)
        rows.append({
            "decision_date": key,
            "effective_date": change.effective_date.isoformat(),
            "previous_rate": change.previous_rate,
            "new_rate": change.new_rate,
            "change_bp": round((change.new_rate - change.previous_rate) * 100),
            "direction": "인상" if change.new_rate > change.previous_rate else "인하",
            "announced_after_close": after_close,
            "announcement_time_note": timing["note"] if timing else None,
            "announcement_time_source": timing["source"] if timing else None,
            "press_release_title": next((t for t in texts if t.startswith("제 목")), None),
            "source_page_url": MEETING_PAGE.format(year=decided.year),
            "press_release_pdf_url": BOK + meeting.statement_pdf_path if meeting.statement_pdf_path else None,
            "raw_text": "\n".join(texts),
            "statement_text": "\n".join(statement),
            "reason_text": reason_text,
            "reason_format": reason_format,
            **{name: market_changes(series, decided, after_close) for name, series in markets.items()},
            "collected_at": collected_at,
        })
    return rows


# ---------------------------------------------------------------- 요약(Gemini, 결정마다 한 번)

def make_summary(call, prompt: str) -> str:
    """요약을 만든다. 길이를 넘으면 한 번 더 요청하고, 그래도 넘으면 실패."""
    summary = " ".join(call(prompt).split())
    if len(summary) > SUMMARY_MAX_CHARS:
        retry = f"{prompt}\n\n앞서 만든 요약이 {len(summary)}자라 너무 깁니다. 반드시 {SUMMARY_MAX_CHARS}자 이내로 다시 쓰세요."
        summary = " ".join(call(retry).split())
    if len(summary) > SUMMARY_MAX_CHARS:
        raise ValueError(f"요약이 {SUMMARY_MAX_CHARS}자를 넘습니다({len(summary)}자): {summary}")
    return summary


def summarize(decisions: list[dict[str, Any]], summaries: dict[str, dict[str, Any]], call, model: str,
              redo: set[str] = frozenset()) -> dict[str, dict[str, Any]]:
    """요약이 없거나 다른 지침으로 만든 결정만 만든다.

    결정 이유 문단이 바뀐 요약은 redo에 날짜를 명시해야만 다시 만든다(merge가 실패로 알려 준다).
    """
    made = 0
    for decision in decisions:
        key = decision["decision_date"]
        saved = summaries.get(key)
        if saved is not None and key not in redo and saved.get("prompt_digest") == PROMPT_DIGEST:
            continue
        summaries[key] = {
            "summary": make_summary(call, build_summary_prompt(decision)),
            "source_digest": reason_digest(summary_source(decision)),
            "prompt_digest": PROMPT_DIGEST,
            "model": model,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        made += 1
    print(f"요약 새로 만듦 {made}개, 저장된 요약 {len(summaries) - made}개 그대로", file=sys.stderr)
    return dict(sorted(summaries.items()))


# ---------------------------------------------------------------- BigQuery

def bq_schema():
    from google.cloud import bigquery

    F = bigquery.SchemaField
    market_fields = [F("base_date", "DATE"), F("base", "FLOAT")]
    for horizon in HORIZONS:
        market_fields += [F(f"{horizon}_date", "DATE"), F(f"{horizon}_value", "FLOAT"), F(f"{horizon}_pct", "FLOAT")]
    return [
        F("decision_date", "DATE", mode="REQUIRED", description="금통위 결정·발표일"),
        F("effective_date", "DATE", mode="REQUIRED", description="적용일(ECOS 722Y001 변경일)"),
        F("previous_rate", "FLOAT", mode="REQUIRED"),
        F("new_rate", "FLOAT", mode="REQUIRED"),
        F("change_bp", "INTEGER", mode="REQUIRED"),
        F("direction", "STRING", mode="REQUIRED", description="인상 또는 인하"),
        F("announced_after_close", "BOOLEAN", mode="REQUIRED", description="장 마감 뒤 발표(예외 목록)"),
        F("announcement_time_note", "STRING"),
        F("announcement_time_source", "STRING"),
        F("press_release_title", "STRING"),
        F("source_page_url", "STRING", description="한국은행 결정회의 일정 및 자료(해당 연도)"),
        F("press_release_pdf_url", "STRING"),
        F("raw_text", "STRING", mode="REQUIRED", description="국문보도자료 HWP 본문 전체(문단마다 줄바꿈)"),
        F("statement_text", "STRING", mode="REQUIRED", description="붙임 통화정책방향(의결문) 문단들"),
        F("reason_text", "STRING", mode="REQUIRED",
          description="결정 이유 문단. reason_paragraph면 '판단하였다'가 든 '□' 문단, first_paragraph면 의결문의 '□' 첫 문단"),
        F("reason_format", "STRING", mode="REQUIRED", description="reason_paragraph 또는 first_paragraph"),
        F("reason_summary", "STRING", mode="REQUIRED", description="결정 이유 요약(결정마다 한 번 생성)"),
        F("summary_model", "STRING", mode="REQUIRED"),
        F("summary_created_at", "TIMESTAMP", mode="REQUIRED"),
        F("summary_source", "STRING", mode="REQUIRED", description="요약을 만든 글: reason_text 또는 statement_text"),
        F("kospi", "RECORD", fields=market_fields, description="ECOS 802Y001/0001000 코스피 종가"),
        F("usdkrw", "RECORD", fields=market_fields, description="ECOS 731Y003/0000003 원/달러 종가(15:30)"),
        F("collected_at", "TIMESTAMP", mode="REQUIRED"),
    ]


def load(rows_path: Path, execute: bool, confirm_table: str | None) -> None:
    table_id = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_NAME}"
    count = sum(1 for _ in rows_path.open())
    print(f"대상 {table_id}, {count}행, WRITE_TRUNCATE(기존 내용을 지우고 새로 씀)")
    if not execute:
        print(f"[dry-run] 실제 적재: --execute --confirm-table {table_id}")
        return
    if confirm_table != table_id:
        raise SystemExit(f"--confirm-table {table_id} 를 그대로 입력하세요.")
    from google.cloud import bigquery

    client = bigquery.Client(project=PROJECT_ID, location=BQ_LOCATION)
    config = bigquery.LoadJobConfig(
        schema=bq_schema(),
        source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    with rows_path.open("rb") as handle:
        client.load_table_from_file(handle, table_id, job_config=config).result()
    table = client.get_table(table_id)
    table.description = "기준금리 결정 카드(#55): 2004년 이후 금리 변경 결정, 결정 이유, 코스피·원/달러 변화율"
    client.update_table(table, ["description"])
    print(f"적재 완료: {client.get_table(table_id).num_rows}행")


# ---------------------------------------------------------------- CLI

def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    temp.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("collect", help="한국은행·ECOS에서 수집")
    s = sub.add_parser("summarize", help="요약이 없거나 지침이 바뀐 결정만 요약(Gemini)")
    s.add_argument("--redo", action="append", default=[], help="이 결정일의 요약을 다시 만든다(명시할 때만)")
    sub.add_parser("export", help="요약을 합쳐 cards.json과 BigQuery용 rows.jsonl을 만든다")
    ld = sub.add_parser("load", help="BigQuery 적재(기본 dry-run)")
    ld.add_argument("--execute", action="store_true")
    ld.add_argument("--confirm-table")
    args = parser.parse_args()

    decisions_path = WORK_DIR / "decisions.json"
    rows_path = WORK_DIR / "rows.jsonl"
    if args.command == "collect":
        rows = collect()
        _write_json(decisions_path, rows)
        print(f"{len(rows)}건 → {decisions_path.relative_to(FINFLOW_ROOT)}", file=sys.stderr)
    elif args.command == "summarize":
        from dotenv import load_dotenv

        load_dotenv(FINFLOW_ROOT / ".env")
        from src.llm import generate_answer, get_model_name

        saved = json.loads(SUMMARIES_PATH.read_text()) if SUMMARIES_PATH.exists() else {}
        result = summarize(json.loads(decisions_path.read_text()), saved, generate_answer, get_model_name(),
                           set(args.redo))
        _write_json(SUMMARIES_PATH, result)
    elif args.command == "export":
        rows = merge(json.loads(decisions_path.read_text()), json.loads(SUMMARIES_PATH.read_text()))
        rows_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        latest = max(r["decision_date"] for r in rows)
        _write_json(CARDS_PATH, {"through": latest,
                                 "cards": [card(r) for r in sorted(rows, key=lambda r: r["decision_date"], reverse=True)]})
        print(f"{len(rows)}건 → {CARDS_PATH.relative_to(FINFLOW_ROOT)}, {rows_path.relative_to(FINFLOW_ROOT)}",
              file=sys.stderr)
    else:
        load(rows_path, args.execute, args.confirm_table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
