"""기준금리 결정 카드(#55): 수집 규칙과 카드 화면. 모두 오프라인."""

from __future__ import annotations

import json
from datetime import date

import pytest
from streamlit.testing.v1 import AppTest

import src.llm as llm
import utils.event_logger as event_logger
from conftest import PROJECT_ROOT, make_chroma
from scripts.rate_decisions.build import (
    AFTER_CLOSE_ANNOUNCEMENTS,
    SUMMARY_MAX_CHARS,
    Meeting,
    card,
    choose_reason,
    extract_statement,
    market_changes,
    match_announcement,
    merge,
    parse_meetings,
    rate_changes,
    summarize,
)
from src import rate_decisions

APP_PATH = str(PROJECT_ROOT / "app_ui.py")


# ---------------------------------------------------------------- 사건 날짜

def test_rate_changes_skip_first_value_and_unchanged_days():
    rows = [(date(2020, 3, 15), 1.25), (date(2020, 3, 16), 1.25), (date(2020, 3, 17), 0.75), (date(2020, 3, 18), 0.75)]

    assert [(c.effective_date, c.previous_rate, c.new_rate) for c in rate_changes(rows)] == [
        (date(2020, 3, 17), 1.25, 0.75)
    ]


def test_parse_meetings_reads_date_and_statement_attachments():
    page = """
    <table><tr><th>회의일자</th></tr>
    <tr><td><span>03월 16일(월)</span>
      <a href="/portal/cmmn/file/fileDown.do?menuNo=200755&amp;atchFileId=abc&amp;fileSn=1">국문보도자료(2003).hwp</a>
      <a href="/portal/cmmn/file/fileDown.do?menuNo=200755&amp;atchFileId=abc&amp;fileSn=2">국문보도자료(2003).pdf</a>
      <a href="/static/jslibrary/pdfjs/viewer.html?file=%2FfileSrc%2Fportal%2Fabc%2F2%2Fx.pdf">보기</a></td>
      <td></td></tr></table>
    """
    [meeting] = parse_meetings(page, 2020)

    assert meeting.meeting_date == date(2020, 3, 16)
    assert meeting.statement_hwp_path.endswith("atchFileId=abc&fileSn=1")
    assert meeting.statement_pdf_path == "/fileSrc/portal/abc/2/x.pdf"


def test_announcement_is_the_meeting_not_the_effective_date():
    meetings = [Meeting(date(2020, 2, 27), None, None), Meeting(date(2020, 3, 16), None, None)]

    # 2020-03-16 임시회의에서 의결·발표하고 03-17부터 적용했다.
    assert match_announcement(date(2020, 3, 17), meetings).meeting_date == date(2020, 3, 16)


def test_announcement_too_far_from_change_fails():
    with pytest.raises(ValueError):
        match_announcement(date(2020, 3, 17), [Meeting(date(2020, 3, 1), None, None)])


# ---------------------------------------------------------------- 결정 이유

COVER = [
    "제 목 : 통화정책방향",
    "□ 금융통화위원회는 기준금리를 1.75%에서 2.25%로 상향 조정하여 통화정책을 운용하기로 하였음",
    "(붙임 참조)",
    "문의처: 통화정책국",
]


def test_new_format_reason_paragraph_is_the_judgement_paragraph():
    paragraphs = COVER + [
        "(붙임)", "통화정책방향",
        "□ 금융통화위원회는 기준금리를 1.75%에서 2.25%로 상향 조정하여 통화정책을 운용하기로 하였다. 높은 물가상승세가 지속되어 선제적 대응이 중요하다고 판단하였다.",
        "□ 세계경제는 성장세가 약화되었다.",
        "(별첨)", "□ 조건부 금리전망",
    ]
    statement = extract_statement(paragraphs)

    assert len(statement) == 2  # 표지 결정 문장과 별첨은 빠진다.
    reason, kind = choose_reason(statement)
    assert kind == "reason_paragraph"
    assert reason.endswith("판단하였다.")


def test_emergency_format_takes_the_later_judgement_paragraph():
    paragraphs = COVER + [
        "(붙임)", "Ⅰ", "한국은행 기준금리 50bp 인하", "통화정책방향",
        "□ 금융통화위원회는 2020년 3월 17일부터 기준금리를 1.25%에서 0.75%로 하향 조정하여 운용하기로 하였다.",
        "□ 코로나19가 확산되면서 … 줄여나갈 필요가 있다고 판단하였다.",
        "Ⅱ", "금융중개지원대출 금리 인하",
    ]
    reason, kind = choose_reason(extract_statement(paragraphs))

    assert kind == "reason_paragraph"
    assert reason.startswith("코로나19")


