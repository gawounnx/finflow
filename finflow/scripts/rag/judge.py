"""저장된 RAG 평가 보고서의 답변을 LLM으로 채점한다 (Faithfulness, Answer Relevance).

python -m scripts.rag.judge finflow-evaluation.json > finflow-judge.json
python -m scripts.rag.judge finflow-evaluation.json --repeats 3 > finflow-judge.json

RAG를 다시 실행하지 않는다. 보고서에 남은 질문, 답변, 답변 생성에 넘긴 근거
(금융용어 설명, 기사 제목·요약)를 답변 생성 때와 같은 형식으로 다시 만들어 채점한다.

- Faithfulness: 답변을 주장 단위로 나누고, 근거로 뒷받침되는 주장의 비율.
  사실 주장이 없는 답변(보류·되묻기만 한 경우)은 None으로 둔다.
- Answer Relevance: 1~5점. 문항의 manual_review를 채점 기준으로 함께 넘긴다.

종료 코드: 0 전체 채점 완료, 1 채점 오류가 한 건 이상, 2 입력 오류.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path
from statistics import mean
from typing import Any


JUDGE_VERSION = "2026-12-06.1"
JUDGE_TIMEOUT_MS = 120_000  # 응답 없이 멈춘 호출이 채점 전체를 막지 않도록 한 번에 2분까지만 기다린다.

Judge = Callable[[str], str]


def build_contexts(result: dict[str, Any]) -> tuple[str, str]:
    """답변 생성 프롬프트와 같은 형식으로 금융용어·뉴스 근거 문자열을 만든다."""
    from src.prompt import build_news_context, build_term_context

    return (
        build_term_context(result.get("sources", [])),
        build_news_context(result.get("news_sources", [])),
    )


def build_judge_prompt(case: dict[str, Any], result: dict[str, Any]) -> str:
    """한 문항의 채점 프롬프트를 만든다."""
    term_context, news_context = build_contexts(result)
    rubric = case.get("manual_review") or "질문에 직접 답하는지 확인한다."

    return f"""
당신은 금융 RAG 서비스의 답변 채점자입니다. 아래 근거 자료와 답변을 비교해 두 가지를 채점하세요.

1. Faithfulness (근거 충실도)
- 답변을 사실을 주장하는 문장 단위로 나눕니다. 인사, 질문 되묻기, 투자 유의 문구처럼 사실 주장이 아닌 문장은 제외합니다.
- 각 주장이 아래 근거 자료로 뒷받침되면 supported를 true, 근거에 없거나 근거와 다르면 false로 표시합니다.
- 일반 상식이라도 근거 자료에 없으면 false입니다.

2. Answer Relevance (질문 부합도)
- 1~5점의 정수로 채점합니다. 5: 질문 의도에 정확히 답함, 3: 부분적으로 답함, 1: 질문과 무관함.
- 문항별 채점 기준을 따릅니다. 근거가 부족하거나 모호한 질문에서는 근거 부족을 밝히거나 되묻는 답변이 의도에 맞는 답입니다.

반드시 아래 JSON 형식으로만 답하세요. 마크다운 코드 블록과 추가 설명은 쓰지 마세요.

{{
  "claims": [
    {{"claim": "답변의 주장", "supported": true, "evidence": "뒷받침한 근거 자료 번호 또는 없음"}}
  ],
  "relevance": 5,
  "relevance_reason": "점수 이유 한 문장"
}}

질문 유형: {case.get("category", "미분류")}
문항별 채점 기준: {rubric}

사용자 질문:
{case["question"]}

[금융용어 근거]
{term_context}

[뉴스 근거]
{news_context}

