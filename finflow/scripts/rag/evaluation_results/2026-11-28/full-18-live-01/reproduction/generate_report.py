from collections import Counter
from datetime import datetime
import json
from pathlib import Path
from statistics import median
import sys
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


directory = Path(sys.argv[1])
review_path = Path(sys.argv[2])


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


report = read(directory / "live-raw.json")
metadata = read(directory / "run-metadata.json")
audit = read(directory / "request-audit.json")
reviews = read(review_path)
cases = report["cases"]
assert len(cases) == len(audit) == 18
assert [case["case"]["id"] for case in cases] == [entry["id"] for entry in audit]
assert set(reviews) <= {case["case"]["id"] for case in cases}


def stats(items):
    statuses = Counter(item["status"] for item in items)
    returned = [item["result"] for item in items if "result" in item]
    times = [item["latency_ms"] for item in items]
    return {
        "total": len(items),
        "passed": statuses["passed"],
        "failed": statuses["failed"],
        "errors": statuses["error"],
        "query_analysis_fallbacks": sum(result["query_analysis"]["used_fallback"] for result in returned),
        "rerank_fallbacks": sum(result["rerank_info"]["used_fallback"] for result in returned),
        "latency_ms": {"median": round(median(times), 2), "min": min(times), "max": max(times)},
    }


labels = ["정의", "비교", "뉴스", "모호한 질문", "근거 부족"]
new_cases = [item for item in cases if item["case"]["origin"] == "new"]
prior_cases = [item for item in cases if item["case"]["origin"] != "new"]
by_category = {label: stats([item for item in cases if item["case"]["category"] == label]) for label in labels}
new_by_category = {label: stats([item for item in new_cases if item["case"]["category"] == label]) for label in labels}
summary = {
    "overall": stats(cases), "new": stats(new_cases), "existing": stats(prior_cases),
    "by_category": by_category, "new_by_category": new_by_category,
    "errors": [{"id": item["case"]["id"], **item["error"]} for item in cases if item["status"] == "error"],
    "fallback_cases": {
        "query_analysis": [item["case"]["id"] for item in cases if item.get("result", {}).get("query_analysis", {}).get("used_fallback")],
        "rerank": [item["case"]["id"] for item in cases if item.get("result", {}).get("rerank_info", {}).get("used_fallback")],
    },
}
assert len(new_cases) == 11
assert all(summary["overall"][name] == report["summary"][name] for name in ("total", "passed", "failed", "errors", "query_analysis_fallbacks", "rerank_fallbacks"))


def seconds(value):
    return f"{value / 1000:.2f}초"


def cell(value):
    return value.replace("|", "\\|").replace("\n", " ")


def stats_row(name, data):
    latency = data["latency_ms"]
    return (
        f"| {name} | {data['total']} | {data['passed']} | {data['failed']} | {data['errors']} | "
        f"{data['query_analysis_fallbacks']} / {data['rerank_fallbacks']} | {seconds(latency['median'])} | "
        f"{seconds(latency['min'])}–{seconds(latency['max'])} |"
    )


def full_quote(lines, item):
    lines.extend(f"> {line.rstrip()}" if line.strip() else ">" for line in item.splitlines())


def display_url(url):
    if url and urlsplit(url).scheme in {"http", "https"}:
        return f" [원문](<{url}>)"
    return ""


