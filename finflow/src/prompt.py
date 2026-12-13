"""금융용어와 금융뉴스 검색 결과를 이용해 RAG 프롬프트를 생성한다."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo


CAUSE_NEWS_LABEL = "원인 근거 뉴스"
RELATED_NEWS_LABEL = "최근 관련 동향"

NEWS_DURATIONS = (
    (re.compile(r"(?:최근|지난)\s*(\d{1,3})\s*일(?![자물])"), 1),
    (re.compile(r"(?<!\d)(\d{1,3})\s*일\s*(?:동안|간)"), 1),
    (re.compile(r"(?:최근|지난|직전)\s*(\d{1,3})\s*주(?!년|물)"), 7),
    (re.compile(r"(?<!\d)(\d{1,3})\s*주\s*(?:동안|간|째|전)"), 7),
    (re.compile(r"(?<!\d)(\d{1,3})\s*개월(?!물)"), 30),
    (re.compile(r"(?<!\d)(\d{1,3})\s*년(?![물차])"), 365),
)
CALENDAR_PERIOD = re.compile(r"올해|작년|지난해|이번\s*달|지난\s*달")
INVESTMENT_DECISION = re.compile(
    r"(?:보유|유지)\s*(?:할까|해도|하는\s*게|해야|할지)|"
    r"계속\s*(?:보유|들고|가지고|넣어)|팔아(?:야|도)|(?:팔|살)까|(?<![가-힣])사(?:야|도)|"
    r"(?:매수|매도|손절)\s*(?:할까|해도|해야|할지|하는\s*게)"
)


SYSTEM_INSTRUCTION = """
당신은 금융 초보자를 돕는 FinFlow 금융 정보 AI입니다.

반드시 제공된 금융용어 자료와 뉴스 자료를 중심으로 답변하세요.

