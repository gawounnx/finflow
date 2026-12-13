"""질문 속 종목명 검증과 기사 매칭, 질문의 변동 방향 판정 (#126).

Gemini 호출 없이 로컬 규칙으로만 처리한다. 종목명 후보는 질문 분석(query_analyzer)의
companies 필드에서 받고, 여기서는 그 후보가 질문 원문에 실제로 있는지와
지수·기관·업종 표현이 아닌지만 확인한다.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Literal

# 질문 원문에 있어도 종목이 아닌 지수·시장·기관명.
NON_COMPANY_NAMES = frozenset(
    name.lower()
    for name in (
        "코스피", "코스닥", "코넥스", "나스닥", "다우", "다우존스", "S&P500", "S&P", "닛케이", "항셍",
        "한국은행", "한은", "금통위", "금융통화위원회", "연준", "연방준비제도", "Fed", "FOMC",
        "기재부", "기획재정부", "금융위", "금융위원회", "금감원", "금융감독원", "정부", "국민연금",
        "ECB", "BOJ", "일본은행", "IMF", "외국인", "기관", "개인",
    )
)
# 업종·테마 표현. "~관련주", "~테마주"와 "은행주", "반도체주" 같은 업종명+주.
SECTOR_ROOTS = (
    "은행", "반도체", "조선", "항공", "건설", "금융", "바이오", "2차전지", "이차전지", "방산", "증권",
    "보험", "자동차", "철강", "화학", "게임", "엔터", "원전", "해운", "정유", "유통", "통신", "제약",
    "플랫폼", "AI", "인공지능", "우량", "대형", "중형", "소형", "중소형", "성장", "가치", "배당", "기술",
    "수출", "내수", "에너지", "전력", "소비재", "지주", "리츠",
)
SECTOR_EXPRESSION = re.compile(
    r"(?:관련|테마|업종)주$|(?:업종|섹터|산업|테마)$|^(?:" + "|".join(map(re.escape, SECTOR_ROOTS)) + r")주?$",
    re.IGNORECASE,
)
LATIN = re.compile(r"[A-Za-z]")
HANGUL = re.compile(r"[가-힣]")
# 한글로 끝나는 종목명 바로 뒤에 붙어도 같은 종목으로 보는 조사·접미. 그 밖의 한글이 이어지면
# 다른 이름의 일부로 본다(현대차증권 속 현대차, 카카오페이 속 카카오).
HANGUL_NAME_SUFFIX = (
    r"(?:은|는|이|가|을|를|의|와|과|도|에|에서|로|으로|만|과의|와의|이며|이고|측|"
    r"주|주가|주가가|주가는|주가를|주가도|주식|우|우선주)?(?![가-힣])"
)


def _name_pattern(name: str) -> re.Pattern[str] | None:
    """종목명을 기사·질문에서 찾는 패턴. 띄어쓰기 차이는 허용한다.

    영문으로 시작하거나 끝나는 이름(SK, LG, KT)은 앞뒤에 다른 영문자가 붙은 경우
    (risk, task)를 일치로 보지 않는다. 한글로 끝나는 이름은 뒤에 조사만 붙을 수 있다.
    """
    compact = re.sub(r"\s+", "", name)
    if not compact:
        return None
    body = r"\s*".join(map(re.escape, compact))
    prefix = r"(?<![A-Za-z])" if LATIN.match(compact[0]) else ""
    if LATIN.match(compact[-1]):
        suffix = r"(?![A-Za-z])"
    elif HANGUL.match(compact[-1]):
        suffix = HANGUL_NAME_SUFFIX
    else:
        suffix = ""
    return re.compile(prefix + body + suffix, re.IGNORECASE)


def mentions(name: str, text: str) -> bool:
    pattern = _name_pattern(name)
    return bool(pattern and pattern.search(text or ""))


def is_non_company(name: str) -> bool:
    compact = re.sub(r"\s+", "", name)
    return compact.lower() in NON_COMPANY_NAMES or bool(SECTOR_EXPRESSION.search(compact))


def verify_companies(question: str, candidates: Iterable[Any]) -> list[str]:
    """질문 분석이 제안한 종목명 중 질문 원문에 그대로 있고 지수·기관·업종이 아닌 것만 남긴다."""
    verified: list[str] = []
    for candidate in candidates or ():
        if not isinstance(candidate, str):
            continue
        name = candidate.strip()
        compact = re.sub(r"\s+", "", name)
        if len(compact) < 2 or is_non_company(name) or not mentions(name, question):
            continue
        if all(re.sub(r"\s+", "", other).lower() != compact.lower() for other in verified):
            verified.append(name)
    return verified


def article_company_match(article: dict[str, Any], companies: list[str]) -> tuple[int, set[str]]:
    """기사에 종목명이 어디 나오는지: 2=제목, 1=본문(요약)만, 0=없음. 언급된 종목도 함께 돌려준다."""
    title = str(article.get("title") or "")
    summary = str(article.get("summary") or "")
    in_title = {name for name in companies if mentions(name, title)}
    in_body = {name for name in companies if mentions(name, summary)}
    if in_title:
        return 2, in_title | in_body
    if in_body:
        return 1, in_body
    return 0, set()


Direction = Literal["상승", "하락"]

UP_EXPRESSION = re.compile(r"상승|올랐|오른|오르|올라|급등|강세|반등|치솟|뛰었|뛴|상향")
DOWN_EXPRESSION = re.compile(r"하락|떨어|내린|내렸|내려|급락|약세|폭락|밀린|밀렸|빠진|빠졌|하향|부진")
NEUTRAL_EXPRESSION = re.compile(r"등락|변동|움직|출렁|흐름|추이|변화")
WHY_EXPRESSION = re.compile(r"이유|원인|왜|배경|때문")


def question_direction(question: str) -> Direction | None:
    """원인을 묻는 질문의 변동 방향. 상승·하락이 함께 있거나 중립 표현이면 None이다.

    '영향', '관계' 질문은 이미 일어난 변동의 원인을 묻지 않으므로 방향을 정하지 않는다.
    """
    if not WHY_EXPRESSION.search(question or "") or NEUTRAL_EXPRESSION.search(question):
        return None
    up = bool(UP_EXPRESSION.search(question))
    down = bool(DOWN_EXPRESSION.search(question))
    if up == down:
        return None
    return "상승" if up else "하락"