def test_old_format_keeps_first_box_paragraph():
    paragraphs = COVER + [
        "(붙 임)", "통화정책방향",
        "□ 금융통화위원회는 기준금리를 5.00%에서 5.25%로 상향조정하여 통화정책을 운용하기로 하였음",
        "□ 최근 국내 경기는 둔화되고 있는 것으로 판단됨",
    ]
    statement = extract_statement(paragraphs)
    reason, kind = choose_reason(statement)

    assert kind == "first_paragraph"
    assert reason.startswith("금융통화위원회는")
    assert len(statement) == 2


def test_reference_block_statement_is_found():
    # 2008-10-27: 붙임 아래 <참고> 「통화정책방향」에 의결문이 있다.
    paragraphs = COVER + [
        "(붙 임)", "Ⅰ. 한국은행 기준금리 인하", "□ 요약 문장",
        "<참 고>", "「통화정책방향」",
        "□ 금융통화위원회는 기준금리를 5.00%에서 4.25%로 하향조정하여 통화정책을 운용하기로 하였음",
        "□ 이와 같이 기준금리를 큰 폭으로 인하한 것은 신용경색 현상이 나타남에 따라서임",
        "Ⅱ. 공개시장조작 대상증권 확대",
    ]
    assert len(extract_statement(paragraphs)) == 2


# ---------------------------------------------------------------- 변화율

SERIES = [(date(2024, 10, 10), 100.0), (date(2024, 10, 11), 101.0), (date(2024, 10, 18), 99.0),
          (date(2024, 11, 11), 110.0), (date(2024, 11, 12), 111.0)]


def test_intraday_announcement_uses_previous_close():
    result = market_changes(SERIES, date(2024, 10, 11), after_close=False)

    assert result["base_date"] == "2024-10-10"
    assert (result["1d_date"], result["1d_pct"]) == ("2024-10-11", 1.0)
    assert (result["1w_date"], result["1w_pct"]) == ("2024-10-18", -1.0)
    assert (result["1m_date"], result["1m_pct"]) == ("2024-11-11", 10.0)


def test_after_close_announcement_uses_same_day_close():
    result = market_changes(SERIES, date(2024, 10, 11), after_close=True)

    assert result["base_date"] == "2024-10-11"
    assert result["1d_date"] == "2024-10-18"


def test_unfinished_horizon_is_left_empty():
    result = market_changes(SERIES[:3], date(2024, 10, 11), after_close=False)

    assert result["1w_pct"] == -1.0
    assert result["1m_pct"] is None and result["1m_date"] is None


def test_after_close_list_has_source_for_every_entry():
    assert "2020-03-16" in AFTER_CLOSE_ANNOUNCEMENTS
    assert all(entry["source"].startswith("https://") for entry in AFTER_CLOSE_ANNOUNCEMENTS.values())


# ---------------------------------------------------------------- 요약은 한 번만

def decision(day: str = "2024-10-11", reason: str = "물가가 안정되어 … 적절하다고 판단하였다.") -> dict:
    return {"decision_date": day, "previous_rate": 3.5, "new_rate": 3.25, "reason_text": reason,
            "reason_format": "reason_paragraph", "statement_text": "□ " + reason}


def test_summary_is_made_once_and_reused():
    calls = []
    first = summarize([decision()], {}, lambda prompt: calls.append(prompt) or "물가 안정으로 인하", "m")
    again = summarize([decision()], dict(first), lambda prompt: calls.append(prompt) or "다른 요약", "m")

    assert len(calls) == 1
    assert again == first


def test_summary_is_remade_only_when_named():
    first = summarize([decision()], {}, lambda prompt: "요약1", "m")
    redone = summarize([decision()], dict(first), lambda prompt: "요약2", "m", redo={"2024-10-11"})

    assert redone["2024-10-11"]["summary"] == "요약2"


def test_merge_refuses_summary_made_from_other_text():
    summaries = summarize([decision()], {}, lambda prompt: "요약", "m")

    with pytest.raises(ValueError, match="다릅니다"):
        merge([decision(reason="바뀐 문단")], summaries)


def test_summary_made_with_other_instructions_is_remade():
    saved = summarize([decision()], {}, lambda prompt: "옛 지침 요약", "m")
    saved["2024-10-11"]["prompt_digest"] = "old"

    with pytest.raises(ValueError, match="지침"):
        merge([decision()], saved)
    remade = summarize([decision()], saved, lambda prompt: "새 지침 요약", "m")

    assert remade["2024-10-11"]["summary"] == "새 지침 요약"
    merge([decision()], remade)


def test_summary_prompt_keeps_degree_words_and_caveats():
    prompts = []
    summarize([decision()], {}, lambda prompt: prompts.append(prompt) or "요약", "m")

    assert "정도 표현" in prompts[0]
    assert "…하지만" in prompts[0]
    assert f"{SUMMARY_MAX_CHARS}자 이내" in prompts[0]