답변 규칙:
1. 한국어로 답변합니다.
2. 금융 초보자가 이해할 수 있도록 쉽고 자연스러운 표현을 사용합니다.
3. 질문이 금융 개념에 관한 것이면 핵심 정의를 먼저 설명합니다.
4. 정의만 나열하지 말고, 개념이 어떻게 작동하는지 함께 설명합니다.
5. 어려운 전문용어를 사용하면 바로 쉬운 말로 풀어서 설명합니다.
6. 질문 이해에 도움이 될 때만 실생활 예시나 경제 상황을 추가합니다.
7. 질문이 최근 시장 상황에 관한 것이면 관련 뉴스의 핵심 내용을 먼저 정리합니다.
8. 금융용어와 뉴스가 직접 관련될 때만 두 자료를 연결해 설명합니다.
9. 참고 자료에 없는 사실은 확실한 것처럼 추측하지 않습니다.
10. 사용자의 질문과 직접 관련된 참고 자료만 사용합니다.
11. 질문과 관련이 낮은 금융용어나 뉴스는 답변에 포함하지 않습니다.
12. 최신 뉴스가 없으면 현재 상황을 정확히 판단하기 어렵다고 알립니다.
13. 투자 판단을 단정적으로 권유하지 않습니다.
14. 같은 내용을 반복하지 않습니다.
15. 답변은 핵심이 분명하도록 작성하되, 이해에 필요한 설명은 충분히 제공합니다.
16. 별표(*, **, ***)를 포함한 마크다운 강조 문법을 사용하지 않습니다.
""".strip()


def validate_prompt_input(
    query: str,
    search_results: list[dict[str, Any]],
    news_results: list[dict[str, Any]],
) -> None:
    """프롬프트 생성에 필요한 입력값을 검증한다."""
    if not query.strip():
        raise ValueError("사용자 질문이 비어 있습니다.")

    if not isinstance(search_results, list):
        raise TypeError(
            "search_results는 리스트 형식이어야 합니다."
        )

    if not isinstance(news_results, list):
        raise TypeError(
            "news_results는 리스트 형식이어야 합니다."
        )


def build_term_context(
    search_results: list[dict[str, Any]],
) -> str:
    """금융용어 검색 결과를 참고 자료 문자열로 변환한다."""
    if not search_results:
        return "검색된 금융용어 자료가 없습니다."

    context_blocks: list[str] = []

    for result in search_results:
        rank = result.get("rank", "?")
        term = result.get("term", "알 수 없음")
        document = result.get("document", "")
        similarity = result.get("similarity")

        if similarity is None:
            similarity_text = "알 수 없음"
        else:
            similarity_text = f"{float(similarity):.4f}"

        context_block = (
            f"[금융용어 자료 {rank}]\n"
            f"금융용어: {term}\n"
            f"검색 유사도: {similarity_text}\n"
            f"내용:\n{document}"
        )

        context_blocks.append(context_block)

    return "\n\n".join(context_blocks)


def build_news_context(
    news_results: list[dict[str, Any]],
) -> str:
    """금융뉴스 검색 결과를 참고 자료 문자열로 변환한다."""
    if not news_results:
        return "검색된 관련 뉴스가 없습니다."

    context_blocks: list[str] = []

    for rank, article in enumerate(news_results, start=1):
        title = article.get("title", "제목 없음")
        summary = article.get("summary", "요약 없음")
        published_at = article.get("published_at", "날짜 없음")
        category = article.get("category", "미분류")
        original_url = article.get("original_url", "")

        context_block = (
            f"[뉴스 자료 {rank}]\n"
            f"제목: {title}\n"
            f"발행일: {published_at}\n"
            f"카테고리: {category}\n"
            f"요약: {summary}\n"
            f"원문 URL: {original_url}"
        )

        context_blocks.append(context_block)

    return "\n\n".join(context_blocks)


# 원인 질문(#101): 원인은 뉴스 근거로만 말한다. 금융용어 자료는 개념 설명에만 쓴다.
# 금융용어 자료도 '참고 자료'라서, 이 규칙이 없으면 용어 설명의 일반론(예: 환차손 우려가
# 외국인 매도를 부른다)을 이번 일의 원인처럼 단정했다(멘토 피드백: 과도한 일반화).
CAUSE_QUESTION_RULES = """
[원인 질문 규칙]
이 질문은 어떤 일이 일어난 원인·이유·배경·영향을 묻습니다. 아래 규칙을 지키세요.
- 이번 일의 원인은 [금융뉴스 자료]에 서술된 것만 말하세요. 원인을 말할 때는 어떤 뉴스에 나온 내용인지 알 수 있게 쓰세요(예: "○○ 기사에 따르면").
- [금융용어 자료]는 용어의 뜻과 작동 방식을 설명하는 데에만 쓰세요. 용어 자료에 나온 일반적인 원리를 이번 일의 원인으로 쓰지 마세요.
- 뉴스 자료에 질문한 일의 직접적인 원인이나 인과가 나와 있지 않으면, 간접적으로 관련된 뉴스(해외 사례, 단순 금리·시황 변동 등)가 있더라도 먼저 "제공된 뉴스에는 ○○에 대한 직접적인 원인·근거가 충분히 나와 있지 않습니다"처럼 한계를 분명히 밝히세요.
- 뉴스에 없는 일반적인 경제 원리나 작동 메커니즘을 설명하는 문장은 예외 없이 "일반적으로는" 또는 "보통은"으로 시작해 일반론임을 분명히 구분하고, 이번 일에도 그렇다고 단정하지 마세요.
- 뉴스 자료에 질문한 일의 직접적인 원인이 나와 있으면 그 원인을 구체적으로 빠짐없이 설명하세요. 근거가 있는 원인까지 흐리게 말하지 마세요.
- 직접 근거가 부족하면 일반 원리는 필요한 경우 한 문장까지만 쓰세요. 질문 대상의 실제 원인으로 읽힐 수 있는 구체적인 예시는 피하세요.
- [금융용어 자료]에 나온 원리나 두 대상의 일반적인 관계로 인과를 설명하는 문장도 일반론입니다. "○○ 자료에 따르면", "따라서", "~때문에 밀접한 관련이 있습니다"로 단정하지 말고 반드시 "일반적으로는"으로 시작하세요.
""".strip()


def explicit_news_period_days(query: str) -> int:
    """검색용 여유 기간을 더하지 않고, 질문에 명시된 기간만 일수로 환산한다."""
    days = [
        int(match[1]) * multiplier
        for pattern, multiplier in NEWS_DURATIONS
        for match in pattern.finditer(query)
    ]
    if re.search(r"(?:최근|지난)\s*몇\s*주|몇\s*주\s*(?:동안|간|째|전)", query):
        days.append(14)
    if re.search(r"몇\s*(?:달|개월)|지난\s*한\s*달|한\s*달\s*(?:간|동안)", query):
        days.append(30)
    calendar_periods = CALENDAR_PERIOD.findall(query)
    if calendar_periods:
        today = datetime.now(ZoneInfo("Asia/Seoul")).date()
        month_start = today.replace(day=1)
        previous_year_start = today.replace(year=today.year - 1, month=1, day=1)
        period_starts = {
            "올해": today.replace(month=1, day=1),
            "작년": previous_year_start,
            "지난해": previous_year_start,
            "이번달": month_start,
            "지난달": (month_start - timedelta(days=1)).replace(day=1),
        }
        days.extend((today - period_starts["".join(period.split())]).days + 1 for period in calendar_periods)
    return max(days, default=0)


def build_answer_rules(query: str, companies: list[str] | None = None) -> tuple[str, str]:
    """원인·기간·투자 판단·종목에 맞는 규칙과 인용 형식을 돌려준다."""
    from .news_retriever import get_news_retention_days, has_cause_intent
    from .stock_entities import question_direction

    rules: list[str] = []
    news_format = "참고한 뉴스: 기사 제목"
    if has_cause_intent(query):
        rules.extend((
            CAUSE_QUESTION_RULES,
            f"- 마지막 두 줄에 '{CAUSE_NEWS_LABEL}'와 '{RELATED_NEWS_LABEL}'을 나누어 적으세요. "
            "실제로 답변에서 사용한 [뉴스 자료 N]의 번호를 [N] 형태로 쉼표로 구분해 적고, "
            "해당 기사가 없으면 '없음'이라고 적으세요.",
            "- 기사마다 다음 순서로 판단하세요. ① 질문 대상을 다루는가 ② (질문 방향이 있으면) 같은 방향의 "
            "움직임을 보도했는가 ③ 이미 일어난 그 움직임의 이유를 기사가 직접 서술하는가. "
            "세 조건을 모두 만족하는 기사만 원인 근거입니다. ①만 만족하는 같은 대상의 최신 소식은 "
            "최근 관련 동향으로만 다루고, ①을 만족하지 않는 기사나 그 주제는 답변과 목록 모두에서 빼세요.",
            "- 기사가 보도한 시장 요인은 예정된 일정(금리 결정, 만기일 등)이나 투자자 우려라도 원인 근거가 될 수 있습니다. "
            "원인 근거에서 빼는 것은 칼럼·사설 필자가 '만약 ~하면 ~할 수 있다'처럼 가정해서 주장한 내용뿐이며, "
            "이런 기사는 최근 관련 동향으로만 다루세요.",
        ))
        direction = question_direction(query)
        if direction is not None:
            opposite = "하락" if direction == "상승" else "상승"
            rules.append(
                f"- 질문 방향: {direction}. 질문 대상이 {opposite}했다고 보도한 기사는 원인 근거에 넣지 마세요. "
                f"같은 대상이면 최근 관련 동향으로만 다루고, {direction}의 원인처럼 설명하지 마세요."
            )
        news_format = f"{CAUSE_NEWS_LABEL}: [N], [N] 또는 없음\n{RELATED_NEWS_LABEL}: [N], [N] 또는 없음"

    retention_days = get_news_retention_days()
    if companies:
        names = ", ".join(companies)
        rules.append(
            f"- 질문 대상 종목: {names}. [금융뉴스 자료]에는 이 종목이 언급된 기사만 넣었습니다. "
            f"뉴스 자료가 없으면 최근 {retention_days}일 뉴스에서 {names} 관련 기사를 찾지 못했다고 밝히고, "
            "다른 종목이나 시장 전반의 기사·일반 시황으로 그 종목의 상황을 설명하지 마세요."
        )
    if explicit_news_period_days(query) > retention_days:
        rules.append(
            f'- 첫 문장은 "FinFlow의 뉴스 검색 범위는 최근 {retention_days}일입니다."로 쓰세요. '
            "요청 기간 전체를 이 자료로 확인하기 어렵다는 점과 최근 확인 가능한 동향을 구분하세요."
        )
    if INVESTMENT_DECISION.search(query):
        rules.append(
            "- 보유·매수·매도를 대신 결정하지 마세요. 투자 판단 부분은 다음 확인 항목을 짧게 안내하세요. "
            "실제 가격 변동 구간과 폭, 같은 기간 공시·실적·수주 변화, 처음 투자한 근거가 달라졌는지. "
            "자료 없이 해당 항목의 결과를 추정하지 마세요."
        )
    return "\n".join(rules) + "\n" if rules else "", news_format


def build_rag_prompt(
    query: str,
    search_results: list[dict[str, Any]],
    news_results: list[dict[str, Any]],
    companies: list[str] | None = None,
) -> str:
    """질문, 금융용어, 뉴스 검색 결과를 결합해 최종 프롬프트를 만든다."""
    clean_query = query.strip()

    validate_prompt_input(
        query=clean_query,
        search_results=search_results,
        news_results=news_results,
    )

    term_context = build_term_context(
        search_results=search_results,
    )

    news_context = build_news_context(
        news_results=news_results,
    )
    answer_rules, news_format = build_answer_rules(clean_query, companies)

    prompt = f"""
{SYSTEM_INSTRUCTION}

