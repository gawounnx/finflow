"""FinFlow의 전체 RAG 파이프라인을 실행한다."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from . import llm
from .llm import generate_answer, generate_answer_stream
from .news_retriever import (
    format_news_context,
    has_cause_intent,
    has_recency_intent,
    search_financial_news,
)
from .prompt import build_rag_prompt
from .query_analyzer import analyze_user_query
from .reranker import rerank_financial_terms
from .retriever import create_term_variants, normalize_match_text, search_financial_terms
from .stock_entities import verify_companies
from .timing import StageTimer

# (금융용어 출처, 뉴스 출처)를 받는 콜백.
SourcesCallback = Callable[[list[dict[str, Any]], list[dict[str, Any]]], None]


DEFAULT_TOP_K = 3

# 용어 하나의 뜻만 묻는 질문에서 그 용어와 정확히 같은 후보가 하나뿐이면
# Gemini 재정렬을 건너뛰고 그 용어만 근거로 쓴다(2026-12-13 벤치마크 후보 D, 선택지 (a)).
SKIP_RERANK_FOR_EXACT_DEFINITION = True
DEFINITION_INTENT = re.compile(r"이란|(?<=[가-힣])란(?=\s|$)|뭐야|뭐예요|뭔가요|뭐지|무엇|뜻|의미|정의|개념")
# 시점·사건(결정 내용, 이번 달 수치)이나 비교·복합 질문은 용어 정의만으로 답할 수 없다.
NON_DEFINITION_INTENT = re.compile(
    r"차이|비교|다른\s*점|다르|구분|\bvs\b|및|그리고|"
    r"결정|발표|전망|동향|추이|수준|이번|지난|올해|작년|내년|내일|\d+\s*(?:년|월|일|분기)",
    re.IGNORECASE,
)


def is_definition_question(question: str) -> bool:
    """원인·관계·시점·비교를 묻지 않고 용어의 뜻만 묻는 질문인지 판단한다."""
    return (
        not has_cause_intent(question)
        and not has_recency_intent(question)
        and not NON_DEFINITION_INTENT.search(question)
        and bool(DEFINITION_INTENT.search(question))
    )


# 용어 뒤에 붙어도 같은 용어로 보는 조사·어미. 그 밖의 글자가 붙으면
# 다른 단어의 일부로 보고(금리스왑 속 금리) 일치로 치지 않는다.
TERM_SUFFIX = re.compile(
    r"(?:이란|란|이라는|라는|이라|라|이야|야|이에요|예요|이|가|은|는|을|를|의|와|과|도|에|에서|으로|로)?"
)


def _term_spans(
    question: str,
    candidate: dict[str, Any],
) -> set[tuple[int, int]]:
    """질문에서 후보 용어가 한 단어로 등장한 위치를 공백 없앤 문자열 기준으로 돌려준다.

    용어는 어절 첫 글자에서 시작해야 하고, 용어가 끝난 뒤 그 어절의 나머지는
    조사여야 한다. 여러 어절에 걸친 용어(소비자 물가지수)도 찾는다.
    """
    tokens = [normalize_match_text(token) for token in question.split()]
    tokens = [token for token in tokens if token]
    compact = "".join(tokens)
    starts: set[int] = set()
    ends: list[int] = []
    position = 0
    for token in tokens:
        starts.add(position)
        position += len(token)
        ends.append(position)

    metadata = candidate.get("metadata") or {}
    term = str(metadata.get("term") or candidate.get("term") or "")
    spans: set[tuple[int, int]] = set()

    for variant in create_term_variants(term):
        if len(variant) < 2:
            continue
        begin = compact.find(variant)
        while begin != -1:
            finish = begin + len(variant)
            token_end = next(end for end in ends if end >= finish)
            if begin in starts and TERM_SUFFIX.fullmatch(compact[finish:token_end]):
                spans.add((begin, finish))
            begin = compact.find(variant, begin + 1)

    return spans


def single_exact_term(
    question: str,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """질문에 한 단어로 등장한 용어가 하나뿐이면 그 후보만 담아 돌려준다.

    다른 후보 용어가 차지한 자리 안에서만 나온 짧은 용어(소비자 물가지수 속 물가지수)는
    세지 않는다. 질문 안에 따로 나오면(금리와 기준금리) 센다.
    용어가 둘 이상 남거나 하나도 없으면 빈 리스트를 돌려 재정렬을 쓰게 한다.
    """
    matched = [
        (candidate, spans)
        for candidate in candidates
        if (spans := _term_spans(question, candidate))
    ]
    all_spans = {span for _, spans in matched for span in spans}

    def inside_longer_span(span: tuple[int, int]) -> bool:
        return any(
            other != span and other[0] <= span[0] and span[1] <= other[1]
            for other in all_spans
        )

    remaining = [
        candidate
        for candidate, spans in matched
        if not all(inside_longer_span(span) for span in spans)
    ]
    return remaining if len(remaining) == 1 else []


def validate_rag_input(
    query: str,
    top_k: int,
) -> str:
    """RAG 실행에 필요한 입력값을 검증한다."""
    clean_query = query.strip()

    if not clean_query:
        raise ValueError("사용자 질문이 비어 있습니다.")

    if top_k <= 0:
        raise ValueError("top_k는 1 이상의 정수여야 합니다.")

    return clean_query


def extract_sources(
    search_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """검색 결과에서 사용자에게 보여줄 출처 정보를 추출한다."""
    sources: list[dict[str, Any]] = []

    for result in search_results:
        sources.append(
            {
                "rank": result.get("rank"),
                "term": result.get("term", "알 수 없음"),
                "term_id": result.get("term_id", ""),
                "similarity": result.get("similarity", 0.0),
                "document": result.get("document", ""),
            }
        )

    return sources


def extract_news_sources(
    news_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """검색된 뉴스에서 UI에 보여줄 출처 정보를 추출한다."""
    sources: list[dict[str, Any]] = []

    for rank, article in enumerate(news_results, start=1):
        original_url = article.get("original_url", "")
        try:
            source = (urlsplit(str(original_url or "")).hostname or "").removeprefix("www.")
        except ValueError:
            source = ""
        sources.append(
            {
                "rank": rank,
                "title": article.get("title", "제목 없음"),
                "summary": article.get("summary", ""),
                "published_at": article.get("published_at", ""),
                "category": article.get("category", "미분류"),
                "original_url": original_url,
                "source": source,
                "retrieval_score": article.get(
                    "retrieval_score",
                    0.0,
                ),
            }
        )

    return sources


def get_result_identity(result: dict[str, Any]) -> str:
    """검색 결과의 중복 판별용 식별자를 반환한다."""
    metadata = result.get("metadata", {})

    if isinstance(metadata, dict):
        term_id = metadata.get("term_id")
        chunk_id = metadata.get("chunk_id")
        term = metadata.get("term")

        if term_id and chunk_id:
            return f"{term_id}:{chunk_id}"

        if term_id:
            return str(term_id)

        if term:
            return str(term)

    document = result.get("document", "")
    return str(document)[:200]


def get_result_distance(result: dict[str, Any]) -> float:
    """검색 결과의 거리를 반환하며 값이 없으면 낮은 우선순위를 부여한다."""
    distance = result.get("distance")

    if isinstance(distance, (int, float)):
        return float(distance)

    return float("inf")


def merge_search_results(
    result_groups: list[list[dict[str, Any]]],
    top_k: int,
) -> list[dict[str, Any]]:
    """여러 검색 결과를 통합하고 중복 제거 후 거리순으로 정렬한다."""
    unique_results: dict[str, dict[str, Any]] = {}

    for result_group in result_groups:
        for result in result_group:
            if not isinstance(result, dict):
                continue

            identity = get_result_identity(result)
            existing_result = unique_results.get(identity)

            if existing_result is None:
                unique_results[identity] = result
                continue

            if get_result_distance(result) < get_result_distance(existing_result):
                unique_results[identity] = result

    sorted_results = sorted(
        unique_results.values(),
        key=get_result_distance,
    )

    return sorted_results[:top_k]


def ask_finflow(
    query: str,
    top_k: int = DEFAULT_TOP_K,
    news_top_k: int = 5,
    on_answer_chunk: Callable[[str], None] | None = None,
    on_sources: SourcesCallback | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """질문을 분석하고 금융용어와 뉴스를 검색해 답변을 생성한다.

    결과의 timings_ms에 단계별 소요 시간(ms)을 담는다. 중간에 실패하면
    그때까지의 시간을 예외의 timings_ms 속성에 붙여 다시 던진다.

    on_answer_chunk를 주면 답변을 스트리밍으로 받아 조각마다 호출한다.
    이때 timings_ms의 answer_first_chunk_at에 요청 시작부터 첫 조각까지의 시간을 남긴다.
    반환값은 스트리밍 여부와 관계없이 같은 형태다.

    on_sources를 주면 검색이 끝나고 답변 생성을 시작하기 직전에
    (금융용어 출처, 뉴스 출처)를 넘긴다. 반환값의 sources·news_sources와 같은 형태다.
    timings_ms의 sources_ready_at에 요청 시작부터 그 시점까지의 시간을 남긴다.

    on_stage를 주면 각 단계(query_analysis, term_search, term_rerank,
    news_search, answer_generation)에 들어갈 때 단계 이름을 넘긴다.
    """
    timer = StageTimer(on_stage=on_stage)

    try:
        return _run_pipeline(
            query, top_k, news_top_k, timer, on_answer_chunk, on_sources
        )
    except Exception as error:
        error.timings_ms = timer.as_dict()  # type: ignore[attr-defined]
        raise


def _run_pipeline(
    query: str,
    top_k: int,
    news_top_k: int,
    timer: StageTimer,
    on_answer_chunk: Callable[[str], None] | None = None,
    on_sources: SourcesCallback | None = None,
) -> dict[str, Any]:
    clean_query = validate_rag_input(
        query=query,
        top_k=top_k,
    )

    with timer.stage("query_analysis"):
        query_analysis = analyze_user_query(clean_query)

    financial_term_query = query_analysis[
        "financial_term_query"
    ]
    financial_term_queries = query_analysis.get(
        "financial_term_queries",
        [],
    )
    news_query = query_analysis[
        "news_query"
    ]
    # 질문 분석이 제안한 종목명 중 질문 원문에 있고 지수·기관·업종이 아닌 것만 쓴다(#126).
    companies = verify_companies(clean_query, query_analysis.get("companies") or [])
    query_analysis = {**query_analysis, "companies": companies}

    candidate_queries: list[str] = [
        clean_query,
        financial_term_query,
    ]

    if isinstance(financial_term_queries, list):
        candidate_queries.extend(
            query
            for query in financial_term_queries
            if isinstance(query, str) and query.strip()
        )

    unique_queries = list(
        dict.fromkeys(
            query.strip()
            for query in candidate_queries
            if query.strip()
        )
    )

    search_result_groups: list[list[dict[str, Any]]] = []
    candidate_top_k = 10

    with timer.stage("term_search"):
        for retrieval_query in unique_queries:
            results = search_financial_terms(
                query=retrieval_query,
                top_k=candidate_top_k,
            )
            search_result_groups.append(results)

        candidate_results = merge_search_results(
            result_groups=search_result_groups,
            top_k=candidate_top_k,
        )

    definition_question = is_definition_question(clean_query)

    with timer.stage("term_rerank"):
        exact_matches = (
            single_exact_term(clean_query, candidate_results)
            if SKIP_RERANK_FOR_EXACT_DEFINITION and definition_question
            else []
        )

        if exact_matches:
            # 거리순 후보로 2~3순위를 채우면 덜 관련된 용어가 붙는다(2026-12-13 벤치마크).
            # 정확히 일치한 용어만 근거로 쓴다.
            rerank_result = {
                "results": exact_matches[:top_k],
                "reason": "질문 속 용어 하나와 정확히 일치하는 후보가 있어 재정렬을 생략했습니다.",
                "used_fallback": False,
                "skipped": True,
            }
        else:
            rerank_result = rerank_financial_terms(
                query=clean_query,
                candidates=candidate_results,
                top_k=top_k,
            )

    search_results = rerank_result["results"]

    # 질문 분석이 검색어에서 "최근" 같은 표현을 빼더라도
    # 사용자 질문의 최신 소식 의도는 유지한다.
    with timer.stage("news_search"):
        news_results = search_financial_news(
            query=news_query,
            top_k=news_top_k,
            original_query=clean_query,
            companies=companies,
            prefer_recent=(
                has_recency_intent(clean_query)
                or has_recency_intent(news_query)
            ),
        )

    sources = extract_sources(
        search_results=search_results,
    )

    news_sources = extract_news_sources(
        news_results=news_results,
    )

    if on_sources is not None:
        timer.mark("sources_ready_at")
        on_sources(sources, news_sources)

    with timer.stage("answer_generation"):
        prompt = build_rag_prompt(
            query=clean_query,
            search_results=search_results,
            news_results=news_results,
            companies=companies,
        )

        answer_thinking_level = (
            llm.DEFINITION_ANSWER_THINKING_LEVEL
            if definition_question
            else llm.ANSWER_THINKING_LEVEL
        )
        # 모델 기본값을 쓸 때는 인자를 넘기지 않아 기존 호출과 같게 둔다.
        thinking_kwargs = (
            {}
            if answer_thinking_level is None
            else {"thinking_level": answer_thinking_level}
        )

        if on_answer_chunk is None:
            answer = generate_answer(
                prompt=prompt,
                **thinking_kwargs,
            )
        else:
            def forward(piece: str) -> None:
                timer.mark("answer_first_chunk_at")
                on_answer_chunk(piece)

            answer = generate_answer_stream(
                prompt,
                forward,
                **thinking_kwargs,
            )

    return {
        "query": clean_query,
        "query_analysis": query_analysis,
        "rerank_info": {
            "reason": rerank_result["reason"],
            "used_fallback": rerank_result["used_fallback"],
            "skipped": rerank_result.get("skipped", False),
            "candidate_count": len(candidate_results),
        },
        "answer": answer,
        "sources": sources,
        "news_sources": news_sources,
        "retrieved_count": len(sources),
        "news_retrieved_count": len(news_sources),
        "timings_ms": timer.as_dict(),
    }
