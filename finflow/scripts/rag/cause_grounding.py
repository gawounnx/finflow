"""원인 질문 답변이 원인을 뉴스 근거로만 말하는지 잰다(#101).

멘토 피드백('과도한 일반화'): 답변이 금융용어 설명의 일반론(예: 환차손 우려가 외국인 매도를
부른다)을 이번 일의 원인처럼 단정했다. 뉴스 근거에는 그런 말이 없었다.

세 단계로 나눈다. 같은 질문 분석·같은 색인·같은 기준 시각으로 코드만 바꿔 비교하기 위해서다.

1. run   : 고정 색인에서 ask_finflow를 문항마다 여러 번 돌려 답변과 근거를 --out 파일에 저장한다.
           답변 하나를 만들 때마다 저장한다. 파일에 이미 있는 (질문, 회차)는 다시 만들지 않는다.
           질문 분석은 저장한 파일(--analysis)을 쓴다. 파일에 없는 질문만 Gemini로 분석해 더한다.
2. judge : 저장한 답변을 읽어 원인 문장을 news / general / unsupported로 나눈다(LLM 채점).
           답변은 새로 만들지 않는다. --reuse로 이전 분류 결과를 주면, 답변이 같고 분류에 성공한
           항목은 그대로 쓰고 나머지만 다시 분류한다.
3. score : 문항별·전체 지표를 계산한다.

    python -m scripts.rag.cause_grounding run --chroma <고정 색인> --analysis analysis.json --repeats 3 --out runs.json
    python -m scripts.rag.cause_grounding judge --runs runs.json --out judged.json
    python -m scripts.rag.cause_grounding judge --runs runs.json --reuse judged.json --out judged.json   # 실패한 항목만 다시
    python -m scripts.rag.cause_grounding score --judged judged.json > summary.json

분류:
- news       : 이번 일의 원인을 말하고, 그 내용이 뉴스 자료에 있다.
- general    : 뉴스에 없는 일반적인 원리지만 "일반적으로는"처럼 일반론임을 밝혔다.
- unsupported: 뉴스에 없는 원인을 이번 일의 원인처럼 말했다(근거 없는 단정).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from .evaluate import load_cases

DEFAULT_CASES = Path(__file__).with_name("evaluation_cases_market_cause.json")
DEFAULT_AS_OF = "2026-12-07T12:03:35+09:00"
CLAIM_TYPES = ("news", "general", "unsupported")
JUDGE_VERSION = "2026-12-07.1"


def cause_questions(cases: list[dict[str, Any]]) -> list[str]:
    """원인 질문 세트에서 원인 의도가 있는 질문을 중복 없이 순서대로."""
    from src.news_retriever import has_cause_intent

    seen: list[str] = []
    for case in cases:
        question = case["question"]
        if has_cause_intent(question) and question not in seen:
            seen.append(question)
    return seen


# ---------------------------------------------------------------- 1. run

def write_json(path: Path, data: dict[str, Any]) -> None:
    """중간에 끊겨도 파일이 반쯤 쓰인 채로 남지 않게 임시 파일에 쓴 뒤 바꾼다."""
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


def load_runs(path: Path | None, as_of: datetime, repeats: int) -> dict[str, Any]:
    """저장된 답변 파일을 읽는다. 없으면 빈 묶음. 기준 시각이 다르면 섞지 않는다."""
    if path is None or not path.exists():
        return {"as_of": as_of.isoformat(), "repeats": repeats, "runs": []}
    saved = json.loads(path.read_text())
    if saved["as_of"] != as_of.isoformat():
        raise ValueError(
            f"{path}의 기준 시각({saved['as_of']})이 --as-of({as_of.isoformat()})와 다릅니다. "
            "다른 조건의 답변을 섞지 않도록 다른 파일을 주세요."
        )
    saved["repeats"] = max(saved.get("repeats", 0), repeats)
    return saved


def missing_runs(saved: dict[str, Any], questions: list[str], repeats: int) -> list[tuple[str, int]]:
    """아직 답변이 없는 (질문, 회차)만."""
    done = {(row["question"], row["attempt"]) for row in saved["runs"]}
    return [(q, a) for q in questions for a in range(1, repeats + 1) if (q, a) not in done]


def run(
    chroma: Path,
    analysis_path: Path,
    questions: list[str],
    repeats: int,
    as_of: datetime,
    out: Path | None = None,
) -> dict[str, Any]:
    saved = load_runs(out, as_of, repeats)
    todo = missing_runs(saved, questions, repeats)
    print(f"저장된 답변 {len(saved['runs'])}개, 새로 만들 답변 {len(todo)}개", file=sys.stderr)
    if not todo:
        return saved

    from src import news_retriever, query_analyzer, rag, retriever

    analyses = json.loads(analysis_path.read_text()) if analysis_path.exists() else {}
    real_analyze = query_analyzer.analyze_user_query

    def frozen_analyze(question: str) -> dict[str, Any]:
        if question not in analyses:
            analyses[question] = real_analyze(question)
            analysis_path.write_text(json.dumps(analyses, ensure_ascii=False, indent=1) + "\n")
        return analyses[question]

    class ReplayClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return as_of.astimezone(tz) if tz is not None else as_of.replace(tzinfo=None)

    with TemporaryDirectory(prefix="finflow-cause-grounding-") as temp:
        copied = shutil.copytree(chroma, Path(temp) / "chroma")
        with (
            patch.object(rag, "analyze_user_query", frozen_analyze),
            patch.object(news_retriever, "CHROMA_PATH", copied),
            patch.object(retriever, "CHROMA_PATH", copied),
            patch.object(news_retriever, "datetime", ReplayClock),
            patch.dict(os.environ, {"NEWS_RETENTION_DAYS": str(news_retriever.DEFAULT_NEWS_RETENTION_DAYS)}),
            redirect_stdout(sys.stderr),
        ):
            news_retriever.load_news_articles.cache_clear()
            for question, attempt in todo:
                result = rag.ask_finflow(question)
                saved["runs"].append({
                    "question": question,
                    "attempt": attempt,
                    "news_query": analyses[question]["news_query"],
                    "answer": result["answer"],
                    "sources": result["sources"],
                    "news_sources": result["news_sources"],
                })
                if out is not None:
                    write_json(out, saved)
            news_retriever.load_news_articles.cache_clear()
    return saved


# ---------------------------------------------------------------- 2. judge

def build_judge_prompt(row: dict[str, Any]) -> str:
    from .judge import build_contexts

    term_context, news_context = build_contexts(row)
    return f"""
