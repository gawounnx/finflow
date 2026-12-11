from __future__ import annotations

from time import perf_counter

# 새 인스턴스의 첫 실행에서는 아래 import(chromadb, streamlit 등)가 첫 화면 시간의
# 대부분을 차지한다. 걸린 시간을 src.startup_timing으로 남긴다.
_SCRIPT_STARTED = perf_counter()

import html
import re
import time
from pathlib import Path
from datetime import datetime
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import streamlit as st

from src.news_snapshot import (
    DATA_SETUP_GUIDE,
    NewsSnapshotStatus,
    sync_latest_news_snapshot,
)
from src.news_retriever import get_news_retention_days
from src.pipeline_status import (
    PipelineHealth,
    PipelineState,
    evaluate_pipeline,
    format_kst,
)
from src import internal_device, rate_decisions, request_timing, startup_timing, suggestion_answers
from src.rag import ask_finflow
from src.suggestions import SUGGESTED_QUESTIONS, SUGGESTIONS
from utils.event_logger import send_event

startup_timing.record_once("app_imports_ms", (perf_counter() - _SCRIPT_STARTED) * 1000)


def load_css(css_path: str = "styles/main.css") -> None:
    """외부 CSS 파일을 읽어 Streamlit 화면에 적용합니다."""
    path = Path(css_path)

    if not path.exists():
        st.warning(f"CSS 파일을 찾지 못했습니다: {css_path}")
        return

    try:
        css = path.read_text(encoding="utf-8")
    except OSError as error:
        st.warning(f"CSS 파일을 읽지 못했습니다: {error}")
        return

    st.markdown(
        f"<style>{css}</style>",
        unsafe_allow_html=True,
    )


def render_header() -> None:
    """프로젝트 제목과 핵심 설명을 출력합니다."""
    st.title("FinFlow")
    st.subheader("금융용어를 쉽게 설명하는 AI 금융 지식 검색 서비스")

    st.markdown(
        """
        FinFlow는 한국은행 경제금융용어와 최신 금융뉴스를 연결하여,
        어려운 금융 개념과 실제 시장 상황을 함께 설명하는
        하이브리드 RAG 기반 금융 학습 서비스입니다.
        """
    )


def render_sidebar() -> str:
    """FinFlow의 왼쪽 내비게이션 메뉴를 출력합니다."""
    with st.sidebar:
        st.markdown(
            '<div class="ff-brand">FinFlow</div>'
            '<div class="ff-brand-sub">금융 개념과 최신 뉴스를 함께</div>',
            unsafe_allow_html=True,
        )

        selected_page = st.radio(
            "메뉴",
            [
                "AI 금융 검색",
                RATE_DECISIONS_PAGE,
                "데이터 파이프라인",
                "프로젝트 정보",
            ],
            label_visibility="collapsed",
        )

        st.button(
            "새 질문",
            icon=":material/add:",
            width="stretch",
            on_click=reset_search,
            key="new_search",
        )

    return selected_page


def format_pipeline_updated_at(status: NewsSnapshotStatus) -> str:
    """최근 데이터 갱신 시각을 한국 시간으로 표시합니다."""
    return format_kst(status.updated_at)


def describe_pipeline_schedule(health: PipelineHealth) -> str:
    """마지막 갱신 시각과 다음 예정 시각을 한 줄로 만듭니다."""
    return (
        f"최근 갱신: {format_kst(health.last_updated)} · "
        f"다음 예정: {format_kst(health.next_scheduled)}"
    )


def render_pipeline_state(health: PipelineHealth) -> None:
    """상태별 배지를 출력합니다. 데이터 없음과 확인 오류를 구분합니다."""
    if health.state is PipelineState.ON_SCHEDULE:
        st.success("정기 갱신 정상 (매일 08·12·18시)")
    elif health.state is PipelineState.DELAYED:
        st.warning(
            f"뉴스 갱신 지연: {format_kst(health.missed_run)} 회차 미반영"
        )
    elif health.state is PipelineState.NO_DATA:
        st.error("검색 데이터 준비 필요")
    elif health.state is PipelineState.CHECK_ERROR:
        st.error("최신 스냅샷 확인 오류 (기존 데이터로 서비스 중)")
    else:
        st.info("로컬 데이터 사용 중 (정기 갱신 대상 아님)")


STATUS_TONES = {
    PipelineState.ON_SCHEDULE: "ok",
    PipelineState.DELAYED: "warn",
    PipelineState.NO_DATA: "error",
    PipelineState.CHECK_ERROR: "error",
    PipelineState.LOCAL: "muted",
}


def describe_pipeline_message(health: PipelineHealth) -> str:
    """상태별 한 줄 설명. 데이터 없음과 확인 오류를 구분합니다."""
    if health.state is PipelineState.ON_SCHEDULE:
        return "매일 08·12·18시에 새 뉴스를 반영해요"
    if health.state is PipelineState.DELAYED:
        return f"{format_kst(health.missed_run)} 회차가 아직 반영되지 않았어요"
    if health.state is PipelineState.NO_DATA:
        return "검색 데이터 준비 필요"
    if health.state is PipelineState.CHECK_ERROR:
        return "최신 데이터를 확인하지 못해 기존 데이터로 답하고 있어요"
    return "로컬 데이터라 정기 갱신 대상이 아니에요"


def render_status_summary(health: PipelineHealth) -> None:
    """갱신 상태 카드. 최근 갱신·다음 예정을 각각 한 줄에 둡니다."""
    tone = STATUS_TONES[health.state]
    detail = (
        f'<p class="ff-status-detail">{html.escape(health.detail)}</p>'
        if health.detail
        else ""
    )

    st.markdown(
        compact_html(f"""
        <div class="ff-status ff-status--{tone}">
            <div class="ff-status-head">
                <span class="ff-dot" aria-hidden="true"></span>
                <span class="ff-status-label">{html.escape(health.label)}</span>
            </div>
            <p class="ff-status-msg">{html.escape(describe_pipeline_message(health))}</p>
            <dl class="ff-status-rows">
                <div><dt>최근 갱신</dt><dd>{format_kst(health.last_updated)}</dd></div>
                <div><dt>다음 예정</dt><dd>{format_kst(health.next_scheduled)}</dd></div>
            </dl>
            {detail}
        </div>
        """),
        unsafe_allow_html=True,
    )