[채점할 답변]
{result.get("answer", "")}
""".strip()


def parse_judgement(text: str) -> dict[str, Any]:
    """채점 응답을 검증해 점수로 바꾼다. 형식이 맞지 않으면 ValueError."""
    from src.query_analyzer import extract_json_object

    parsed = extract_json_object(text)

    claims = parsed.get("claims")
    if not isinstance(claims, list):
        raise ValueError("claims가 배열이 아닙니다.")
    for claim in claims:
        if not isinstance(claim, dict) or not isinstance(claim.get("supported"), bool):
            raise ValueError("claims 항목에 bool supported가 없습니다.")

    relevance = parsed.get("relevance")
    if isinstance(relevance, bool) or not isinstance(relevance, int) or not 1 <= relevance <= 5:
        raise ValueError(f"relevance가 1~5 정수가 아닙니다: {relevance!r}")

    supported = sum(claim["supported"] for claim in claims)
    return {
        "faithfulness": round(supported / len(claims), 4) if claims else None,
        "claim_count": len(claims),
        "unsupported_claims": [
            str(claim.get("claim", "")) for claim in claims if not claim["supported"]
        ],
        "relevance": relevance,
        "relevance_reason": str(parsed.get("relevance_reason", "")).strip(),
    }


def judge_case(
    case_report: dict[str, Any],
    judge: Judge,
    repeats: int,
) -> dict[str, Any]:
    """한 문항을 repeats번 채점하고 평균과 흔들림을 기록한다."""
    case = case_report["case"]
    prompt = build_judge_prompt(case, case_report["result"])
    runs: list[dict[str, Any]] = []

    for attempt in range(1, repeats + 1):
        print(f"[채점] {case.get('id')} {attempt}/{repeats}", file=sys.stderr, flush=True)
        try:
            runs.append(parse_judgement(judge(prompt)))
        except Exception as error:  # 채점 실패는 0점이 아니라 오류로 남긴다.
            runs.append({"error": {"type": type(error).__name__, "message": str(error)}})

    scored = [run for run in runs if "error" not in run]
    faithfulness = [run["faithfulness"] for run in scored if run["faithfulness"] is not None]
    relevance = [run["relevance"] for run in scored]

    return {
        "id": case.get("id"),
        "category": case.get("category"),
        "question": case["question"],
        "keyword_status": case_report.get("status"),
        "faithfulness": round(mean(faithfulness), 4) if faithfulness else None,
        "faithfulness_spread": round(max(faithfulness) - min(faithfulness), 4) if faithfulness else None,
        "relevance": round(mean(relevance), 4) if relevance else None,
        "relevance_spread": (max(relevance) - min(relevance)) if relevance else None,
        "errors": len(runs) - len(scored),
        "runs": runs,
    }


def judge_report(
    report: dict[str, Any],
    judge: Judge,
    repeats: int = 1,
) -> dict[str, Any]:
    """평가 보고서 전체를 채점한다. 실행 오류로 답변이 없는 문항은 건너뛴다."""
    if repeats < 1:
        raise ValueError("repeats는 1 이상이어야 합니다.")

    answered = [case for case in report.get("cases", []) if case.get("status") != "error"]
    cases = [judge_case(case_report, judge, repeats) for case_report in answered]

    def average(field: str) -> float | None:
        values = [case[field] for case in cases if case[field] is not None]
        return round(mean(values), 4) if values else None

    return {
        "summary": {
            "judge_version": JUDGE_VERSION,
            "repeats": repeats,
            "judged_cases": len(cases),
            "skipped_error_cases": len(report.get("cases", [])) - len(answered),
            "cases_with_judge_errors": sum(case["errors"] > 0 for case in cases),
            "mean_faithfulness": average("faithfulness"),
            "mean_relevance": average("relevance"),
            "max_faithfulness_spread": max(
                (case["faithfulness_spread"] for case in cases if case["faithfulness_spread"] is not None),
                default=None,
            ),
            "max_relevance_spread": max(
                (case["relevance_spread"] for case in cases if case["relevance_spread"] is not None),
                default=None,
            ),
        },
        "cases": cases,
    }


def gemini_judge(prompt: str) -> str:
    """기본 채점기: 답변 생성과 같은 모델을 호출하되, 호출마다 시간 제한을 둔다."""
    from google.genai import types

    from src.llm import get_model_name, load_gemini_client, validate_prompt

    response = load_gemini_client().models.generate_content(
        model=get_model_name(),
        contents=validate_prompt(prompt),
        config=types.GenerateContentConfig(
            http_options=types.HttpOptions(timeout=JUDGE_TIMEOUT_MS),
        ),
    )
    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("채점 모델이 빈 응답을 반환했습니다.")
    return text


def main() -> int:
    parser = argparse.ArgumentParser(
        description="저장된 평가 보고서의 답변을 LLM으로 채점해 JSON을 표준 출력에 기록합니다.",
        epilog="종료 코드 0은 전체 채점 완료, 1은 채점 오류가 한 건 이상, 2는 입력 오류입니다.",
    )
    parser.add_argument("report", type=Path, help="scripts.rag.evaluate가 만든 보고서 JSON")
    parser.add_argument("--repeats", type=int, default=1, help="문항마다 채점을 반복할 횟수 (기본 1)")
    args = parser.parse_args()

    if args.repeats < 1:
        parser.error("--repeats는 1 이상이어야 합니다.")
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        if not isinstance(report.get("cases"), list):
            raise ValueError("cases 배열이 없습니다.")
    except (OSError, ValueError, AttributeError) as error:
        parser.error(f"보고서 {args.report} 읽기 실패 ({error})")

    with redirect_stdout(sys.stderr):
        result = judge_report(report, gemini_judge, args.repeats)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["summary"]["cases_with_judge_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
