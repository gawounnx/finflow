"""Score a fixed Top-10 replay with an experimental local reranker."""

import argparse
import json
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path
from statistics import mean, quantiles
from time import perf_counter_ns

import numpy as np
from src.news_retriever import MODEL_NAME, cause_subject_terms, is_list_article
from src.static_embedding import load_static_embedding

SENTENCES = re.compile(r"[\n!?]+|(?<!\d)\.(?=\s|$)|\.(?=\s+[가-힣])")
CAUSAL_LINK = re.compile(
    r"때문|여파|영향을? (?:받|받아|주|끼치|미치)|에 따른|면서|에 따라|"
    r"으로 인해|에 힘입|을 초래|를 초래|을 유발|를 유발|"
    r"(?:압력|부담)을? (?:가했|높였|줄였)|을? 뒷받침|(?:원인|배경)(?:은|으로|이다)"
)

def article_passages(article):
    _, separator, body = article["summary"].partition("뉴스 내용:")
    if not separator:
        body = article["summary"]
    return [text.strip() for text in SENTENCES.split(body) if text.strip()]

def grade(question, articles, model):
    subjects = cause_subject_terms(question)
    if not subjects or len(subjects) > 2:
        return [0] * len(articles)
    by_article = [article_passages(a) for a in articles]
    all_text = [sentence for passages in by_article for sentence in passages]
    if not all_text:
        return [0] * len(articles)
    vectors = model.encode([question, *all_text])
    similarity = vectors[1:] @ vectors[0]
    offset = 0
    scores = []
    for article, passages in zip(articles, by_article, strict=True):
        strength = 0
        passage_scores = similarity[offset:offset + len(passages)]
        for sentence, closeness in zip(passages, passage_scores, strict=True):
            compact = re.sub(r"[\s·/-]", "", sentence)
            presence = [subject in compact for subject in subjects]
            if any(presence) or closeness >= 0.65:
                strength = max(strength, 1)
            # A strong grade requires a causal clause with both explicit subjects.
            if all(presence) and closeness >= 0.45 and CAUSAL_LINK.search(sentence):
                strength = 2
        offset += len(passages)
        scores.append(0 if is_list_article(article["title"], article["summary"]) else strength)
    return scores

def rerank(question, articles, model):
    scores = grade(question, articles, model)
    order = sorted(range(len(articles)), key=lambda i: scores[i] == 2, reverse=True)
    return scores, order

def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ranking", type=Path, help="Top-10 JSON from cause_eval retrieve")
    args = parser.parse_args()
    cases = json.loads(args.ranking.read_text(encoding="utf-8"))["cases"]
    if not cases or any(len(case["news_sources"]) != 10 for case in cases):
        parser.error("Each case must have exactly 10 retrieved articles")
    start = perf_counter_ns()
    with redirect_stdout(sys.stderr):
        model = load_static_embedding(MODEL_NAME)
    init = (perf_counter_ns() - start) / 1e6
    rerank(cases[0]["question"], cases[0]["news_sources"], model)
    timings = []
    for _ in range(30):
        for case in cases:
            start = perf_counter_ns()
            rerank(case["question"], case["news_sources"], model)
            timings.append((perf_counter_ns() - start) / 1e6)
    result = {}
    for case in cases:
        scores, order = rerank(case["question"], case["news_sources"], model)
        result[case["id"]] = {"scores": scores, "rank_order": [i + 1 for i in order]}
    timing = {
        "model_init_ms": round(init, 3),
        "samples": len(timings),
        "mean_ms": round(mean(timings), 3),
        "p95_ms": round(quantiles(timings, n=20, method="inclusive")[18], 3),
    }
    print(json.dumps({"model": MODEL_NAME, "timing": timing, "cases": result}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    run()