def render_topbar(status: NewsSnapshotStatus) -> None:
    """페이지 제목과 뉴스 갱신 상태를 출력합니다."""
    title_col, status_col = st.columns([3, 2], gap="large")

    with title_col:
        # 서비스 차별점 한 줄(설문 의견 "단순 한 분야 AI"): 일반 AI 답변과 달리 공식 정의와
        # 최근 기사를 근거로 답하고, 쓴 근거를 원문 링크와 함께 보여준다.
        st.markdown(
            compact_html(f"""
            <section class="ff-hero">
                <p class="ff-eyebrow">AI 금융 검색</p>
                <h1>궁금한 금융 개념을 물어보세요</h1>
                <p class="ff-hero-desc">
                    한국은행 공식 용어 정의와 최근 {get_news_retention_days()}일 기사를 근거로 답하고,
                    쓴 근거를 원문 링크와 함께 보여드려요.
                </p>
            </section>
            """),
            unsafe_allow_html=True,
        )

    with status_col:
        render_status_summary(evaluate_pipeline(status))


def render_pipeline(status: NewsSnapshotStatus) -> None:
    """FinFlow 데이터 파이프라인 상태를 시각적으로 보여줍니다."""
    st.markdown("## 데이터 파이프라인")
    st.caption(
        "금융용어와 금융뉴스가 수집·검증·임베딩되어 "
        "RAG 검색에 연결되는 전체 흐름입니다."
    )

    status_col, updated_col = st.columns([1, 3])

    health = evaluate_pipeline(status)

    with status_col:
        render_pipeline_state(health)

    with updated_col:
        st.caption(describe_pipeline_schedule(health))

    st.write("")

    metric_cols = st.columns(4)

    with metric_cols[0]:
        with st.container(border=True):
            st.caption("신규 금융뉴스")
            st.metric("Articles", "80건")

    with metric_cols[1]:
        with st.container(border=True):
            st.caption("BigQuery")
            st.metric("Rows", "373건")

    with metric_cols[2]:
        with st.container(border=True):
            st.caption("Vector Data")
            st.metric("Chunks", "1,121개")

    with metric_cols[3]:
        with st.container(border=True):
            st.caption("처리 시간")
            st.metric("Duration", "2m 14s")

    st.write("")
    st.markdown("### 전체 처리 흐름")

    pipeline_steps = [
        ("Naver News API", "금융뉴스 수집"),
        ("Raw JSON", "원본 데이터 저장"),
        ("GCS", "원본 백업"),
        ("BigQuery", "메타데이터 적재"),
        ("Quality Filter", "중복·관련성 검증"),
        ("Chunking", "문장 단위 분할"),
        ("Embedding", "텍스트 벡터화"),
        ("ChromaDB", "벡터 저장"),
        ("Gemini RAG", "근거 기반 답변"),
    ]

    for index, (name, description) in enumerate(pipeline_steps):
        with st.container(border=True):
            left, right = st.columns([1, 4])

            with left:
                st.markdown(f"**{index + 1:02d}**")

            with right:
                st.markdown(f"**{name}**")
                st.caption(description)

        if index < len(pipeline_steps) - 1:
            st.markdown(
                "<div style='text-align:center; color:#98A2B3; "
                "font-size:24px;'>↓</div>",
                unsafe_allow_html=True,
            )

    st.write("")

    term_tab, news_tab, logs_tab = st.tabs(
        [
            "금융용어 파이프라인",
            "금융뉴스 파이프라인",
            "최근 실행 로그",
        ]
    )

    with term_tab:
        st.markdown(
            """
            **한국은행 경제금융용어 PDF**  
            → 텍스트 추출 및 품질 검증  
            → 문장 기반 청킹  
            → SentenceTransformer 임베딩  
            → ChromaDB `financial_terms` 저장
            """
        )

        st.info("금융용어 770개 · 벡터 청크 1,121개")

    with news_tab:
        st.markdown(
            """
            **네이버 금융뉴스 API**  
            → 중복 제거 및 금융 관련성 검증  
            → GCS 원본 백업  
            → BigQuery 누적 적재  
            → 뉴스 청킹 및 임베딩  
            → ChromaDB `financial_news` 갱신
            """
        )

        st.info("현재 BigQuery 누적 373건")

    with logs_tab:
        st.write(
            {
                "상태": health.label,
                "최근 스냅샷": format_pipeline_updated_at(status),
                "다음 예정 갱신": format_kst(health.next_scheduled),
                "미반영 회차": format_kst(health.missed_run)
                if health.missed_run
                else "없음",
                "스냅샷 세대": status.generation or "확인 불가",
            }
        )

        if status.error:
            st.error(f"상태 확인 오류: {status.error}")

    with st.expander("향후 확장 계획"):
        st.markdown(
            """
            - 한국은행 ECOS 경제지표 연동
            - 주가 시계열 데이터 결합
            - DART 공시 데이터 추가
            - 질문 기간에 따른 동적 검색 범위 고도화
            - 검색 품질 평가 및 운영 모니터링
            """
        )


def render_statistics() -> None:
    """프로젝트의 주요 데이터 규모를 카드로 출력합니다."""
    st.header("프로젝트 규모")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("금융용어", "770개")

    with col2:
        st.metric("벡터 데이터", "1,121개")

    with col3:
        st.metric("Vector DB", "ChromaDB")


def extract_answer(result: Any) -> str:
    """RAG 실행 결과에서 답변 문자열을 안전하게 추출합니다."""
    if isinstance(result, str):
        return result

    if isinstance(result, dict):
        for key in ("answer", "response", "generated_answer"):
            value = result.get(key)

            if isinstance(value, str):
                return value

    return str(result)


def extract_references(result: Any) -> list[dict[str, Any]]:
    """RAG 결과에서 검색 근거 목록을 안전하게 추출합니다."""
    if not isinstance(result, dict):
        return []

    for key in ("references", "retrieved_terms", "search_results", "sources"):
        value = result.get(key)

        if isinstance(value, list):
            return [
                item
                for item in value
                if isinstance(item, dict)
            ]

    return []


def extract_reference_terms(
    references: list[dict[str, Any]],
) -> list[str]:
    """RAG 검색 근거에서 금융용어 이름을 추출합니다."""
    terms: list[str] = []

    for reference in references:
        metadata = reference.get("metadata", {})

        if not isinstance(metadata, dict):
            metadata = {}

        candidates = [
            reference.get("term"),
            reference.get("title"),
            reference.get("keyword"),
            metadata.get("term"),
            metadata.get("title"),
            metadata.get("keyword"),
        ]

        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                terms.append(candidate.strip())
                break

    return list(dict.fromkeys(terms))