def date(value):
    try:
        return datetime.fromisoformat(value).astimezone(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M KST")
    except (TypeError, ValueError):
        return "발행 시각 미확인"


versions = metadata["gemini_response_model_versions"]
models = ", ".join(f"`{value}`" for value in versions) or "응답에 표시된 버전 없음"
overall = summary["overall"]
new = summary["new"]
headers = [
    "| 범위 | 문항 | 통과 | 기준 미충족 | 오류 | 대체 동작 분석 / 재정렬 | 맥 실측 중앙값 | 맥 실측 범위 |",
    "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
]
labels_by_status = {"passed": "통과", "failed": "기준 미충족", "error": "실행 오류"}
lines = [
    "# FinFlow 18문항 실제 Gemini 평가",
    "",
    f"18문항을 각 한 번 실행했다. 자동 기준 통과 {overall['passed']}건, 미충족 {overall['failed']}건, 실행 오류 {overall['errors']}건이다. "
    f"신규 11문항에서 통과 {new['passed']}건, 미충족 {new['failed']}건, 오류 {new['errors']}건을 기록했다. "
    "자동 판정은 저장된 용어·답변 표현·뉴스 주제 조건의 충족 여부다. [CLI JSON 원본](live-raw.json) · [집계 JSON](summary.json)",
    "",
    "## 실행 환경",
    "",
    f"- 실행 시각 {metadata['started_at_kst']} ~ {metadata['ended_at_kst']}. 환경 `{metadata['host']}`, Python `{metadata['python']}`.",
    f"- 소스 `{metadata['git_branch']}` / `{metadata['git_commit']}`와 당시 작업트리 파일을 복제해 고정했다. "
    "거리 보정은 운영에 이미 있던 수정을 오래된 로컬 작업트리에 반영한 것이다. [기존 변경 기록](../expanded-suite.md)",
    f"- 질문 세트 SHA-256 `{metadata['cases_sha256']}`. [고정 질문 세트](cases.json)",
    f"- 스냅샷 세대 `{metadata['data_generation']}`, 금융용어 {metadata['collection_counts']['financial_terms']:,} 청크와 "
    f"금융뉴스 {metadata['collection_counts']['financial_news']:,} 청크. 평가용 복제본과 원본 파일 해시를 대조했다. [스냅샷 기록](../snapshot-metadata.json)",
    f"- 요청 모델 `{metadata['model_config']}`, 응답에 기록된 모델 버전 {models}. "
    f"Gemini SDK `{metadata['package_versions']['google-genai']}` / API `{metadata['sdk_api_version']}`. [실행 메타데이터](run-metadata.json)",
    f"- SDK 재시도 옵션 `None`, 요청당 최대 시도 {metadata['max_sdk_attempts_per_request']}회. "
    f"문항 실행 {metadata['question_attempts']}회와 SDK 호출 {metadata['gemini_sdk_calls']}회를 기록했다. "
    "한 문항은 질문 분석·재정렬·답변 생성에서 각각 SDK를 호출할 수 있다. [문항별 호출 기록](request-audit.json)",
    "",
    "## 자동 채점 결과",
    "",
    *headers,
    stats_row("전체", overall),
    stats_row("기존 7문항", summary["existing"]),
    stats_row("신규 11문항", new),
    *(stats_row(label, by_category[label]) for label in labels),
    "",
    "시간은 맥에서 문항별 앱 함수 호출의 경과 시간을 측정했다. 집계 범위에는 실행 오류가 난 문항의 경과 시간도 포함된다. 첫 문항에는 로컬 임베딩 모델 초기화가 포함될 수 있다.",
    "",
    "### 신규 11문항 유형별 집계",
    "",
    *headers,
    *(stats_row(label, new_by_category[label]) for label in labels),
    "",
    "### 문항별 자동 판정",
    "",
    "| 질문 | 유형 | 세트 | 자동 판정 | 시간 |",
    "| --- | --- | --- | --- | ---: |",
]
for item in cases:
    case = item["case"]
    new_label = "신규" if case["origin"] == "new" else "기존"
    lines.append(f"| [{cell(case['question'])}](#{case['id']}) | {case['category']} | {new_label} | {labels_by_status[item['status']]} | {seconds(item['latency_ms'])} |")

lines += ["", "### 오류와 대체 동작", ""]
if summary["errors"]:
    for error in summary["errors"]:
        lines.append(f"- [{error['id']}](#{error['id']}) · `{error['type']}` · {cell(error['message'])}")
else:
    lines.append("- 실행 오류 0건.")
for name, label in (("query_analysis", "질문 분석"), ("rerank", "재정렬")):
    ids = summary["fallback_cases"][name]
    items = ", ".join(f"[{item}](#{item})" for item in ids)
    lines.append(f"- {label} 대체 동작 {len(ids)}건." + (f" {items}" if ids else ""))

lines += [
    "", "## 실제 답변과 사람이 검토할 항목", "",
    "금융용어의 순위는 재정렬 후 목록에서의 위치다. 뉴스는 응답에 기록된 검색 순위를 표시한다. "
    "목록은 앱이 반환한 검색 근거이며, Gemini가 스스로 적은 참고 목록은 답변 원문에 포함돼 있다. "
    "근거 본문과 검색 점수는 JSON 원본에서 열람할 수 있다. [CLI JSON 원본](live-raw.json)",
]
for item in cases:
    case = item["case"]
    lines += ["", f"### {case['id']}", "", f"**{case['question']}**", ""]
    if item["status"] == "error":
        error = item["error"]
        lines += [f"- 자동 판정 실행 오류 · {seconds(item['latency_ms'])} · `{error['type']}` · {cell(error['message'])}"]
    else:
        scores = item["scores"]
        lines.append(f"- 자동 판정 {labels_by_status[item['status']]} · {seconds(item['latency_ms'])}.")
        if scores["missing_terms"]:
            lines.append("- 누락 기대 용어 " + ", ".join(scores["missing_terms"]) + ".")
        if scores["missing_answer_keyword_groups"]:
            groups = [" / ".join(group) for group in scores["missing_answer_keyword_groups"]]
            lines.append("- 미충족 답변 표현 그룹 " + " · ".join(groups) + ".")
        if scores["news_topic_hit"] is not None:
            ranks = ", ".join(map(str, scores["matching_news_ranks"]))
            lines.append(f"- 주제어 적중 뉴스 순위 {ranks or '없음'}.")
        result = item["result"]
        if result["query_analysis"]["used_fallback"]:
            lines.append("- 질문 분석에서 대체 검색어를 사용했다.")
        if result["rerank_info"]["used_fallback"]:
            lines.append("- 재정렬 대체 동작. " + result["rerank_info"]["reason"])
    lines += [f"- 기대 근거 {case['expected_evidence']}", f"- 수동 검토 기준 {case['manual_review']}"]
    if case["id"] in reviews:
        lines.append(f"- 답변·근거 관찰 {reviews[case['id']]}")
    if "result" not in item:
        continue
    result = item["result"]
    lines += ["", "**실제 Gemini 답변**", ""]
    full_quote(lines, result["answer"])
    lines += ["", "**검색된 금융용어**", ""]
    lines += [f"{rank}. {source['term']}" for rank, source in enumerate(result["sources"], 1)] or ["검색 결과 0건."]
    lines += ["", "**검색된 뉴스**", ""]
    lines += [
        f"{article['rank']}. {article['title']} ({date(article['published_at'])}).{display_url(article['original_url'])}"
        for article in result["news_sources"]
    ] or ["검색 결과 0건."]

with (directory / "summary.json").open("x", encoding="utf-8") as file:
    file.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
with (directory / "report.md").open("x", encoding="utf-8") as file:
    file.write("\n".join(lines).rstrip() + "\n")
print(json.dumps(summary, ensure_ascii=False, indent=2))
