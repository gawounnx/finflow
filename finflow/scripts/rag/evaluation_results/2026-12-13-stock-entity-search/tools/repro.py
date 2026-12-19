"""종목 재현 문항을 고정 스냅샷·기준 시각에서 실제 파이프라인(스트리밍)으로 실행한다.

질문 분석은 매번 새로 호출한다(companies 필드와 응답 시간을 함께 보기 위해).
사용: PYTHONPATH=. python .../tools/repro.py <env> <chroma> <as_of> <repeats> <out>
"""
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dotenv import load_dotenv

env, chroma, as_of_text, repeats, out = sys.argv[1:6]
load_dotenv(env)
for key in ("FINFLOW_BUCKET", "CHROMA_SNAPSHOT_OBJECT"):
    os.environ.pop(key, None)
from src import news_retriever, rag, retriever  # noqa: E402

QUESTIONS = [
    "몇 달 동안 삼성중공업 주가가 하락한 이유는? 계속 보유해도 될까?",
    "최근 현대차 주가가 떨어진 이유는?",
    "최근 예시조선 주가가 하락한 이유는?",
]
as_of = datetime.fromisoformat(as_of_text)


class ReplayClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return as_of.astimezone(tz) if tz is not None else as_of.replace(tzinfo=None)


rows = json.loads(Path(out).read_text())["runs"] if Path(out).exists() else []
done = {(row["question"], row["attempt"]) for row in rows}
with TemporaryDirectory() as temp:
    copied = shutil.copytree(chroma, Path(temp) / "chroma")
    with patch.object(news_retriever, "CHROMA_PATH", copied), patch.object(retriever, "CHROMA_PATH", copied), \
         patch.object(news_retriever, "datetime", ReplayClock), \
         patch.dict(os.environ, {"NEWS_RETENTION_DAYS": str(news_retriever.DEFAULT_NEWS_RETENTION_DAYS)}):
        news_retriever.load_news_articles.cache_clear()
        for attempt in range(1, int(repeats) + 1):
            for question in QUESTIONS:
                if (question, attempt) in done:
                    continue
                result = rag.ask_finflow(question, on_answer_chunk=lambda piece: None)
                analysis = result["query_analysis"]
                rows.append({
                    "question": question,
                    "attempt": attempt,
                    "companies": analysis.get("companies"),
                    "news_query": analysis.get("news_query"),
                    "timings_ms": result["timings_ms"],
                    "answer": result["answer"],
                    "news_sources": result["news_sources"],
                })
                Path(out).write_text(json.dumps({"as_of": as_of_text, "runs": rows}, ensure_ascii=False, indent=1) + "\n")
                t = result["timings_ms"]
                print(attempt, question[:20], analysis.get("companies"), len(result["news_sources"]),
                      round(t.get("answer_first_chunk_at", 0) / 1000, 2), round(t["total"] / 1000, 2), flush=True)