def highlight_terms_in_answer(
    answer: str,
    terms: list[str],
) -> str:
    """답변 본문에서 각 금융용어가 처음 나오는 곳만 강조합니다."""
    # Gemini가 강조용 Markdown을 반환해도 HTML 화면에 별표가 노출되지
    # 않도록 렌더링 전에 강조 구분자를 제거합니다.
    clean_answer = answer.replace("*", "")
    valid_terms = sorted(
        {term.strip() for term in terms if isinstance(term, str) and len(term.strip()) >= 2},
        key=len,
        reverse=True,
    )
    if not valid_terms:
        return html.escape(clean_answer).replace("\n", "<br>")

    # 원문에서 겹치는 용어는 긴 쪽을 우선하고, 각 조각을 출력할 때 이스케이프한다.
    pattern = re.compile("|".join(re.escape(term) for term in valid_terms), re.IGNORECASE)
    seen: set[str] = set()
    parts: list[str] = []
    end = 0
    for match in pattern.finditer(clean_answer):
        parts.append(html.escape(clean_answer[end:match.start()]))
        term = match.group()
        key = term.casefold()
        escaped = html.escape(term)
        if key not in seen:
            escaped = f'<mark class="financial-term-highlight">{escaped}</mark>'
            seen.add(key)
        parts.append(escaped)
        end = match.end()
    parts.append(html.escape(clean_answer[end:]))

    return "".join(parts).replace("\n", "<br>")


def extract_news_sources(result: Any) -> list[dict[str, Any]]:
    """RAG 결과에서 금융 뉴스 목록을 안전하게 추출합니다."""
    if not isinstance(result, dict):
        return []

    news_sources = result.get("news_sources", [])

    if not isinstance(news_sources, list):
        return []

    return [
        news
        for news in news_sources
        if isinstance(news, dict)
    ]


def extract_query_analysis(result: Any) -> dict[str, Any]:
    """RAG 결과에서 Gemini 질문 분석 결과를 추출합니다."""
    if not isinstance(result, dict):
        return {}

    query_analysis = result.get("query_analysis", {})

    if not isinstance(query_analysis, dict):
        return {}

    return query_analysis


def extract_rerank_info(result: Any) -> dict[str, Any]:
    """RAG 결과에서 금융용어 재정렬 정보를 추출합니다."""
    if not isinstance(result, dict):
        return {}

    rerank_info = result.get("rerank_info", {})

    if not isinstance(rerank_info, dict):
        return {}

    return rerank_info


# ask_finflow의 처리 단계별 진행 문구.
STAGE_PROGRESS_TEXT = {
    "query_analysis": "질문을 이해하고 있어요",
    "term_search": "관련 금융용어를 찾고 있어요",
    "term_rerank": "질문에 맞는 금융용어를 고르고 있어요",
    "news_search": "최근 뉴스를 찾고 있어요",
    "answer_generation": "답변을 작성하고 있어요",
}


def choose_suggestion(index: int) -> None:
    """예시 질문을 입력창에 넣고, 이어지는 실행에서 바로 제출되게 합니다.

    버튼 콜백이라 화면 스크립트보다 먼저 실행된다. 입력창 값(search_question)을
    여기서 바꾸면 이번 실행의 입력창에 그대로 보인다.
    """
    clicked_at = perf_counter()
    suggestion = SUGGESTIONS[index]
    question = suggestion.question
    st.session_state.search_question = question
    st.session_state.suggestion_submit = index
    st.session_state.suggestion_clicked_at = clicked_at
    send_event(
        event_type="suggestion_click",
        session_id=st.session_state.session_id,
        **visit_flags(),
        page="finflow-search",
        properties={
            "suggestion_index": index,
            "question_length": len(question),
        },
    )


def reset_search() -> None:
    """현재 질문과 검색 결과를 초기화합니다."""
    st.session_state.search_question = ""
    st.session_state.search_result = None
    st.session_state.pop("answered_question", None)
    st.session_state.pop("suggestion_snapshot_at", None)


def compact_html(markup: str) -> str:
    """줄바꿈·들여쓰기를 없앤 HTML. Markdown이 들여쓴 줄을 코드 블록으로 보지 않게 합니다.

    줄바꿈은 공백 하나로 바꿔 문장 속 띄어쓰기를 지키고, 태그 사이 공백만 없앱니다.
    """
    one_line = re.sub(r"\s*\n\s*", " ", markup).strip()
    return re.sub(r">\s+<", "><", one_line)


CITED_TERMS_LABEL = "참고한 금융용어"
CITED_NEWS_LABEL = "참고한 뉴스"
CITATION_LINE = re.compile(
    rf"(?P<emphasis>\*{{1,2}})?(?P<label>{CITED_TERMS_LABEL}|{CITED_NEWS_LABEL})"
    r"(?P<label_close>(?P=emphasis))?:(?P<items>.*)"
)


def match_citation_items(items: str, candidates: set[str]) -> tuple[set[str], bool]:
    """쉼표를 포함한 제목을 우선 확인하고 모든 항목의 일치 여부를 반환합니다."""
    parts = items.split(",")
    max_width = max((candidate.count(",") + 1 for candidate in candidates), default=1)
    matched: set[str] = set()
    all_matched = True
    start = 0

    while start < len(parts):
        for end in range(min(start + max_width, len(parts)), start, -1):
            item = ",".join(parts[start:end]).strip()
            if item not in candidates:
                item = re.sub(r"^(\*{1,2})(.+)\1$", r"\2", item).strip()
            if item in candidates:
                matched.add(item)
                start = end
                break
        else:
            all_matched = False
            start += 1

    return matched, all_matched


def split_answer_citations(
    answer: str,
    terms: list[str],
    news_titles: list[str],
) -> tuple[str, set[str], set[str]]:
    """답변 끝의 '참고한 금융용어/뉴스' 줄을 본문에서 분리합니다.

    실제 검색 결과의 용어·기사 제목과 일치하는 항목만 인용으로 인정하고,
    일치하지 않는 항목이 있는 줄은 본문에 그대로 둡니다.
    """
    body_lines: list[str] = []
    cited_terms: set[str] = set()
    cited_titles: set[str] = set()
    sources = {
        CITED_TERMS_LABEL: (set(terms) - {""}, cited_terms),
        CITED_NEWS_LABEL: (set(news_titles) - {""}, cited_titles),
    }

    for line in answer.splitlines():
        citation = CITATION_LINE.fullmatch(line.strip())
        if citation:
            candidates, cited = sources[citation["label"]]
            items = citation["items"]
            emphasis = citation["emphasis"]
            if emphasis and not citation["label_close"]:
                if items.startswith(emphasis):
                    items = items.removeprefix(emphasis)
                else:
                    items = items.removesuffix(emphasis)

            matched, all_matched = match_citation_items(items, candidates)
            cited.update(matched)
            if all_matched:
                continue

        body_lines.append(line)

    return "\n".join(body_lines).strip(), cited_terms, cited_titles