def test_long_summary_is_asked_again_then_refused():
    replies = iter(["가" * (SUMMARY_MAX_CHARS + 1), "짧은 요약"])
    made = summarize([decision()], {}, lambda prompt: next(replies), "m")
    assert made["2024-10-11"]["summary"] == "짧은 요약"

    with pytest.raises(ValueError, match="넘습니다"):
        summarize([decision()], {}, lambda prompt: "가" * (SUMMARY_MAX_CHARS + 1), "m")


def test_old_format_summary_is_made_from_the_whole_statement():
    old = {**decision(), "reason_format": "first_paragraph", "reason_text": "결정 문장",
           "statement_text": "□ 결정 문장\n□ 경기 둔화로 판단됨"}
    prompts = []
    summarize([old], {}, lambda prompt: prompts.append(prompt) or "요약", "m")

    assert "경기 둔화로 판단됨" in prompts[0]


# ---------------------------------------------------------------- 저장된 카드 데이터

def test_saved_cards_cover_2004_onward_without_raw_text():
    data = rate_decisions.load_cards()
    cards = data["cards"]

    assert len(cards) == 52
    assert min(c["decision_date"] for c in cards) >= "2004-01-01"
    assert all(c["reason_summary"] and c["reason_text"] for c in cards)
    assert all("raw_text" not in c for c in cards)  # 본문 전체는 BigQuery에만 둔다.
    assert {c["direction"] for c in cards} == {"인상", "인하"}


def test_saved_cards_match_saved_summaries():
    summaries = json.loads((PROJECT_ROOT / "data" / "rate_decisions" / "summaries.json").read_text())

    for item in rate_decisions.load_cards()["cards"]:
        assert item["reason_summary"] == summaries[item["decision_date"]]["summary"]


def test_card_drops_raw_text():
    row = {**decision(), "effective_date": "2024-10-11", "change_bp": -25, "direction": "인하",
           "announced_after_close": False, "reason_summary": "요약", "source_page_url": "u",
           "press_release_pdf_url": "p", "raw_text": "전체", "kospi": {}, "usdkrw": {}}

    assert "raw_text" not in card(row)


def test_recent_same_direction_returns_latest_three():
    cards = [{"decision_date": d, "direction": k} for d, k in [
        ("2024-10-11", "인하"), ("2024-11-28", "인하"), ("2025-02-25", "인하"), ("2025-05-29", "인하"),
        ("2026-07-16", "인상"),
    ]]

    assert rate_decisions.latest_direction(cards) == "인상"
    assert [c["decision_date"] for c in rate_decisions.recent_same_direction(cards, "인하")] == [
        "2025-05-29", "2025-02-25", "2024-11-28"
    ]


# ---------------------------------------------------------------- 카드 화면

def _no_real_llm(*args, **kwargs):
    raise AssertionError("카드 화면에서 Gemini가 호출되었습니다.")


@pytest.fixture
def card_page(isolated, monkeypatch):
    _, local_chroma = isolated
    make_chroma(local_chroma, terms=3, news=2)
    monkeypatch.chdir(PROJECT_ROOT)
    monkeypatch.setattr(event_logger, "send_event", lambda *a, **k: False)
    monkeypatch.setattr(llm, "generate_answer", _no_real_llm)
    monkeypatch.setattr(llm, "load_gemini_client", _no_real_llm)
    at = AppTest.from_file(APP_PATH, default_timeout=120).run()
    at.sidebar.radio[0].set_value("기준금리 결정 카드").run()
    assert not at.exception
    return at


def card_titles(at: AppTest) -> list[str]:
    return [m.value for m in at.markdown if str(m.value).startswith("#### ")]


def test_card_page_shows_three_latest_same_direction_with_disclaimer(card_page):
    cards = rate_decisions.load_cards()["cards"]
    direction = rate_decisions.latest_direction(cards)
    expected = rate_decisions.recent_same_direction(cards, direction)

    assert card_titles(card_page) == [f"#### {rate_decisions.format_date(c['decision_date'])}" for c in expected]
    assert any(rate_decisions.DISCLAIMER in i.value for i in card_page.info)
    text = "\n".join(str(m.value) for m in card_page.markdown)
    assert all(c["reason_summary"] in text for c in expected)


def test_switching_direction_shows_other_direction(card_page):
    cards = rate_decisions.load_cards()["cards"]
    other = next(d for d in rate_decisions.DIRECTIONS if d != rate_decisions.latest_direction(cards))

    card_page.button_group(key="rate_direction").set_value(other).run()

    expected = rate_decisions.recent_same_direction(cards, other)
    assert card_titles(card_page) == [f"#### {rate_decisions.format_date(c['decision_date'])}" for c in expected]
    assert any(rate_decisions.DISCLAIMER in i.value for i in card_page.info)