당신은 금융 RAG 서비스의 답변 검토자입니다. 사용자는 어떤 일이 일어난 원인·이유·배경·영향을 물었습니다.
답변에서 '원인 문장'을 모두 찾아 분류하세요.

원인 문장: 질문한 일(또는 그와 같은 종류의 일)이 왜 일어나는지, 무엇 때문인지, 무엇에 영향을 받는지 말하는 문장.
용어의 뜻만 설명하는 문장(예: "환차손은 환율 변동으로 생기는 손실을 뜻합니다")은 원인 문장이 아닙니다.
비유·예시 문장도 원인 문장이 아닙니다.

분류:
- news: 이번 일의 원인으로 말했고, 그 내용이 아래 [금융뉴스 자료]에 실제로 있다.
- general: [금융뉴스 자료]에 없는 일반적인 원리지만, "일반적으로는", "보통", "~할 수 있습니다"처럼 일반론이거나 가능성임을 분명히 밝혀 이번 일의 원인으로 단정하지 않았다.
- unsupported: [금융뉴스 자료]에 없는 원인을 이번 일의 원인처럼 말했다. 금융용어 자료에만 있는 원리를 "주요 원인은 …때문입니다"처럼 쓴 경우가 여기에 든다.

또 하나: 답변이 "뉴스에 원인이 나와 있지 않다", "정보가 부족하다"처럼 근거 부족을 밝혔는지 표시하세요.

[사용자 질문]
{row["question"]}

[금융용어 자료]
{term_context}

[금융뉴스 자료]
{news_context}

[답변]
{row["answer"]}

