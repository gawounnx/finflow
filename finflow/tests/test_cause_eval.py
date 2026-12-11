"""시장 원인 질문 근거 평가 도구(scripts/rag/cause_eval.py) 테스트(#86)."""

from __future__ import annotations

from scripts.rag.cause_eval import DEFAULT_CASES, domain_of, score, template_duplicates, template_key
from scripts.rag.evaluate import load_cases


def ranking(case_id: str, urls: list[str], titles: list[str] | None = None) -> dict:
    titles = titles or [f"기사 {i}" for i in range(len(urls))]
    return {"top_k": 5, "cases": [{
        "id": case_id, "question": "질문",
        "news_sources": [
            {"rank": i, "title": t, "original_url": u, "domain": domain_of(u)}
            for i, (u, t) in enumerate(zip(urls, titles, strict=True), start=1)
        ],
    }]}


def test_market_cause_cases_load_and_include_the_representative_question():
    cases = load_cases(DEFAULT_CASES)

    assert cases[0]["question"] == "이번 주 코스피 변동 원인"
    assert {c["category"] for c in cases} == {"시장 원인"}
    assert 5 <= len(cases) <= 12
    assert len({c["id"] for c in cases}) == len(cases)


def test_numbers_only_template_titles_share_a_key():
    a = "[마감시황] 12월 5일 기관 순매수 상위 종목 1위 삼성전자 3,210억"
    b = "[마감시황] 12월 6일 기관 순매수 상위 종목 1위 삼성전자 1,050억"

    assert template_key(a) == template_key(b)
    assert template_duplicates([a, b, "코스피, 외국인 매도에 하락"]) == 1


def test_domain_drops_www_and_mobile_prefix():
    assert domain_of("https://www.edaily.co.kr/news/1") == "edaily.co.kr"
    assert domain_of("https://m.sedaily.com/a") == "sedaily.com"


def test_labels_are_per_question_and_metrics_use_top3():
    urls = [f"https://n.example/{i}" for i in range(5)]
    labels = {"labels": {"q": {
        urls[0]: {"label": "무관"}, urls[1]: {"label": "원인 설명"}, urls[2]: {"label": "사실만"},
        urls[3]: {"label": "원인 설명"}, urls[4]: {"label": "무관"},
    }, "other": {urls[0]: {"label": "원인 설명"}}}}

    result = score(ranking("q", urls), labels)

    case = result["cases"][0]
    assert result["complete"] is True
    assert case["hit_at_3"] is True
    assert case["reciprocal_rank_at_3"] == 0.5
    assert result["overall"]["mrr_at_3"] == 0.5
    assert abs(case["cause_ratio_top3"] - 1 / 3) < 1e-9
    assert case["cause_ratio_top5"] == 0.4
    assert case["labels"][0]["label"] == "무관"      # 다른 질문의 라벨을 쓰지 않는다.


def test_unlabeled_articles_are_reported_not_counted_as_cause():
    urls = ["https://n.example/new"]

    result = score(ranking("q", urls), {"labels": {"q": {}}})

    assert result["complete"] is False
    assert result["unlabeled"][0]["original_url"] == urls[0]
    assert result["cases"][0]["hit_at_3"] is False
    assert result["overall"]["mrr_at_3"] == 0.0
