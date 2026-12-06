from datetime import datetime
from hashlib import file_digest
from inspect import signature
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src import news_retriever as nr

root = Path("scripts/rag/evaluation_results/2026-11-28/full-18-live-01")
baseline = json.loads((root / "live-raw.json").read_text())
meta = json.loads((root / "run-metadata.json").read_text())
audit = {r["id"]: r for r in json.loads((root / "request-audit.json").read_text())}
selected = [c for c in baseline["cases"] if c["case"]["category"] == "뉴스"]
if "--all" in sys.argv:
    selected = baseline["cases"]
prefixes = (
    "금통위, 기준금리 3.25%로 인상",
    "한은, 기준금리 3.25%로 인상",
    "한은, 기준금리 인상…보험업계",
    "원/달러 환율, 금통위 금리 인상에 1,340원선 아래로",
    "페트로달러서 칩달러",
    "전 세계 반도체 수출액, 처음으로 석유",
)
source = nr.CHROMA_PATH
for name, sha in meta["source_chroma_file_sha256"].items():
    with (source / name).open("rb") as file:
        assert file_digest(file, "sha256").hexdigest() == sha
output = []
with TemporaryDirectory(prefix="finflow-news-offline-") as temp:
    copy = shutil.copytree(source, Path(temp) / "chroma")
    with patch.object(nr, "CHROMA_PATH", copy):
        articles = nr.load_news_articles()
        targets = [a for a in articles if a["title"].startswith(prefixes)]
        original_vector = nr.search_vector_candidates
        original_keyword = nr.search_keyword_candidates
        for previous in selected:
            case = previous["case"]
            query = previous["result"]["query_analysis"]["news_query"]
            date = datetime.fromisoformat(audit[case["id"]]["started_at_kst"])
            class ReplayClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return date.astimezone(tz) if tz is not None else date.replace(tzinfo=None)

            capture = {}
            def capture_vector(*args, **kwargs):
                results = original_vector(*args, **kwargs)
                capture["vector"] = results
                return results
            def capture_keyword(*args, **kwargs):
                capture["keywords"] = kwargs.get("keywords")
                results = original_keyword(*args, **kwargs)
                capture["keyword"] = results
                return results

            with (
                patch.object(nr, "datetime", ReplayClock),
                patch.object(nr, "search_vector_candidates", capture_vector),
                patch.object(nr, "search_keyword_candidates", capture_keyword),
            ):
                extra = {"original_query": case["question"]} if "original_query" in signature(nr.search_financial_news).parameters else {}
                results = nr.search_financial_news(query, top_k=1000, **extra)
                keywords = capture["keywords"]
                days = nr.infer_search_days(query)
                all_keyword = original_keyword(articles, keywords, candidate_count=len(articles))
                observations = []
                for article in targets:
                    aid = str(article["article_id"])
                    vector = [{"rank": i, "similarity": c["vector_similarity"]} for i,c in enumerate(capture["vector"],1) if str(c["metadata"].get("article_id")) == aid]
                    keyword_rank = next((i for i,c in enumerate(all_keyword,1) if str(c["article"]["article_id"]) == aid),None)
                    included = next((i for i,c in enumerate(capture["keyword"],1) if str(c["article"]["article_id"]) == aid),None)
                    ranking = next((i for i,c in enumerate(results,1) if str(c["article_id"]) == aid),None)
                    observations.append({
                        "title": article["title"], "published_at": article["published_at"],
                        "article_id": aid, "vector_candidates": vector, "keyword_rank_all": keyword_rank,
                        "keyword_rank_in_pool": included, "keyword_score": nr.calculate_keyword_score(article,keywords),
                        "excluded_title": nr.is_excluded_article(article["title"]), "recency_score": nr.calculate_recency_score(article["published_at"],days),
                        "rank_after_filters": ranking, "score_after_filters": results[ranking-1]["retrieval_score"] if ranking else None,
                    })
            output.append({
                "id":case["id"],"question":case["question"],"news_query":query,
                "time":date.isoformat(),"keywords":keywords,"search_days":days,
                "candidate_counts":{"vector_chunks":len(capture["vector"]),"keyword_articles":len(capture["keyword"]),"after_filters":len(results)},
                "recorded_top5": previous["result"]["news_sources"],
                "replayed_top5":[{k:a.get(k) for k in ("article_id","title","published_at","original_url","retrieval_score","keyword_score","vector_similarity","summary")} for a in results[:5]],
                "targets":observations,
            })
Path(sys.argv[1]).write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n",encoding="utf-8")