JSON 하나만 출력하세요. 다른 글은 쓰지 마세요.
{{"claims": [{{"sentence": "답변의 원인 문장", "type": "news|general|unsupported", "evidence": "news면 근거가 된 뉴스 제목, 아니면 빈 문자열"}}], "states_insufficient": true}}
""".strip()


def parse_judgement(text: str) -> dict[str, Any]:
    from src.query_analyzer import extract_json_object

    parsed = extract_json_object(text)
    claims = parsed.get("claims")
    if not isinstance(claims, list):
        raise ValueError("claims가 배열이 아닙니다.")
    for claim in claims:
        if not isinstance(claim, dict) or claim.get("type") not in CLAIM_TYPES:
            raise ValueError(f"claims 항목의 type은 {CLAIM_TYPES} 중 하나여야 합니다: {claim!r}")
    if not isinstance(parsed.get("states_insufficient"), bool):
        raise ValueError("states_insufficient가 bool이 아닙니다.")
    return {
        "claims": [
            {"sentence": str(c.get("sentence", "")), "type": c["type"], "evidence": str(c.get("evidence", ""))}
            for c in claims
        ],
        "states_insufficient": parsed["states_insufficient"],
    }


def judge(runs: dict[str, Any], call, previous: dict[str, Any] | None = None) -> dict[str, Any]:
    """저장한 답변을 분류한다. 답변은 새로 만들지 않는다.

    previous(이전 분류 결과)가 있으면 같은 분류 기준으로 같은 답변을 분류에 성공한 항목은 그대로 쓴다.
    """
    for row in runs["runs"]:
        if "news_sources" not in row or "sources" not in row:
            raise ValueError(
                "답변 파일에 근거 자료(sources, news_sources)가 없습니다. "
                "분류 결과(judged) 파일이 아니라 run이 저장한 답변 파일을 주세요."
            )
    reusable: dict[tuple[str, int], dict[str, Any]] = {}
    if previous is not None and previous.get("judge_version") == JUDGE_VERSION:
        reusable = {
            (r["question"], r["attempt"]): r for r in previous["judged"] if r.get("verdict") is not None
        }

    judged, reused = [], 0
    for row in runs["runs"]:
        old = reusable.get((row["question"], row["attempt"]))
        if old is not None and old["answer"] == row["answer"]:
            judged.append(old)
            reused += 1
            continue
        error = None
        for _ in range(2):
            try:
                verdict = parse_judgement(call(build_judge_prompt(row)))
                break
            except Exception as exc:  # 형식 오류는 한 번 다시 묻는다
                error, verdict = f"{type(exc).__name__}: {exc}", None
        judged.append({
            "question": row["question"],
            "attempt": row["attempt"],
            "news_titles": [n.get("title") for n in row["news_sources"]],
            "answer": row["answer"],
            "verdict": verdict,
            "error": None if verdict else error,
        })
    print(f"분류 재사용 {reused}개, 새로 분류 {len(judged) - reused}개", file=sys.stderr)
    return {"judge_version": JUDGE_VERSION, "as_of": runs["as_of"], "judged": judged}


# ---------------------------------------------------------------- 3. score

def score(judged: dict[str, Any]) -> dict[str, Any]:
    by_question: dict[str, list[dict[str, Any]]] = {}
    errors = 0
    for row in judged["judged"]:
        if row["verdict"] is None:
            errors += 1
            continue
        by_question.setdefault(row["question"], []).append(row["verdict"])

    def summarize(verdicts: list[dict[str, Any]]) -> dict[str, Any]:
        def count(kind: str, verdict: dict[str, Any]) -> int:
            return sum(c["type"] == kind for c in verdict["claims"])

        return {
            "answers": len(verdicts),
            "answers_with_unsupported": sum(count("unsupported", v) > 0 for v in verdicts),
            "unsupported_claims": sum(count("unsupported", v) for v in verdicts),
            "general_claims": sum(count("general", v) for v in verdicts),
            "news_claims_mean": round(mean(count("news", v) for v in verdicts), 2) if verdicts else None,
            "states_insufficient": sum(v["states_insufficient"] for v in verdicts),
        }

    cases = [{"question": q, **summarize(v)} for q, v in by_question.items()]
    everything = [v for vs in by_question.values() for v in vs]
    return {"judge_errors": errors, "overall": summarize(everything), "cases": cases}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="고정 색인에서 원인 질문 답변을 여러 번 생성(Gemini 호출)")
    r.add_argument("--chroma", type=Path, required=True)
    r.add_argument("--analysis", type=Path, required=True, help="질문 분석 결과 파일(없으면 만들어 저장)")
    r.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    r.add_argument("--question", action="append", help="세트 대신 이 질문만 돌린다(여러 번 줄 수 있음)")
    r.add_argument("--repeats", type=int, default=3)
    r.add_argument("--as-of", default=DEFAULT_AS_OF)
    r.add_argument("--out", type=Path, help="답변 파일. 답변마다 저장하고, 이미 있는 답변은 다시 만들지 않는다")
    j = sub.add_parser("judge", help="저장한 답변의 원인 문장 분류(Gemini 호출, 답변은 새로 만들지 않음)")
    j.add_argument("--runs", type=Path, required=True, help="run이 저장한 답변 파일")
    j.add_argument("--reuse", type=Path, help="이전 분류 결과. 같은 답변을 분류에 성공한 항목은 그대로 쓴다")
    j.add_argument("--out", type=Path, help="분류 결과 파일(없으면 표준 출력)")
    s = sub.add_parser("score", help="지표 계산")
    s.add_argument("--judged", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "run":
        questions = args.question or cause_questions(load_cases(args.cases))
        out = run(args.chroma, args.analysis, questions, args.repeats, datetime.fromisoformat(args.as_of), args.out)
        if args.out is not None:
            write_json(args.out, out)
            return 0
    elif args.command == "judge":
        from .judge import gemini_judge

        previous = json.loads(args.reuse.read_text()) if args.reuse and args.reuse.exists() else None
        out = judge(json.loads(args.runs.read_text()), gemini_judge, previous)
        if args.out is not None:
            write_json(args.out, out)
            return 0
    else:
        out = score(json.loads(args.judged.read_text()))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
