"""Holdout 6건 검색 순위: replay(저장된 news_query) 또는 analyze(새 질문 분석).

#126 두 번째 PR: 파이프라인과 같이 verify_companies로 종목명을 확인해 search_financial_news에 넘긴다.
"""
import json, os, shutil, sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from dotenv import load_dotenv

env, chroma, base, labels_path, mode, level, repeats, out = sys.argv[1:9]
load_dotenv(env)
for key in ("FINFLOW_BUCKET", "CHROMA_SNAPSHOT_OBJECT"):
    os.environ.pop(key, None)
from src import llm, news_retriever, query_analyzer, retriever
from src.news_retriever import has_recency_intent, search_financial_news
from src.stock_entities import verify_companies

base = Path(base)
queries = json.loads((base/"holdout_queries.json").read_text())
as_of = datetime.fromisoformat(queries["as_of"])
cases = [c for c in queries["cases"] if c["corpus_status"] == "has_evidence"]
labels = json.loads(Path(labels_path).read_text())
fixed = {r["id"]: [a["article_id"] for a in r["articles"]] for r in json.loads((base/"holdout_ranking_fixed.json").read_text())["results"]}
llm.QUERY_ANALYSIS_THINKING_LEVEL = None if level == "default" else level

class ReplayClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return as_of.astimezone(tz) if tz is not None else as_of.replace(tzinfo=None)

rows = []
with TemporaryDirectory() as temp:
    copied = shutil.copytree(chroma, Path(temp)/"chroma")
    with patch.object(news_retriever, "CHROMA_PATH", copied), patch.object(retriever, "CHROMA_PATH", copied), \
         patch.object(news_retriever, "datetime", ReplayClock), \
         patch.dict(os.environ, {"NEWS_RETENTION_DAYS": str(news_retriever.DEFAULT_NEWS_RETENTION_DAYS)}):
        news_retriever.load_news_articles.cache_clear()
        for rep in range(1, int(repeats)+1):
            for case in cases:
                q = case["question"]
                if mode == "replay":
                    analysis = case["analysis"]
                else:
                    analysis = query_analyzer.analyze_user_query(q)
                nq = analysis["news_query"]
                companies = verify_companies(q, analysis.get("companies") or [])
                res = search_financial_news(query=nq, top_k=5, original_query=q, companies=companies,
                                            prefer_recent=has_recency_intent(q) or has_recency_intent(nq))
                ids = [r.get("article_id") or r.get("metadata",{}).get("article_id") for r in res]
                titles = [r.get("title") or r.get("metadata",{}).get("title") for r in res]
                top3 = [labels.get(f"{case['id']}|{i}", {}).get("label", "?") for i in ids[:3]]
                mrr = next((1/(k+1) for k,l in enumerate(top3) if l=="O"), 0.0)
                rows.append({"repeat":rep,"id":case["id"],"question":q,"used_fallback":analysis.get("used_fallback"),
                             "news_query":nq,"companies":companies,"same_query_as_saved":nq==case["news_query"],
                             "ids":ids,"titles":titles,"top3":top3,"hit3":int("O" in top3),"mrr3":mrr,
                             "matches_fixed_top5":ids==fixed[case["id"]][:5]})
                print(rep, case["id"], top3, round(mrr,3), "fallback" if analysis.get("used_fallback") else "", flush=True)
Path(out).write_text(json.dumps({"mode":mode,"level":level,"as_of":queries["as_of"],"rows":rows},ensure_ascii=False,indent=1))
unknown = sum(r["top3"].count("?") for r in rows)
for rep in range(1,int(repeats)+1):
    rr=[r for r in rows if r["repeat"]==rep]
    print(f"SUMMARY rep{rep} Hit@3 {sum(r['hit3'] for r in rr)}/{len(rr)} MRR@3 {sum(r['mrr3'] for r in rr)/len(rr):.3f} unlabeled {sum(r['top3'].count('?') for r in rr)} matches_fixed {sum(r['matches_fixed_top5'] for r in rr)}/{len(rr)}")