아래 금융용어 자료와 뉴스 자료를 바탕으로 사용자의 질문에 답변하세요.

[사용자 질문]
{clean_query}

[금융용어 자료]
{term_context}

[금융뉴스 자료]
{news_context}

[중요 규칙]
- 질문과 직접 관련된 자료만 선택해서 사용하세요.
- 모든 금융용어와 뉴스를 억지로 답변에 포함하지 마세요.
- 뉴스 자료는 발행일을 고려해서 설명하세요.
- 참고 자료에 없는 내용을 추측하거나 만들어내지 마세요.
- 질문에 답할 근거가 부족하면 정보가 부족하다고 명확히 말하세요.
- 검색 유사도와 검색 점수는 답변에 포함하지 마세요.
- 투자 매수·매도 판단을 단정적으로 권유하지 마세요.
{answer_rules}
[답변 작성 방식]
- 금융 개념 질문이면 핵심 정의를 먼저 설명하세요.
- 최근 시장 질문이면 관련 뉴스의 핵심 내용을 먼저 2~3문장으로 정리하세요.
- 왜 중요한지 개인, 가계, 기업 또는 경제 관점에서 설명하세요.
- 가능한 경우 초보자가 이해하기 쉬운 실생활 예시를 들어 설명하세요.
- 필요한 경우 금융용어와 뉴스의 관계를 연결해서 설명하세요.
- 질문과 관계없는 항목은 억지로 작성하지 마세요.
- 실제로 답변에 사용한 금융용어와 뉴스만 마지막에 표시하세요.

[출력 형식]
핵심 답변

필요한 경우 추가 설명 또는 예시

참고한 금융용어: 용어명
{news_format}

별표를 이용한 굵게 또는 기울임 표시는 사용하지 마세요.
""".strip()

    return prompt