def format_published_at(value: str) -> str:
    """기사 발행 시각을 KST 'YYYY.MM.DD HH:MM'으로 표시합니다."""
    text = str(value or "").strip()

    if not text:
        return ""

    try:
        published = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text

    if published.tzinfo is None:
        return text

    return format_kst(published)


def safe_external_url(value: str) -> str:
    """http(s) 링크만 허용합니다. 그 밖의 값은 빈 문자열."""
    url = str(value or "").strip()
    parsed = urlparse(url)

    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url

    return ""


def strip_source_prefix(text: str, prefixes: tuple[str, ...]) -> str:
    """'금융용어: …', '뉴스 내용: …' 같은 저장용 머리말을 화면에서 뺍니다."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    kept = [
        line.split(":", 1)[1].strip()
        if any(line.startswith(prefix) for prefix in prefixes)
        else line
        for line in lines
        if not line.startswith(("금융용어:", "뉴스 제목:"))
    ]
    return " ".join(kept).strip()


def format_term_description(document: str, term: str) -> str:
    """문서 앞의 용어명과 설명 머리말을 제거하고 본문을 표시용으로 정리합니다."""
    text = document.strip()
    if text.startswith("금융용어:"):
        content = text.removeprefix("금융용어:").lstrip()
        heading = re.match(rf"{re.escape(term)}(?=\s|설명:|$)", content) if term else None
        if heading:
            text = content[heading.end():].lstrip()
        elif heading := re.match(r"[^\r\n]+?\s+(?=설명:)", content):
            text = content[heading.end():]

    text = text.removeprefix("설명:")
    return " ".join(line.strip() for line in text.splitlines() if line.strip())


def render_answer_html(answer: str, terms: list[str]) -> str:
    """강조된 답변을 문단 단위 HTML로 만듭니다."""
    highlighted = highlight_terms_in_answer(answer=answer, terms=terms)
    paragraphs = [
        re.sub(r"^(?:\s*<br>)+|(?:<br>\s*)+$", "", part).strip()
        for part in re.split(r"(?:<br>\s*){2,}", highlighted)
    ]
    return "".join(f"<p>{part}</p>" for part in paragraphs if part)


ANSWER_ANCHOR_ID = "ff-answer-anchor"

# 답변 자리의 위쪽 끝이 화면 높이의 이 비율보다 아래에 있으면 스크롤한다.
# 데스크톱처럼 답변 자리가 이미 잘 보이면 화면을 움직이지 않는다.
SCROLL_WHEN_BELOW_RATIO = 0.6
# 제출 직후에는 답변 자리 아래에 내용이 없어 스크롤할 거리가 없다.
# 근거·답변이 그려지며 페이지가 길어질 때까지 이 시간 동안 다시 시도한다.
SCROLL_RETRY_MS = 300
SCROLL_GIVE_UP_MS = 60_000


def scroll_to_answer(target: Any = st) -> None:
    """질문 제출 직후, 답변이 나올 자리로 화면을 옮긴다.

    제출할 때 한 번(진행 상황·근거·답변이 나오는 자리), 답변이 완성되어 결과 카드를
    그리기 직전에 한 번 부른다. 완성 직전에 진행용 요소를 비우면서 페이지가 잠깐
    짧아져 스크롤이 되돌아가기 때문이다.

    - 답변 자리가 이미 화면 위쪽에 보이면 움직이지 않는다.
    - 사용자가 먼저 화면을 움직이면(터치·휠·키) 더 시도하지 않는다.
    - 같은 HTML이면 다시 실행되지 않을 수 있어, 부를 때마다 다른 값(nonce)을 넣는다.
      나중에 부른 스크립트가 있으면 앞의 스크립트는 멈춘다.
    """
    nonce = uuid4().hex
    target.html(
        f"""<div id="{ANSWER_ANCHOR_ID}" data-nonce="{nonce}" style="scroll-margin-top: 4rem"></div>
