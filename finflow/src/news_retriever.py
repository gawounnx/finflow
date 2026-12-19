"""금융뉴스를 키워드·벡터·최신성 기준으로 하이브리드 검색한다."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import chromadb

from .static_embedding import StaticEmbeddingModel, load_static_embedding
from .stock_entities import article_company_match


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_NEWS_PATH = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "naver_financial_news.json"
)

CHROMA_PATH = PROJECT_ROOT / "data" / "chroma"
NEWS_COLLECTION_NAME = "financial_news"
MODEL_NAME = "kekeappa/kor-static-embedding-128"
SOURCE_TIER_PATH = Path(__file__).with_name("news_source_tiers.json")
SOURCE_TIER_ADJUSTMENTS = {1: 0.75, 2: 0.0, 3: -0.75}
logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_news_source_tiers() -> dict[str, int]:
    return json.loads(SOURCE_TIER_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=512)
def news_source_tier(host: str) -> int:
    tiers = load_news_source_tiers()
    labels = host.rstrip(".").lower().split(".")
    for index in range(len(labels) - 1):
        domain = ".".join(labels[index:])
        if domain in tiers:
            return tiers[domain]
    if host:
        logger.debug("Unclassified news publisher: %s", host)
    return 2


def source_tier_adjustment(url: str) -> float:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return 0.0
    return SOURCE_TIER_ADJUSTMENTS[news_source_tier(host)]

# 뉴스 파이프라인(load_news_to_chromadb.py)이 남기는 보관 기간과 같은 값을 쓴다.
DEFAULT_NEWS_RETENTION_DAYS = 7

# "최근 뉴스" 같은 질문에서 최신 기사가 키워드 점수에 밀리지 않도록 하는 설정.
# 키워드 1개당 최대 8점(제목 5 + 요약 2 + 수집어 1)이라 키워드가 많을수록 점수 차가
# 커지므로, 최신 가산점 상한도 키워드 수에 비례해 키운다.
RECENCY_INTENT_KEYWORDS = (
    "최근", "최신", "요즘", "근래", "방금", "오늘", "어제", "현재", "이번주", "금주",
)
RECENT_INTENT_BONUS_PER_KEYWORD = 2.0
RECENT_INTENT_MIN_BONUS = 6.0
RECENT_INTENT_HALF_LIFE_DAYS = 1.5


def has_recency_intent(query: str) -> bool:
    """질문이 최신 소식을 원하는지(최근·오늘 등) 판단한다."""
    normalized = str(query or "").replace(" ", "")
    return any(keyword in normalized for keyword in RECENCY_INTENT_KEYWORDS)


def get_news_retention_days() -> int:
    """뉴스 제공 범위(일). NEWS_RETENTION_DAYS가 비었거나 잘못되면 기본값."""
    raw_value = os.getenv("NEWS_RETENTION_DAYS", "").strip()

    try:
        value = int(raw_value)
    except ValueError:
        return DEFAULT_NEWS_RETENTION_DAYS

    return value if value >= 1 else DEFAULT_NEWS_RETENTION_DAYS


def open_chroma_client() -> Any:
    """현재 CHROMA_PATH의 ChromaDB를 연다.

    빈 폴더에서 PersistentClient를 열면 빈 DB가 새로 생기므로,
    DB 파일이 없으면 데이터 준비 방법과 함께 오류를 낸다.
    """
    if not (CHROMA_PATH / "chroma.sqlite3").exists():
        raise FileNotFoundError(
            f"ChromaDB 데이터가 없습니다: {CHROMA_PATH}. "
            "finflow/README.md의 '데이터 준비'에 따라 "
            "스냅샷을 내려받으세요."
        )

    return chromadb.PersistentClient(
        path=str(CHROMA_PATH)
    )

VECTOR_CANDIDATE_COUNT = 30

KOREA_TIME = ZoneInfo("Asia/Seoul")
KOREAN_POLICY_ENTITY = re.compile(r"(?<![가-힣])(?:한국은행|한은|금통위|금융통화위원회)")
RATE_OUTCOME_WORDS = ("인상", "인하", "동결", "유지")
RATE_DECISION_WORDS = (*RATE_OUTCOME_WORDS, "결정", "발표", "정했", "정한", "올렸", "내렸")
FORECAST_WORDS = (
    "전망", "예상", "예고", "가능성", "할까", "무게", "여부", "예정", "촉각",
    "검토", "유력", "앞두고",
)
UNCONFIRMED_OUTCOME = re.compile(
    r"미확정|사실무근|확정(?:이|은|된(?:것은|건|게))?(?:아냐|아니|되지|안됐)"
)
EXCHANGE_RATE_MOVEMENTS = (
    "상승", "하락", "아래", "위로", "떨어", "내려", "올라", "올랐", "내렸",
    "반등", "보합", "마감",
)
POLICY_SUBJECT_SUFFIX = r"(?:의|가|이|는|은)?(?:(?:금통위|금융통화위원회)(?:의|가|는)?)?"
RATE_DECISION_HEADLINE = re.compile(
    POLICY_SUBJECT_SUFFIX + r"(?:기준|정책)금리(?:를|는)?(?:연)?(?:\d+(?:로|에서)?)?"
    r"(?:인상|인하|동결|유지)(?!하지)"
)
FX_POLICY_HEADLINE = re.compile(
    POLICY_SUBJECT_SUFFIX + r"(?:기준|정책)?금리(?:결정|발표|인상|인하|동결|유지)(?:직후|이후|후|뒤|에|여파)"
)

STOPWORDS = {
    "요즘",
    "최근",
    "현재",
    "오늘",
    "어제",
    "이번",
    "금주",
    "이번주",
    "왜",
    "어떤",
    "어떻게",
    "알려줘",
    "설명해줘",
    "뉴스",
    "기사",
    "대한",
    "관련",
    "것",
    "이유",
    "동향",
    "전망",
    "변동",
    "변동한",
    "변화",
    "변화한",
    "영향",
    "미친",
    "분석",
}

# ---------- 원인 질문 (#86 ③) ----------
# "이번 주 코스피 변동 원인"처럼 변동의 원인·배경·관계를 묻는 질문이면, 질문 대상을 다루고
# 원인을 서술하는 기사를 앞으로, 대상이 다르거나 순위만 나열한 기사를 뒤로 보낸다.
# 기사를 빼지는 않는다(점수만 조정).
CAUSE_INTENT = re.compile(r"원인|이유|왜|배경|관계|영향|때문")
# 질문에서 대상이 아닌 말(원인 표현, 움직임 표현, 너무 넓은 말)
CAUSE_SUBJECT_STOPWORDS = {
    "원인", "이유", "배경", "관계", "영향", "때문",
    "상승", "하락", "변동", "등락", "급등", "급락", "오른", "올린", "내린",
    "떨어진", "떨어지", "움직인", "움직이", "이어지", "지속", "흐름", "주가", "미치",
    # 요청 표현
    "근거", "알려", "주세요", "설명", "뭐야", "무엇", "쉽게", "정리",
}
# 원인·배경을 서술할 때 쓰는 표현
CAUSE_EXPRESSIONS = (
    "영향", "우려", "때문", "여파", "기대감", "경계감", "에 따른", "요인", "배경",
    "이유", "원인", "탓", "힘입", "부담", "압력", "반영", "변수",
)
# 순위·목록 나열형 제목
LIST_TITLE = re.compile(
    r"(순매수|순매도|거래대금|시가총액|상승률|하락률)\s*액?\s*(상위|하위|top|톱|\d+\s*위)"
    r"|종목\s*순위|상위\s*종목|top\s*\d+|톱\s*\d+",
    re.IGNORECASE,
)
# 본문 앞부분에 순위 집계가 있으면 제목이 평범해도 나열형으로 본다
# (예: "외국인, 한 주간 ○○ 816억원 순매도" + 본문 "외국인 순매도액 1위").
LIST_SUMMARY = re.compile(
    r"(순매수|순매도)\s*액?\s*(상위|\d+\s*위)|주간\s*집계\s*기준",
)
LIST_SUMMARY_CHARS = 300
LIST_TITLE_DIGIT_RATIO = 0.3

CAUSE_SUBJECT_MISSING_PENALTY = -6.0   # 질문 대상이 제목·본문에 하나도 없음
CAUSE_SUBJECT_PARTIAL_PENALTY = -2.0   # 대상이 둘 이상인데 일부만 있음(관계 질문)
CAUSE_SUBJECT_IN_TITLE_BONUS = 2.0     # 대상을 모두 다루고, 제목 주제에도 대상이 있음
CAUSE_SUBJECT_BODY_ONLY_PENALTY = -2.0 # 대상이 제목 주제(title_topic)에 없음
CAUSE_EXPRESSION_BONUS = 2.0           # 대상을 다루면서 원인 표현이 있음
LIST_ARTICLE_PENALTY = -4.0            # 순위·목록 나열형
CAUSE_SUBJECT_MAX_TERMS = 2            # 대상 점수를 쓰는 질문의 최대 대상 말 수
TITLE_TOPIC_MAX_CHARS = 15             # "항공주, …"처럼 쉼표 앞 머리말을 제목 주제로 보는 최대 길이
TITLE_TAGS = re.compile(r"^\s*(?:\[[^\]]*\]\s*)+")


# "원·달러"는 하나의 대상이다. 나누면 "달러"만으로 해외 주가 기사(목표주가 ○○달러)도 대상으로 잡힌다.
KRW_USD = re.compile(r"원\s*[·ㆍ/\-]?\s*달러")
RELATION_QUESTION = re.compile(
    r"(?:[가-힣·0-9]+\s+){0,2}[가-힣·0-9]+(?:와|과)\s+"
    r"(?:[가-힣·0-9]+\s+){0,2}[가-힣·0-9]+(?:의\s+관계)?"
    r"|[가-힣·0-9 ]{2,36}에\s+미치는\s+영향"
)
RELATION_CAUSAL_LINK = re.compile(
    r"때문|여파|영향을? (?:받|받아|주|끼치|미치)|에 따른|면서|에 따라|"
    r"으로 인해|에 힘입|을 초래|를 초래|을 유발|를 유발|"
    r"(?:압력|부담)을? (?:가했|높였|줄였)|을? 뒷받침|(?:원인|배경)(?:은|으로|이다)"
)
RELATION_SENTENCES = re.compile(r"[\n!?]+|(?<!\d)\.(?=\s|$)|\.(?=\s+[가-힣])")
RELATION_CHANGE = re.compile(r"(?:상승|하락|인상|인하|급등|급락|변동|증가|감소)(?=와|과|\s|$)")
RELATION_RERANK_LIMIT = 10
RELATION_MIN_SIMILARITY = 0.45


def _normalize_cause_text(text: str) -> str:
    # 한은·금통위는 한국은행과 같은 대상으로 본다.
    return KOREAN_POLICY_ENTITY.sub("한국은행", KRW_USD.sub("원달러", text.lower()))


def has_cause_intent(question: str | None) -> bool:
    """질문이 변동의 원인·배경·관계를 묻는지 판단한다."""
    return bool(question) and bool(CAUSE_INTENT.search(question))


def cause_subject_terms(question: str) -> list[str]:
    """원인 질문의 대상 말(예: "이번 주 코스피 변동 원인" → ["코스피"])."""
    return [
        keyword for keyword in extract_query_keywords(_normalize_cause_text(question))
        if keyword not in CAUSE_SUBJECT_STOPWORDS
    ]


def relation_search(query: str, question: str) -> tuple[str, list[str]]:
    """짧은 관계 질문의 두 대상을 추출하고, 기존 검색어에 누락된 대상만 보강한다.

    query_analyzer가 생성한 확장 검색어(동의어·세부 키워드·최신성 표현)를 덮어쓰지 않고
    유지한 채, 누락된 핵심 대상만 뒤에 덧붙여 과적합과 검색어 손실을 막는다.
    """
    text = question.strip().rstrip("?")
    if not RELATION_QUESTION.fullmatch(text):
        return query, []
    if "영향" not in text and "관계" not in text and not RELATION_CHANGE.search(text):
        return query, []

    subjects = cause_subject_terms(text)
    if len(subjects) != 2 or subjects[0] in subjects[1] or subjects[1] in subjects[0]:
        return query, []

    clean = query.strip()
    if not clean:
        return " ".join(subjects), subjects

    normalized_query = _normalize_cause_text(clean)
    missing = [subject for subject in subjects if subject not in normalized_query]
    if not missing:
        return clean, subjects

    return f"{clean} {' '.join(missing)}", subjects


def is_list_article(title: str, summary: str = "") -> bool:
    """순위·목록 나열형 기사인지 판단한다(종목 순위, 숫자 위주 제목, 본문 앞 순위 집계)."""
    if LIST_TITLE.search(title) or LIST_SUMMARY.search(summary[:LIST_SUMMARY_CHARS]):
        return True
    visible = [char for char in title if not char.isspace()]
    digits = sum(char.isdigit() for char in visible)
    return bool(visible) and digits / len(visible) >= LIST_TITLE_DIGIT_RATIO


def title_topic(title: str) -> str:
    """제목이 다루는 주제 부분.

    "[특징주] 항공주, 국제유가·환율 하락에 기대감"처럼 짧은 머리말 뒤에 쉼표가 오면 머리말이
    주제다. 쉼표 뒤의 말(환율)은 주제(항공주)가 움직인 원인으로 나온 것이다.
    머리말이 없으면 제목 전체를 주제로 본다.
    """
    text = TITLE_TAGS.sub("", title)
    head, comma, _ = text.partition(",")
    return head if comma and len(head.strip()) <= TITLE_TOPIC_MAX_CHARS else text


def rerank_relation_articles(
    articles: list[dict[str, Any]], question: str, subjects: list[str],
) -> list[dict[str, Any]]:
    """승격은 결과가 제목 주제에 있고 본문이 두 대상을 연결하는 기사 한 건으로 제한한다."""
    cause, outcome = subjects
    passages: list[str] = []
    positions: list[int] = []
    for index, article in enumerate(articles[:RELATION_RERANK_LIMIT]):
        title = str(article.get("title") or "")
        summary = str(article.get("summary") or "")[:700]
        if outcome not in _normalize_cause_text(title_topic(title)) or is_list_article(title, summary):
            continue
        _, marker, body = summary.partition("뉴스 내용:")
        for sentence in RELATION_SENTENCES.split(body if marker else summary):
            normalized = _normalize_cause_text(sentence)
            if any(
                cause in normalized[:link.start()] and outcome in normalized[link.end():]
                for link in RELATION_CAUSAL_LINK.finditer(normalized)
            ):
                if index == 0:
                    return articles
                positions.append(index)
                passages.append(sentence.strip())

    if not passages:
        return articles

    vectors = load_embedding_model().encode([question, *passages])
    similarities = vectors[1:] @ vectors[0]
    promoted = next(
        (index for index, score in zip(positions, similarities, strict=True) if score >= RELATION_MIN_SIMILARITY),
        None,
    )
    if promoted is None:
        return articles

    return [articles[promoted], *articles[:promoted], *articles[promoted + 1:]]


def cause_adjustment(title: str, summary: str, subject_terms: list[str]) -> float:
    """원인 질문일 때 기사 점수에 더할 값. 음수여도 기사는 후보에 남는다."""
    title_text = _normalize_cause_text(title)
    topic_text = _normalize_cause_text(title_topic(title))
    text = f"{title_text}\n{_normalize_cause_text(summary)}"
    adjustment = LIST_ARTICLE_PENALTY if is_list_article(title, summary) else 0.0

    # 대상 말이 셋 이상인 긴 질문은 대상 추출이 부정확하다(예: "한국은행 기준금리 결정과
    # 그 배경"에서 '결정'이 '한국은행'과 같은 무게가 되어 다른 나라 금리 결정 기사가 올라온다).
    # 그래서 대상 점수는 "코스피 변동 원인", "금리와 은행주의 관계" 같은 짧은 질문에만 쓴다.
    if not subject_terms or len(subject_terms) > CAUSE_SUBJECT_MAX_TERMS:
        return adjustment

    covered = [term for term in subject_terms if term in text]
    if not covered:
        return adjustment + CAUSE_SUBJECT_MISSING_PENALTY
    if len(covered) < len(subject_terms):
        adjustment += CAUSE_SUBJECT_PARTIAL_PENALTY
    # 대상 말이 제목 주제에 없으면(본문에만 있거나 제목의 원인 부분에만 있으면) 다른 주제의
    # 기사가 지나가며 언급한 것일 수 있다. 예: "[특징주] 항공주, 국제유가·환율 하락에 기대감"은
    # 환율이 오른 이유가 아니라 항공주가 오른 이유를 다룬다.
    if not any(term in topic_text for term in subject_terms):
        adjustment += CAUSE_SUBJECT_BODY_ONLY_PENALTY
    elif len(covered) == len(subject_terms):
        adjustment += CAUSE_SUBJECT_IN_TITLE_BONUS

    if any(expression in text for expression in CAUSE_EXPRESSIONS):
        adjustment += CAUSE_EXPRESSION_BONUS
    return adjustment


EXCLUDED_TITLE_PATTERNS = [
    r"^\[(포토|mhn포토)\]",
    r"월드컵",
    r"영화",
    r"드라마",
    r"배우",
    r"가수",
    r"연예",
    r"축구",
    r"야구",
    r"골프",
]


@lru_cache(maxsize=1)
def load_news_articles(
    news_path: str | Path = DEFAULT_NEWS_PATH,
) -> list[dict[str, Any]]:
    """뉴스 JSON을 읽고, 파일이 없으면 ChromaDB에서 복원한다."""
    path = Path(news_path)

    if path.exists():
        try:
            with path.open(
                "r",
                encoding="utf-8",
            ) as file:
                data = json.load(file)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"뉴스 JSON 형식이 올바르지 않습니다: {path}"
            ) from exc

        articles = data.get("articles", [])

        if not isinstance(articles, list):
            raise ValueError(
                "JSON의 articles 값은 리스트여야 합니다."
            )

        return articles

    print(
        "[정보] 로컬 뉴스 JSON이 없어 "
        "ChromaDB에서 뉴스 데이터를 불러옵니다."
    )

    client = open_chroma_client()

    collection = client.get_collection(
        name=NEWS_COLLECTION_NAME
    )

    result = collection.get(
        include=[
            "documents",
            "metadatas",
        ]
    )

    ids = result.get("ids", [])
    documents = result.get("documents", [])
    metadatas = result.get("metadatas", [])

    articles: list[dict[str, Any]] = []
    seen_article_ids: set[str] = set()

    for chunk_id, document, metadata in zip(
        ids,
        documents,
        metadatas,
        strict=True,
    ):
        metadata = metadata or {}

        article_id = str(
            metadata.get(
                "article_id",
                chunk_id,
            )
        )

        if article_id in seen_article_ids:
            continue

        articles.append(
            {
                "article_id": article_id,
                "title": metadata.get(
                    "title",
                    "제목 없음",
                ),
                "summary": document or "",
                "published_at": metadata.get(
                    "published_at",
                    "",
                ),
                "collected_at": metadata.get(
                    "collected_at",
                    "",
                ),
                "category": metadata.get(
                    "category",
                    "미분류",
                ),
                "original_url": metadata.get(
                    "original_url",
                    "",
                ),
                "naver_url": metadata.get(
                    "naver_url",
                    "",
                ),
                "financial_relevance_score": metadata.get(
                    "financial_relevance_score",
                    0,
                ),
                "source_type": metadata.get(
                    "source_type",
                    "chromadb",
                ),
                "search_queries": [],
            }
        )

        seen_article_ids.add(article_id)

    if not articles:
        raise ValueError(
            "ChromaDB에서 뉴스 데이터를 찾지 못했습니다."
        )

    return articles


def is_excluded_article(
    title: str,
) -> bool:
    """검색 품질을 떨어뜨리는 명백한 비금융 기사를 제외한다."""
    return any(
        re.search(
            pattern,
            title,
            flags=re.IGNORECASE,
        )
        for pattern in EXCLUDED_TITLE_PATTERNS
    )


def normalize_korean_keyword(
    word: str,
) -> str:
    """간단한 한국어 조사와 어미를 제거한다."""
    suffixes = [
        "으로부터",
        "에게서",
        "에서는",
        "으로는",
        "이라는",
        "이라고",
        "에서",
        "에게",
        "한테",
        "으로",
        "로는",
        "에는",
        "부터",
        "까지",
        "보다",
        "처럼",
        "하고",
        "이며",
        "이고",
        "이나",
        "거나",
        "은",
        "는",
        "이",
        "가",
        "을",
        "를",
        "에",
        "의",
        "와",
        "과",
        "도",
        "로",
    ]

    normalized = word.strip().lower()

    for suffix in suffixes:
        if (
            normalized.endswith(suffix)
            and len(normalized) - len(suffix) >= 2
        ):
            return normalized[:-len(suffix)]

    return normalized


def extract_query_keywords(
    query: str,
) -> list[str]:
    """질문에서 검색 핵심어를 추출한다."""
    words = re.findall(
        r"[가-힣A-Za-z0-9]+",
        query.lower(),
    )

    keywords: list[str] = []

    for word in words:
        normalized = normalize_korean_keyword(
            word
        )

        if len(normalized) < 2:
            continue

        if normalized in STOPWORDS:
            continue

        keywords.append(normalized)

    return list(dict.fromkeys(keywords))


def infer_search_days(
    query: str,
) -> int:
    """뉴스 검색 범위(일). 질문의 기간 표현을 따르되 제공 범위를 넘지 않는다."""
    return min(
        infer_requested_days(query),
        get_news_retention_days(),
    )


def infer_requested_days(
    query: str,
) -> int:
    """질문의 기간 표현에 따라 요청 기간(일)을 추정한다."""
    normalized = query.lower().replace(" ", "")

    explicit_patterns = [
        (r"(\d+)일", 1),
        (r"(\d+)주", 7),
        (r"(\d+)개월", 30),
        (r"(\d+)년", 365),
    ]

    for pattern, multiplier in explicit_patterns:
        match = re.search(pattern, normalized)

        if match:
            value = int(match.group(1))

            # 비교를 위해 요청 기간보다 조금 넓게 검색한다.
            return min(
                max(value * multiplier * 2, 3),
                365,
            )

    if any(
        keyword in normalized
        for keyword in ["오늘", "어제", "현재"]
    ):
        return 3

    if any(
        keyword in normalized
        for keyword in ["이번주", "금주"]
    ):
        return 14

    if any(
        keyword in normalized
        for keyword in ["이번달", "금월"]
    ):
        return 45

    if "올해" in normalized:
        return 365

    return 30


def parse_published_at(
    value: str | None,
) -> datetime:
    """날짜 문자열을 UTC datetime으로 변환한다."""
    if not value:
        return datetime.min.replace(
            tzinfo=timezone.utc
        )

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            parsed = parsed.replace(
                tzinfo=timezone.utc
            )

        return parsed.astimezone(
            timezone.utc
        )

    except ValueError:
        return datetime.min.replace(
            tzinfo=timezone.utc
        )


def calculate_keyword_score(
    article: dict[str, Any],
    keywords: list[str],
) -> float:
    """제목·요약·수집 검색어의 키워드 일치 점수를 계산한다."""
    title = str(
        article.get("title", "")
    ).lower()

    summary = str(
        article.get("summary", "")
    ).lower()

    search_queries = article.get(
        "search_queries",
        [],
    )

    if not isinstance(search_queries, list):
        search_queries = []

    search_query_text = " ".join(
        map(str, search_queries)
    ).lower()

    score = 0.0

    for keyword in keywords:
        if keyword in title:
            score += 5.0

        if keyword in summary:
            score += 2.0

        if keyword in search_query_text:
            score += 1.0

    return score


def calculate_recency_score(
    published_at: str | None,
    search_days: int,
    prefer_recent: bool = False,
    keyword_count: int = 0,
) -> float:
    """검색 기간 안에서 최신 기사에 가점을 준다.

    기본: 0~3점, 기간에 걸쳐 선형 감소.
    prefer_recent(최근 소식 질문): 상한을 키워드 수에 비례해 키우고
    RECENT_INTENT_HALF_LIFE_DAYS마다 절반으로 줄여, 같은 주제의 더 새 기사를 앞세운다.
    """
    published = parse_published_at(
        published_at
    )

    if published.year <= 1:
        return 0.0

    now = datetime.now(
        timezone.utc
    )

    age_days = max(
        (now - published).total_seconds()
        / 86400,
        0.0,
    )

    if age_days > search_days:
        return -100.0

    if prefer_recent:
        max_bonus = max(
            RECENT_INTENT_MIN_BONUS,
            RECENT_INTENT_BONUS_PER_KEYWORD * keyword_count,
        )
        return max_bonus * 0.5 ** (age_days / RECENT_INTENT_HALF_LIFE_DAYS)

    return max(
        0.0,
        3.0 * (
            1.0 - age_days / search_days
        ),
    )


@lru_cache(maxsize=1)
def load_embedding_model() -> StaticEmbeddingModel:
    """뉴스 질문 임베딩 모델을 PyTorch 없이 불러온다. 금융용어 검색과 같은 모델을 공유한다."""
    return load_static_embedding(MODEL_NAME)


def search_vector_candidates(
    query: str,
    candidate_count: int,
) -> list[dict[str, Any]]:
    """ChromaDB에서 의미가 유사한 뉴스 후보를 검색한다."""
    client = open_chroma_client()

    collection = client.get_collection(
        name=NEWS_COLLECTION_NAME
    )

    model = load_embedding_model()

    query_embedding = model.encode(
        [query],
        convert_to_numpy=True,
        normalize_embeddings=True,
    )[0].astype(float).tolist()

    result = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(
            candidate_count,
            collection.count(),
        ),
        include=[
            "documents",
            "metadatas",
            "distances",
        ],
    )

    ids = result.get("ids", [[]])[0]
    documents = result.get(
        "documents",
        [[]],
    )[0]
    metadatas = result.get(
        "metadatas",
        [[]],
    )[0]
    distances = result.get(
        "distances",
        [[]],
    )[0]

    candidates: list[dict[str, Any]] = []

    for chunk_id, document, metadata, distance in zip(
        ids,
        documents,
        metadatas,
        distances,
        strict=True,
    ):
        similarity = max(
            0.0,
            1.0 - float(distance),
        )

        candidates.append(
            {
                "chunk_id": chunk_id,
                "document": document,
                "metadata": metadata,
                "vector_similarity": similarity,
            }
        )

    return candidates


def search_keyword_candidates(
    articles: list[dict[str, Any]],
    keywords: list[str],
    candidate_count: int = 30,
    newest_first: bool = False,
    *,
    priority_article_ids: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    """JSON 뉴스에서 키워드 일치 후보를 찾는다.

    newest_first=True면 키워드가 하나라도 맞는 기사 중 최신순으로 고른다.
    """
    candidates: list[dict[str, Any]] = []

    for article in articles:
        score = calculate_keyword_score(
            article=article,
            keywords=keywords,
        )

        if score <= 0 and str(article.get("article_id")) not in priority_article_ids:
            continue

        candidates.append(
            {
                "article": article,
                "keyword_score": score,
            }
        )

    if newest_first:
        candidates.sort(
            key=lambda item: (
                parse_published_at(
                    item["article"].get(
                        "published_at"
                    )
                ),
                item["keyword_score"],
            ),
            reverse=True,
        )
    else:
        candidates.sort(
            key=lambda item: (
                str(item["article"].get("article_id")) in priority_article_ids,
                item["keyword_score"],
                parse_published_at(
                    item["article"].get(
                        "published_at"
                    )
                ),
            ),
            reverse=True,
        )

    return candidates[:candidate_count]


def requested_news_day(question: str) -> date | None:
    """질문에 날짜가 있으면 한국시간 기준의 날짜로 해석한다."""
    numeric = re.search(r"(?<!\d)(\d{4})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})(?!\d)", question)
    if numeric:
        return date(*map(int, numeric.groups()))

    today = datetime.now(KOREA_TIME).date()
    korean = re.search(r"(?:(\d{4})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일", question)
    if korean:
        year, month, day = korean.groups()
        return date(int(year) if year else today.year, int(month), int(day))
    for word, offset in (("어제", -1), ("오늘", 0), ("내일", 1)):
        if word in question:
            return today + timedelta(days=offset)
    return None


def find_event_evidence(
    articles: list[dict[str, Any]],
    question: str,
    search_days: int,
) -> frozenset[str]:
    """금통위 결정과 직후 환율 관측 질문에 직접 답하는 기사 ID를 찾는다."""
    question_text = re.sub(r"[^가-힣0-9]", "", question)
    if (
        not KOREAN_POLICY_ENTITY.search(question)
        or "금리" not in question_text
        or not any(word in question_text for word in RATE_DECISION_WORDS)
        or any(word in question_text for word in FORECAST_WORDS)
        or re.search(r"다음(?:번)?(?:금통위|금융통화위원회|회의|기준금리|정책금리|결정|한국은행)|향후", question_text)
    ):
        return frozenset()

    exchange_rate = "원달러" in question_text and "환율" in question_text
    if not exchange_rate and (
        not any(word in question_text for word in ("기준금리", "정책금리"))
        or "환율" in question_text
    ):
        return frozenset()

    try:
        requested_day = requested_news_day(question)
    except ValueError:
        return frozenset()
    if exchange_rate and (
        any(word in question_text for word in ("직전", "결정전", "발표전"))
        or (
            requested_day is None
            and not any(word in question_text for word in ("직후", "이후", "당시"))
        )
    ):
        return frozenset()

    matched_ids = set()
    for article in articles:
        article_id = article.get("article_id")
        title = str(article.get("title", ""))
        headline, *rest = re.split(r"[…⋯]|[.·]{2,}", title, maxsplit=1)
        compact_headline = re.sub(r"[^가-힣0-9]", "", headline)
        continuation = re.sub(r"[^가-힣0-9]", "", rest[0]) if rest else ""
        if (
            not article_id
            or "?" in headline
            or "？" in headline
            or any(word in compact_headline for word in FORECAST_WORDS)
            or continuation.startswith(FORECAST_WORDS)
            or UNCONFIRMED_OUTCOME.search(compact_headline)
            or UNCONFIRMED_OUTCOME.search(continuation)
        ):
            continue
        entity = KOREAN_POLICY_ENTITY.search(headline)
        if not entity:
            continue
        policy_headline = re.sub(r"[^가-힣0-9]", "", headline[entity.end():])
        if exchange_rate:
            if (
                "원달러환율" not in compact_headline
                or not FX_POLICY_HEADLINE.match(policy_headline)
                or not any(word in compact_headline for word in EXCHANGE_RATE_MOVEMENTS)
            ):
                continue
        elif not RATE_DECISION_HEADLINE.match(policy_headline):
            continue
        elif not (
            re.search(r"\d+(?:\.\d+)?\s*%", headline)
            or any(
                f"{word}{ending}" in str(article.get("summary", ""))
                for word in RATE_OUTCOME_WORDS
                for ending in ("했다", "하였다", "하기로")
            )
        ):
            continue

        published_at = article.get("published_at")
        if requested_day and parse_published_at(published_at).astimezone(KOREA_TIME).date() != requested_day:
            continue
        if is_excluded_article(title) or calculate_recency_score(published_at, search_days) < 0:
            continue
        matched_ids.add(str(article_id))
    return frozenset(matched_ids)


def search_financial_news(
    query: str,
    top_k: int = 5,
    news_path: str | Path = DEFAULT_NEWS_PATH,
    prefer_recent: bool | None = None,
    *,
    original_query: str | None = None,
    companies: list[str] | None = None,
) -> list[dict[str, Any]]:
    """금융뉴스를 하이브리드 방식으로 검색한다.

    prefer_recent가 None이면 query의 표현(최근·오늘 등)으로 판단한다.
    original_query가 주어지면 사용자가 명시한 사건과 날짜를 근거 선택에 사용한다.
    companies(질문 원문에서 확인한 종목명)가 있으면 그 종목이 언급된 기사만 돌려준다.
    종목 기사가 없으면 다른 기사로 채우지 않고 빈 목록을 돌려준다(#126).
    """
    clean_query = query.strip()

    if not clean_query:
        raise ValueError(
            "검색 질문이 비어 있습니다."
        )

    if top_k <= 0:
        raise ValueError(
            "top_k는 1 이상이어야 합니다."
        )

    search_days = infer_search_days(clean_query)
    if prefer_recent is None:
        prefer_recent = has_recency_intent(clean_query)
    clean_query, relation_subjects = relation_search(clean_query, original_query or "")

    articles = load_news_articles(
        news_path
    )

    article_by_id = {
        str(article.get("article_id")): article
        for article in articles
        if article.get("article_id")
    }

    keywords = extract_query_keywords(
        clean_query
    )

    priority_article_ids = (
        find_event_evidence(articles, original_query, search_days)
        if original_query else frozenset()
    )

    vector_candidates = search_vector_candidates(
        query=clean_query,
        candidate_count=VECTOR_CANDIDATE_COUNT,
    )

    keyword_candidates = search_keyword_candidates(
        articles=articles,
        keywords=keywords,
        candidate_count=VECTOR_CANDIDATE_COUNT,
        priority_article_ids=priority_article_ids,
    )

    if prefer_recent:
        # 키워드 점수 순 후보만으로는 새 기사가 빠질 수 있어 최신순 후보를 더한다.
        keyword_candidates = keyword_candidates + search_keyword_candidates(
            articles=articles,
            keywords=keywords,
            candidate_count=VECTOR_CANDIDATE_COUNT,
            newest_first=True,
        )

    if companies:
        # 점수 순 후보에 종목 기사가 빠지지 않도록, 종목명이 든 기사를 모두 후보에 넣는다.
        keyword_candidates = keyword_candidates + [
            {"article": article, "keyword_score": calculate_keyword_score(article=article, keywords=keywords)}
            for article in articles
            if article_company_match(article, companies)[0]
        ]

    scored_articles: list[dict[str, Any]] = []
    seen_article_ids: set[str] = set()

    for candidate in vector_candidates:
        metadata = candidate["metadata"]

        article_id = str(
            metadata.get("article_id", "")
        )

        if not article_id:
            continue

        if article_id in seen_article_ids:
            continue

        published_at = str(
            metadata.get("published_at", "")
        )

        recency_score = calculate_recency_score(
            published_at=published_at,
            search_days=search_days,
            prefer_recent=prefer_recent,
            keyword_count=len(keywords),
        )

        if recency_score < 0:
            continue

        raw_article = article_by_id.get(
            article_id,
            {},
        )

        title = str(
            metadata.get(
                "title",
                raw_article.get(
                    "title",
                    "제목 없음",
                ),
            )
        )

        if is_excluded_article(title):
            continue

        summary = str(
            raw_article.get(
                "summary",
                candidate["document"],
            )
        )

        keyword_article = {
            **raw_article,
            "title": title,
            "summary": summary,
        }

        keyword_score = calculate_keyword_score(
            article=keyword_article,
            keywords=keywords,
        )

        relevance_score = float(
            metadata.get(
                "financial_relevance_score",
                0,
            )
            or 0
        )

        vector_similarity = float(
            candidate["vector_similarity"]
        )

        if vector_similarity < 0.25:
            continue

        keyword_penalty = (
            -3.0
            if keywords and keyword_score == 0
            else 0.0
        )

        hybrid_score = (
            vector_similarity * 10.0
            + keyword_score
            + relevance_score * 0.5
            + recency_score
            + keyword_penalty
        )

        result = {
            **raw_article,
            "article_id": article_id,
            "title": title,
            "summary": summary,
            "published_at": published_at,
            "category": metadata.get(
                "category",
                raw_article.get(
                    "category",
                    "미분류",
                ),
            ),
            "original_url": metadata.get(
                "original_url",
                raw_article.get(
                    "original_url",
                    "",
                ),
            ),
            "vector_similarity": round(
                vector_similarity,
                4,
            ),
            "keyword_score": round(
                keyword_score,
                4,
            ),
            "recency_score": round(
                recency_score,
                4,
            ),
            "retrieval_score": round(
                hybrid_score,
                4,
            ),
            "search_days": search_days,
        }

        scored_articles.append(result)
        seen_article_ids.add(article_id)

    for candidate in keyword_candidates:
        raw_article = candidate["article"]

        article_id = str(
            raw_article.get("article_id", "")
        )

        if not article_id:
            continue

        if article_id in seen_article_ids:
            continue

        title = str(
            raw_article.get(
                "title",
                "제목 없음",
            )
        )

        if is_excluded_article(title):
            continue

        published_at = str(
            raw_article.get(
                "published_at",
                "",
            )
        )

        recency_score = calculate_recency_score(
            published_at=published_at,
            search_days=search_days,
            prefer_recent=prefer_recent,
            keyword_count=len(keywords),
        )

        if recency_score < 0:
            continue

        keyword_score = float(
            candidate["keyword_score"]
        )

        relevance_score = float(
            raw_article.get(
                "financial_relevance_score",
                0,
            )
            or 0
        )

        hybrid_score = (
            keyword_score
            + relevance_score * 0.5
            + recency_score
        )

        result = {
            **raw_article,
            "article_id": article_id,
            "title": title,
            "summary": str(
                raw_article.get("summary", "")
            ),
            "published_at": published_at,
            "category": raw_article.get(
                "category",
                "미분류",
            ),
            "original_url": raw_article.get(
                "original_url",
                "",
            ),
            "vector_similarity": 0.0,
            "keyword_score": round(
                keyword_score,
                4,
            ),
            "recency_score": round(
                recency_score,
                4,
            ),
            "retrieval_score": round(
                hybrid_score,
                4,
            ),
            "search_days": search_days,
        }

        scored_articles.append(result)
        seen_article_ids.add(article_id)

    if has_cause_intent(original_query) or relation_subjects:
        subject_terms = relation_subjects or cause_subject_terms(str(original_query))
        has_clear_subject = 0 < len(subject_terms) <= CAUSE_SUBJECT_MAX_TERMS
        for article in scored_articles:
            adjustment = cause_adjustment(
                str(article.get("title", "")),
                str(article.get("summary", "")),
                subject_terms,
            )
            article["cause_adjustment"] = adjustment
            source_adjustment = 0.0
            if has_clear_subject:
                source_adjustment = source_tier_adjustment(str(article.get("original_url") or ""))
                # 매체 등급만으로 원인이나 대상의 관련성이 낮은 기사를 올리지 않는다.
                if adjustment <= 0:
                    source_adjustment = min(source_adjustment, 0.0)
            article["source_tier_adjustment"] = source_adjustment
            article["retrieval_score"] = round(
                article["retrieval_score"] + adjustment + source_adjustment, 4
            )

    scored_articles.sort(
        key=lambda article: (
            article.get(
                "retrieval_score",
                0,
            ),
            parse_published_at(
                article.get("published_at")
            ),
        ),
        reverse=True,
    )

    if companies:
        scored_articles = order_company_articles(scored_articles, companies)

    # 직접 근거 두 건까지 먼저 보여주고, 나머지는 기존 점수순을 유지한다.
    evidence = [
        article for article in scored_articles
        if article["article_id"] in priority_article_ids
    ][:min(2, top_k)]
    selected_ids = {article["article_id"] for article in evidence}
    remaining = [
        article for article in scored_articles
        if article["article_id"] not in selected_ids
    ]
    if relation_subjects and not evidence:
        remaining = rerank_relation_articles(remaining, str(original_query), relation_subjects)
    return (evidence + remaining)[:top_k]


def order_company_articles(
    articles: list[dict[str, Any]],
    companies: list[str],
) -> list[dict[str, Any]]:
    """종목명이 언급된 기사만 남기고, 제목 언급 → 본문 언급 순으로 정렬한다.

    같은 그룹 안에서는 기존 점수 순서를 유지한다. 종목이 여러 개면 종목마다
    가장 앞선 기사 한 건씩을 먼저 놓아, 한 종목 기사만으로 후보가 채워지지 않게 한다.
    """
    matched: list[dict[str, Any]] = []
    for article in articles:
        level, names = article_company_match(article, companies)
        if level:
            matched.append({**article, "company_match": level, "matched_companies": sorted(names)})
    matched.sort(key=lambda article: -article["company_match"])

    if len(companies) < 2:
        return matched
    leaders: list[dict[str, Any]] = []
    for name in companies:
        leader = next(
            (
                article for article in matched
                if name in article["matched_companies"] and all(article is not other for other in leaders)
            ),
            None,
        )
        if leader is not None:
            leaders.append(leader)
    return leaders + [article for article in matched if all(article is not leader for leader in leaders)]


def format_news_context(
    articles: list[dict[str, Any]],
) -> str:
    """검색된 뉴스 목록을 Gemini 프롬프트용 문자열로 변환한다."""
    if not articles:
        return "검색된 관련 뉴스가 없습니다."

    contexts: list[str] = []

    for index, article in enumerate(
        articles,
        start=1,
    ):
        title = article.get(
            "title",
            "제목 없음",
        )
        summary = article.get(
            "summary",
            "요약 없음",
        )
        published_at = article.get(
            "published_at",
            "날짜 없음",
        )
        category = article.get(
            "category",
            "미분류",
        )
        original_url = article.get(
            "original_url",
            "",
        )

        context = (
            f"[뉴스 {index}]\n"
            f"제목: {title}\n"
            f"발행일: {published_at}\n"
            f"카테고리: {category}\n"
            f"요약: {summary}\n"
            f"원문 URL: {original_url}"
        )

        contexts.append(context)

    return "\n\n".join(contexts)