<script>
(() => {{
  const selector = '#{ANSWER_ANCHOR_ID}[data-nonce="{nonce}"]';
  const started = Date.now();
  window.ffScrollNonce = "{nonce}";
  let stopped = false;
  const stop = () => {{
    stopped = true;
    for (const name of ["touchstart", "wheel", "keydown"]) document.removeEventListener(name, stop, true);
  }};
  for (const name of ["touchstart", "wheel", "keydown"]) document.addEventListener(name, stop, true);
  const attempt = () => {{
    const anchor = document.querySelector(selector);
    if (stopped || !anchor || window.ffScrollNonce !== "{nonce}" || Date.now() - started > {SCROLL_GIVE_UP_MS}) return stop();
    // 제출 직후에는 위쪽 요소가 아직 다시 그려지는 중일 수 있어, 위치만 보고 멈추지 않는다.
    // 스크롤해서 답변 자리가 위쪽에 올라온 뒤에만 멈춘다.
    if (anchor.getBoundingClientRect().top > window.innerHeight * {SCROLL_WHEN_BELOW_RATIO}) {{
      anchor.scrollIntoView({{block: "start"}});
      if (anchor.getBoundingClientRect().top <= window.innerHeight * {SCROLL_WHEN_BELOW_RATIO}) return stop();
    }}
    setTimeout(attempt, {SCROLL_RETRY_MS});
  }};
  attempt();
}})();
</script>""",
        unsafe_allow_javascript=True,
    )


def render_search_results(
    result: Any, *, question: str = "", suggestion_snapshot_at: datetime | None = None,
) -> None:
    """검색 결과: 답변 → 출처(금융용어·뉴스) → 검색 과정 순으로 보여줍니다."""
    query_analysis = extract_query_analysis(result)
    rerank_info = extract_rerank_info(result)
    references = extract_references(result)
    news_sources = extract_news_sources(result)
    answer = extract_answer(result)
    reference_terms = extract_reference_terms(references)
    news_titles = [str(news.get("title", "")).strip() for news in news_sources]
    if not question and isinstance(result, dict):
        saved_query = result.get("query")
        if isinstance(saved_query, str):
            question = saved_query.strip()

    body, cited_terms, cited_titles = split_answer_citations(
        answer=answer,
        terms=reference_terms,
        news_titles=news_titles,
    )

    with st.container(key="answer_card"):
        if suggestion_snapshot_at is not None:
            st.caption(f"{format_kst(suggestion_snapshot_at)} 뉴스 기준으로 미리 만든 답변입니다.")
        st.markdown(
            (
                '<p class="ff-eyebrow">답변한 질문</p>'
                f'<h2 class="ff-answer-q">{html.escape(question)}</h2>'
                if question
                else '<p class="ff-eyebrow">AI 답변</p>'
            )
            + '<div class="ai-answer-content">'
            + render_answer_html(body, reference_terms)
            + "</div>",
            unsafe_allow_html=True,
        )
        st.caption(
            f"금융용어 {len(references)}건 · 뉴스 {len(news_sources)}건을 "
            "찾아 답변에 활용했어요"
        )

    term_tab, news_tab = st.tabs(
        [
            f"금융용어 근거 {len(references)}",
            f"관련 뉴스 {len(news_sources)}",
        ]
    )

    with term_tab:
        if references:
            with st.container(key="term_list"):
                for index, reference in enumerate(references, start=1):
                    render_reference(reference, index, cited_terms)
        else:
            st.info("검색된 금융용어 근거가 없습니다.")

    with news_tab:
        render_news_results(news_sources, cited_titles)

    with (
        st.container(key="process_detail"),
        st.expander("검색 과정 자세히 보기", icon=":material/manage_search:"),
    ):
        render_query_analysis(query_analysis)
        render_rerank_info(rerank_info)
        st.json(
            {
                "reference_count": len(references),
                "news_count": len(news_sources),
                "query_analysis": query_analysis,
                "rerank_info": rerank_info,
            },
            expanded=False,
        )


def render_reference(
    reference: dict[str, Any],
    index: int,
    cited_terms: set[str] | None = None,
) -> None:
    """금융용어 근거 한 건. 카드 안에 상자를 겹치지 않습니다."""
    term, description, preview = describe_reference(reference, index)

    cited = bool(cited_terms) and term in cited_terms
    badge = '<span class="ff-badge">답변에 사용</span>' if cited else ""

    with st.container(key=f"term_item_{index}"):
        st.markdown(
            compact_html(f"""
            <div class="ff-item-head">
                <span class="ff-item-title">{html.escape(term)}</span>{badge}
            </div>
            <p class="ff-item-meta">한국은행 경제금융용어</p>
            {f'<p class="ff-item-body">{html.escape(preview)}</p>' if preview else ''}
            """),
            unsafe_allow_html=True,
        )

        if len(description) > len(preview.rstrip("…")):
            with st.expander("설명 전체 보기"):
                st.write(description)


def describe_reference(
    reference: dict[str, Any],
    index: int,
) -> tuple[str, str, str]:
    """금융용어 근거의 (용어, 설명 전체, 160자 미리보기)를 만듭니다."""
    metadata = reference.get("metadata", {})

    if not isinstance(metadata, dict):
        metadata = {}

    term = str(
        reference.get("term")
        or reference.get("title")
        or metadata.get("term")
        or f"검색 결과 {index}"
    ).strip()

    document = str(
        reference.get("document")
        or reference.get("text")
        or reference.get("content")
        or ""
    )
    description = format_term_description(document, term)
    preview = description
    if len(preview) > 160:
        preview = f"{preview[:160].rstrip()}…"

    return term, description, preview


def render_sources_preview(
    references: list[dict[str, Any]],
    news_sources: list[dict[str, Any]],
) -> None:
    """답변을 만드는 동안 먼저 보여 주는 근거 목록입니다.

    답변이 끝나면 같은 실행 안에서 최종 결과로 바뀌므로, key가 있는 요소를 쓰지 않습니다.
    답변이 어떤 근거를 인용했는지는 답변이 끝나야 알 수 있어 표시하지 않습니다.
    """
    st.caption(
        f"답변을 작성하는 동안 찾은 근거를 먼저 보여 드려요 · "
        f"금융용어 {len(references)}건 · 뉴스 {len(news_sources)}건"
    )

    term_items = "".join(
        compact_html(f"""
        <li class="ff-news-item">
            <div class="ff-item-head"><span class="ff-item-title">{html.escape(term)}</span></div>
            <p class="ff-item-meta">한국은행 경제금융용어</p>
            {f'<p class="ff-item-body ff-clamp">{html.escape(preview)}</p>' if preview else ''}
        </li>
        """)
        for term, _, preview in (
            describe_reference(reference, index)
            for index, reference in enumerate(references, start=1)
        )
    )
    news_items = "".join(
        render_news_article(article=article, index=index)
        for index, article in enumerate(news_sources[:6], start=1)
    )

    for items in (term_items, news_items):
        if items:
            st.markdown(f'<ul class="ff-news-list">{items}</ul>', unsafe_allow_html=True)


def render_news_article(
    article: dict[str, Any],
    index: int,
    cited: bool = False,
) -> str:
    """관련 뉴스 한 건을 목록 항목 HTML로 만듭니다."""
    title = str(
        article.get("title")
        or article.get("news_title")
        or f"관련 뉴스 {index}"
    ).strip()

    summary = strip_source_prefix(
        article.get("summary")
        or article.get("description")
        or article.get("content")
        or "",
        ("뉴스 내용:",),
    )

    published = format_published_at(
        article.get("published_at")
        or article.get("pub_date")
        or article.get("date")
        or ""
    )

    category = str(article.get("category") or article.get("section") or "").strip()

    url = safe_external_url(
        article.get("original_url")
        or article.get("url")
        or article.get("link")
        or article.get("originallink")
        or ""
    )
    source = str(article.get("source") or "").strip()
    if not source and url:
        source = urlparse(url).netloc.removeprefix("www.")

    meta = " · ".join(
        f'<span class="ff-nowrap">{html.escape(part)}</span>'
        for part in (published, category, source)
        if part
    )
    badge = '<span class="ff-badge">답변에 사용</span>' if cited else ""
    title_html = (
        f'<a class="ff-news-title" href="{html.escape(url, quote=True)}" '
        f'target="_blank" rel="noopener noreferrer">{html.escape(title)}</a>'
        if url
        else f'<span class="ff-news-title">{html.escape(title)}</span>'
    )

    return compact_html(f"""
        <li class="ff-news-item">
            <div class="ff-item-head">{title_html}{badge}</div>
            {f'<p class="ff-item-meta">{meta}</p>' if meta else ''}
            {f'<p class="ff-item-body ff-clamp">{html.escape(summary)}</p>' if summary else ''}
        </li>
    """)


def render_news_results(
    news_articles: list[dict[str, Any]],
    cited_titles: set[str] | None = None,
) -> None:
    """관련 뉴스를 최대 6건, 한 장의 목록으로 표시합니다."""
    if not news_articles:
        st.info(
            "검색된 관련 뉴스가 없습니다. "
            f"뉴스는 최근 {get_news_retention_days()}일 안에 발행된 기사만 제공합니다."
        )
        return

    cited_titles = cited_titles or set()
    items = "".join(
        render_news_article(
            article=article,
            index=index,
            cited=str(article.get("title", "")).strip() in cited_titles,
        )
        for index, article in enumerate(news_articles[:6], start=1)
    )

    st.markdown(
        f'<ul class="ff-news-list">{items}</ul>',
        unsafe_allow_html=True,
    )


def render_query_analysis(
    query_analysis: dict[str, Any],
) -> None:
    """Gemini가 만든 검색 질의를 표로 보여줍니다(검색 과정 펼침 안에서 사용)."""
    if not query_analysis:
        return

    term_queries = query_analysis.get("financial_term_queries", [])
    keywords = query_analysis.get("keywords", [])
    rows = {
        "질문 의도": query_analysis.get("intent", ""),
        "금융용어 검색어": query_analysis.get("financial_term_query", ""),
        "금융용어 세부 검색어": ", ".join(term_queries)
        if isinstance(term_queries, list)
        else "",
        "뉴스 검색어": query_analysis.get("news_query", ""),
        "핵심 키워드": ", ".join(keywords) if isinstance(keywords, list) else "",
    }

    st.markdown("**질문 분석**")
    for label, value in rows.items():
        if value:
            st.markdown(f"- {label}: {value}")

    if query_analysis.get("used_fallback", False):
        st.caption("질문 분석에 실패하여 원본 질문을 검색어로 사용했습니다.")


def render_rerank_info(
    rerank_info: dict[str, Any],
) -> None:
    """금융용어 재정렬 정보를 보여줍니다(검색 과정 펼침 안에서 사용)."""
    if not rerank_info:
        return

    st.markdown("**금융용어 재정렬**")
    st.markdown(f"- 검색 후보: {rerank_info.get('candidate_count', 0)}개")

    reason = rerank_info.get("reason", "")
    if reason:
        st.markdown(f"- 선택 이유: {reason}")

    if rerank_info.get("used_fallback", False):
        st.caption("재정렬에 실패하여 기존 검색 순서를 사용했습니다.")


def render_data_setup_notice(status: NewsSnapshotStatus) -> None:
    """검색 데이터가 없을 때 원인과 준비 방법을 안내합니다."""
    missing = ", ".join(status.missing_collections)
    st.error(
        "검색에 필요한 ChromaDB 컬렉션이 준비되지 않아 "
        f"질문을 처리할 수 없습니다. (누락·빈 컬렉션: {missing})"
    )

    with st.expander("데이터 준비 방법", expanded=True):
        st.markdown(DATA_SETUP_GUIDE)
        st.code(
            "python scripts/vectorstores/download_chroma_snapshot.py",
            language="bash",
        )

        if status.error:
            st.caption(f"상태 확인 결과: {status.error}")


def run_realtime_search(question: str, answer_anchor: Any) -> dict[str, Any]:
    """실시간 생성 중에만 단계, 근거 미리보기, 답변 스트림을 표시한다."""
    streaming_answer = st.empty()
    early_sources = st.empty()
    progress = st.empty()
    answer_so_far: list[str] = []

    def show_answer_so_far(piece: str) -> None:
        answer_so_far.append(piece)
        streaming_answer.markdown("".join(answer_so_far))

    def show_sources_first(sources: list[dict[str, Any]], news: list[dict[str, Any]]) -> None:
        with early_sources.container():
            render_sources_preview(sources, news)

    def show_stage(stage: str) -> None:
        label = STAGE_PROGRESS_TEXT.get(stage)
        if label:
            progress.status(label, state="running")

    try:
        return ask_finflow(
            question,
            on_answer_chunk=show_answer_so_far,
            on_sources=show_sources_first,
            on_stage=show_stage,
        )
    finally:
        progress.empty()
        answer_anchor.empty()
        streaming_answer.empty()
        early_sources.empty()


def render_search(status: NewsSnapshotStatus) -> None:
    """사용자 질문을 받아 FinFlow RAG를 실행합니다."""
    if not status.data_ready:
        render_data_setup_notice(status)
        return

    if "search_question" not in st.session_state:
        st.session_state.search_question = ""

    if "search_result" not in st.session_state:
        st.session_state.search_result = None

    # 예시 버튼으로 시작한 실행이면 입력창 제출과 똑같이 처리한다.
    suggestion_index = st.session_state.pop("suggestion_submit", None)
    suggestion_clicked_at = st.session_state.pop("suggestion_clicked_at", None)

    # 입력과 제출을 폼으로 묶는다.
    # - 입력 후 바로 클릭해도 첫 클릭이 제출된다 (버튼을 비활성화하지 않음).
    # - 입력창에서 Enter를 눌러도 제출된다.
    # 빈 질문은 제출 후 아래에서 경고로 처리한다.
    with st.form("search_form", border=False, enter_to_submit=True):
        search_col, button_col = st.columns(
            [8, 2],
            gap="small",
            vertical_alignment="bottom",
        )

        with search_col:
            question = st.text_input(
                "금융 질문",
                key="search_question",
                placeholder="금융용어나 시장 상황을 질문해 보세요.",
                label_visibility="collapsed",
            )

        with button_col:
            submitted = st.form_submit_button(
                "분석하기",
                key="analyze_button",
                type="primary",
                width="stretch",
            )

    with st.container(horizontal=True, key="suggestions", gap="small"):
        for index, suggested_question in enumerate(SUGGESTED_QUESTIONS):
            st.button(
                suggested_question,
                key=f"suggestion_{index}",
                width="content",
                on_click=choose_suggestion,
                args=(index,),
            )

    st.caption(
        f"뉴스 제공 범위: 최근 {get_news_retention_days()}일 안에 발행된 기사"
    )

    if suggestion_index is not None:
        submitted = True

    # 이번 실행에서 답변을 새로 만들었는지(결과 카드 앞에서 한 번 더 스크롤하기 위해).
    just_answered = False

    if submitted:
        cleaned_question = question.strip()

        if not cleaned_question:
            st.warning("질문을 입력해 주세요.")
        else:
            started_at = suggestion_clicked_at if suggestion_clicked_at is not None else perf_counter()
            saved_answer = None
            if suggestion_index is not None:
                suggestion = SUGGESTIONS[suggestion_index]
                saved_answer = suggestion_answers.lookup_answer(
                    suggestion.question_id, suggestion_answers.snapshot_generation(status),
                )
            answer_source = "precomputed" if saved_answer is not None else "realtime"
            send_event(
                event_type="record_search",
                session_id=st.session_state.session_id,
                **visit_flags(),
                page="finflow-search",
                properties={
                    "question_length": len(cleaned_question),
                    "precomputed": saved_answer is not None,
                    **(
                        {"origin": "suggestion", "suggestion_index": suggestion_index}
                        if suggestion_index is not None
                        else {"origin": "typed"}
                    ),
                },
            )

            # 새 질문을 제출하면 이전 결과부터 비운다.
            # 이 질문이 실패했을 때 이전 질문의 답변·출처가
            # 이 질문의 결과처럼 아래에 남지 않게 한다.
            st.session_state.search_result = None
            st.session_state.pop("answered_question", None)
            st.session_state.pop("suggestion_snapshot_at", None)

            # 모바일에서는 입력창·예시 아래 답변 자리가 화면 밖에 있어, 질문을 내도
            # 진행 상황이 안 보인다. 답변 자리가 화면 아래쪽에 있을 때만 그 자리로 올린다(#84).
            answer_anchor = st.empty()
            scroll_to_answer(answer_anchor)

            try:
                if saved_answer is not None:
                    result = saved_answer.result
                    st.session_state.suggestion_snapshot_at = saved_answer.snapshot_updated_at
                    answer_anchor.empty()
                else:
                    result = run_realtime_search(cleaned_question, answer_anchor)

                st.session_state.search_result = result
                st.session_state.answered_question = cleaned_question
                just_answered = True

            except Exception as error:
                # ask_finflow는 실패한 단계까지의 시간을 예외에 붙여 다시 던진다.
                timings_ms = getattr(error, "timings_ms", None)
                request_timing.log_question_timings(
                    "error",
                    timings_ms,
                    question_length=len(cleaned_question),
                    error_type=type(error).__name__,
                    answer_source=answer_source,
                    latency_ms=round((perf_counter() - started_at) * 1000, 1),
                )

                send_event(
                    event_type="client_error",
                    session_id=st.session_state.session_id,
                    **visit_flags(),
                    page="finflow-search",
                    properties={
                        "question_length": len(cleaned_question),
                        "error_type": type(error).__name__,
                        "error_code": "llm_request_failed",
                        **request_timing.timing_properties(timings_ms),
                    },
                )

                scroll_to_answer()
                st.error(
                    "답변을 생성하는 중 오류가 발생했습니다. "
                    "잠시 후 다시 시도해 주세요."
                )

                with st.expander("오류 상세 정보"):
                    st.code(str(error))

    result = st.session_state.search_result

    if result is not None:
        if just_answered:
            scroll_to_answer()
        render_search_results(
            result,
            question=st.session_state.get("answered_question", ""),
            suggestion_snapshot_at=st.session_state.get("suggestion_snapshot_at"),
        )
        if just_answered:
            timings_ms = result.get("timings_ms") if saved_answer is None and isinstance(result, dict) else None
            fields = {
                "question_length": len(cleaned_question),
                "reference_count": len(extract_references(result)),
                "news_count": len(extract_news_sources(result)),
                "answer_source": answer_source,
                "latency_ms": round((perf_counter() - started_at) * 1000, 1),
            }
            if suggestion_index is not None:
                fields["question_id"] = SUGGESTIONS[suggestion_index].question_id
            request_timing.log_question_timings("ok", timings_ms, **fields)
            send_event(
                event_type="data_loaded",
                session_id=st.session_state.session_id,
                **visit_flags(),
                page="finflow-search",
                properties={**fields, **request_timing.timing_properties(timings_ms)},
            )


RATE_DECISIONS_PAGE = "기준금리 결정 카드"


@st.cache_data(ttl=3600)
def load_rate_decision_cards() -> dict[str, Any]:
    """빌드 때 만든 카드 데이터. 요약도 저장된 것을 읽기만 한다."""
    return rate_decisions.load_cards()


def render_rate_decision_card(card: dict[str, Any]) -> None:
    with st.container(border=True):
        st.markdown(f"#### {rate_decisions.format_date(card['decision_date'])}")
        st.markdown(f"**{rate_decisions.rate_headline(card)}**")
        notes = []
        if card["effective_date"] != card["decision_date"]:
            notes.append(f"적용일 {rate_decisions.format_date(card['effective_date'])}")
        if card["announced_after_close"]:
            notes.append("장 마감 뒤 발표라 발표일 종가를 기준으로 계산")
        if notes:
            st.caption(" · ".join(notes))

        st.write(card["reason_summary"])
        st.caption("결정 이유 요약(AI) · 한국은행 결정문에서 만든 요약입니다.")

        st.dataframe(rate_decisions.market_rows(card), hide_index=True)
        st.caption(rate_decisions.base_caption(card))

        title, body = rate_decisions.decision_text(card)
        with st.expander(f"결정문 보기 · {title}"):
            st.text(body)
            st.link_button("한국은행 결정문(PDF)", card["press_release_pdf_url"], icon=":material/open_in_new:")


def render_rate_decisions() -> None:
    """기준금리 결정 카드: 같은 방향(인상/인하)의 가장 최근 결정 3건(#55)."""
    st.title(RATE_DECISIONS_PAGE)
    data = load_rate_decision_cards()
    cards = data["cards"]
    st.caption(
        f"2004년 이후 한국은행이 기준금리를 바꾼 결정 {len(cards)}건({rate_decisions.format_date(data['through'])}까지)입니다. "
        "결정 이유는 한국은행 결정문, 시장 변화는 한국은행 경제통계(ECOS) 종가로 계산했어요."
    )
    direction = st.segmented_control(
        "결정 방향",
        rate_decisions.DIRECTIONS,
        default=rate_decisions.latest_direction(cards),
        key="rate_direction",
    ) or rate_decisions.latest_direction(cards)
    st.info(rate_decisions.DISCLAIMER, icon=":material/info:")
    for card in rate_decisions.recent_same_direction(cards, direction):
        render_rate_decision_card(card)
    st.caption(
        "변화율 계산: 기준값은 발표 직전 종가(장중 발표는 전 영업일, 장 마감 뒤 발표는 발표일 종가)입니다. "
        "1일은 발표 뒤 첫 종가, 1주·1달은 발표일로부터 7일·1개월이 되는 날(휴장이면 그 직전 영업일)의 종가입니다. "
        "원/달러가 오르면(+) 원화 가치가 내린 것입니다."
    )


def render_technology_stack() -> None:
    """프로젝트에 사용한 주요 기술을 표시합니다."""
    st.header("사용 기술")

    st.write(
        """
        - **데이터 수집 및 전처리:** Python, JSON
        - **텍스트 임베딩:** SentenceTransformers
        - **Vector DB:** ChromaDB
        - **생성형 AI:** Gemini
        - **웹 애플리케이션:** Streamlit
        - **클라우드 데이터 파이프라인 실습:** Google Cloud Storage, BigQuery
        """
    )


# 자동화 브라우저(배포 검증·측정 스크립트, 크롤러)를 방문 집계에서 빼기 위한 표시.
# User-Agent 원문은 남기지 않고, 이 목록에 걸리는지만 True/False로 남긴다.
AUTOMATED_USER_AGENT_MARKERS = (
    "headlesschrome",
    "playwright",
    "puppeteer",
    "selenium",
    "bot",
    "crawler",
    "spider",
)

# 탭이 열려 있는 동안 1분마다 heartbeat 이벤트를 남겨 머문 시간을 잰다.
# 조작이 30분 없으면 멈춰, 배경에 열어 둔 탭이 머문 시간을 계속 늘리지 않게 한다.
HEARTBEAT_SECONDS = 60
HEARTBEAT_IDLE_LIMIT_SECONDS = 30 * 60


def is_automated_user_agent(user_agent: str | None) -> bool:
    lowered = (user_agent or "").lower()
    return any(marker in lowered for marker in AUTOMATED_USER_AGENT_MARKERS)


def is_automated_session() -> bool:
    """이 세션이 자동화 브라우저인지 세션마다 한 번만 판정한다."""
    if "automated_client" not in st.session_state:
        try:
            user_agent = st.context.headers.get("User-Agent")
        except Exception:  # 헤더를 읽을 수 없는 실행 환경(테스트 등)
            user_agent = None
        st.session_state.automated_client = is_automated_user_agent(user_agent)
    return st.session_state.automated_client


def is_internal_device() -> bool:
    """운영자 본인의 기기인지 세션마다 한 번만 판정한다(src/internal_device.py).

    비밀 파라미터로 들어왔거나, 이전에 그렇게 들어와 쿠키가 남은 브라우저면 True다.
    파라미터는 판정 뒤 주소창에서 지운다(화면 공유·방문 기록에 키가 남지 않게).
    """
    if "internal_device" not in st.session_state:
        key = internal_device.get_internal_key()
        param = st.query_params.get(internal_device.INTERNAL_QUERY_PARAM)
        try:
            cookies = st.context.cookies
        except Exception:  # 쿠키를 읽을 수 없는 실행 환경(테스트 등)
            cookies = None
        internal, newly_marked = internal_device.classify(param=param, cookies=cookies, key=key)
        st.session_state.internal_device = internal
        st.session_state.internal_device_newly_marked = newly_marked
        if param is not None:
            del st.query_params[internal_device.INTERNAL_QUERY_PARAM]
    return st.session_state.internal_device


def visit_flags() -> dict[str, bool]:
    """이벤트마다 남기는 방문 집계 제외용 표시."""
    return {"automated": is_automated_session(), "internal_device": is_internal_device()}


def remember_internal_device() -> None:
    """내부 기기면 세션마다 한 번 쿠키를 다시 써서 기간을 늘린다. 처음 표시할 때는 알려 준다."""
    if not is_internal_device() or st.session_state.get("internal_cookie_written"):
        return
    key = internal_device.get_internal_key()
    if key is None:
        return
    st.html(internal_device.set_cookie_script(key), unsafe_allow_javascript=True)
    st.session_state.internal_cookie_written = True
    if st.session_state.get("internal_device_newly_marked"):
        st.toast("이 브라우저를 내부 기기로 기억했어요. 이후 접속은 방문 집계에서 빠집니다.")


def heartbeat_idle_seconds(last_interaction: float | None, now: float) -> float | None:
    """heartbeat를 남길 때면 마지막 조작 후 지난 초를, 아니면 None을 반환한다.

    - 조작 직후(30초 미만): fragment가 화면 전체 실행과 함께 돈 것이라 건너뛴다.
    - 조작 후 30분 초과: 배경에 열어 둔 탭으로 보고 멈춘다.
    """
    if last_interaction is None:
        return None
    idle_seconds = now - last_interaction
    if idle_seconds < HEARTBEAT_SECONDS / 2 or idle_seconds > HEARTBEAT_IDLE_LIMIT_SECONDS:
        return None
    return idle_seconds


@st.fragment(run_every=HEARTBEAT_SECONDS)
def send_heartbeat() -> None:
    """화면 전체가 다시 실행될 때(=사용자 조작)부터 지난 시간을 기준으로 heartbeat를 남긴다.

    fragment는 화면 전체 실행 때도 한 번 돌기 때문에, 방금 조작한 직후(1분 미만)는 건너뛴다.
    """
    idle_seconds = heartbeat_idle_seconds(st.session_state.get("last_interaction_at"), time.time())
    if idle_seconds is None:
        return

    send_event(
        event_type="heartbeat",
        session_id=st.session_state.session_id,
        **visit_flags(),
        page="finflow",
        properties={"seconds_since_interaction": round(idle_seconds)},
    )


def main(*, preview: bool = False) -> None:
    """FinFlow Streamlit 애플리케이션을 실행합니다."""
    st.set_page_config(
        page_title="FinFlow",
        page_icon=":material/insights:",
        layout="wide",
        # 폰을 가로로 돌리면(약 844px) 펼친 사이드바가 예시 질문을 화면 밖으로 민다(#84).
        # 메뉴는 왼쪽 위 버튼으로 연다.
        initial_sidebar_state="collapsed",
    )

    load_css()

    if preview:
        with st.container(key="preview_notice"):
            st.caption("예시 미리보기 · 답변과 뉴스는 고정 예시입니다.")

    sync_started = perf_counter()
    pipeline_status = sync_latest_news_snapshot()
    startup_timing.record_once("snapshot_sync_ms", (perf_counter() - sync_started) * 1000)

    if "session_id" not in st.session_state:
        st.session_state.session_id = str(uuid4())

    # 화면 전체가 다시 실행되는 것은 사용자 조작(질문, 메뉴 이동 등) 때다.
    st.session_state.last_interaction_at = time.time()

    if "page_view_logged" not in st.session_state:
        event_started = perf_counter()
        send_event(
            event_type="page_view",
            session_id=st.session_state.session_id,
            **visit_flags(),
            page="finflow-home",
            properties={
                "app": "finflow",
            },
        )
        startup_timing.record_once("page_view_event_ms", (perf_counter() - event_started) * 1000)
        st.session_state.page_view_logged = True

    selected_page = render_sidebar()

    if selected_page == "AI 금융 검색":
        render_topbar(pipeline_status)
        render_search(pipeline_status)

    elif selected_page == RATE_DECISIONS_PAGE:
        render_rate_decisions()

    elif selected_page == "데이터 파이프라인":
        render_pipeline(pipeline_status)

    elif selected_page == "프로젝트 정보":
        render_header()
        st.divider()
        render_technology_stack()

    if not preview:
        send_heartbeat()

    # 화면을 다 그린 뒤 맨 아래에 둔다(쿠키를 쓰는 빈 요소라 위쪽 배치를 밀지 않게).
    remember_internal_device()

    startup_timing.record_once("first_render_ms", (perf_counter() - _SCRIPT_STARTED) * 1000)
    startup_timing.report_once()


if __name__ == "__main__":
    main()
