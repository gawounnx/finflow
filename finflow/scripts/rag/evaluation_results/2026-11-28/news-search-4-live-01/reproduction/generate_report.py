from pathlib import Path
import json
import sys


folder = Path(sys.argv[1])
baseline = folder.parent / "full-18-live-01"


def read(root, name):
    return json.loads((root / name).read_text(encoding="utf-8"))


old = read(baseline, "live-raw.json")
new = read(folder, "live-raw.json")
metadata = read(folder, "run-metadata.json")
offline = read(folder, "offline-rankings.json")
observations = read(Path(sys.argv[2]).parent, Path(sys.argv[2]).name)
before = {case["case"]["id"]: case for case in old["cases"] if case["case"]["category"] == "뉴스"}
after = {case["case"]["id"]: case for case in new["cases"]}
replay = {case["id"]: case for case in offline["cases"]}
assert before.keys() == after.keys() == observations.keys()
assert [before[id]["case"] for id in after] == [x["case"] for x in new["cases"]]


def stage(case, prefix, side):
    return next(item for item in replay[case][f"targets_{side}"] if item["title"].startswith(prefix))


def cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def evidence(result):
    return result.get("result", {}).get("news_sources", [])


def times(item):
    return f"{item['latency_ms'] / 1000:.2f}초"


def text_or_error(item):
    if "result" in item:
        return item["result"]["answer"]
    error = item["error"]
    return f"{error['type']} · {error['message']}"


policy = "policy-rate-news"
fx = "usd-krw-november-news"
rate_headline = "금통위, 기준금리 3.25%로 인상"
other_rate = "한은, 기준금리 3.25%로 인상…반도체發"
fx_headline = "원/달러 환율, 금통위 금리 인상에 1,340원선 아래로"
rate_before, rate_after = [stage(policy, rate_headline, side) for side in ("before", "after")]
other_before, other_after = [stage(policy, other_rate, side) for side in ("before", "after")]
fx_before, fx_after = [stage(fx, fx_headline, side) for side in ("before", "after")]
states = {"passed": "통과", "failed": "기준 미충족", "error": "실행 오류"}

lines = [
    "# 뉴스 검색 수정 전후 검증",
    "",
    "기준금리 확정 보도에서는 후보 생성의 누락과 최종 정렬 문제가 모두 확인됐다. "
    "원·달러 관측 기사는 후보에 포함됐고 필터를 통과했지만 상위 5건에서 빠졌다. "
    "뉴스 관련성 보정 후 저장 검색어와 실제 Gemini 평가를 각각 비교했다. "
    "[오프라인 순위 원본](offline-rankings.json) · [실제 재평가 원본](live-raw.json)",
    "",
    "## 누락 단계와 수정",
    "",
    "| 대상 기사 | 수정 전 단계 | 수정 후 오프라인 |",
    "| --- | --- | --- |",
    f"| 금통위 3.25% 결과 보도 | 벡터 30개에 없고 전체 키워드 {rate_before['keyword_rank_all']}위로 후보 30개에서 제외 | 키워드 후보 {rate_after['keyword_rank_in_pool']}위로 진입했고 전체 최종 {rate_after['rank_after_filters']}위. 같은 결정의 다른 확정 기사 두 건이 상위 1·2위 |",
    f"| 반도체 고성장 배경을 다룬 한은 3.25% 보도 | 키워드 후보 {other_before['keyword_rank_in_pool']}위, 필터 통과 후 {other_before['rank_after_filters']}위 | 후보 {other_after['keyword_rank_in_pool']}위, 전체 최종 {other_after['rank_after_filters']}위 |",
    f"| 11월 26일 원·달러 1,340원선 하회 보도 | 키워드 후보 {fx_before['keyword_rank_in_pool']}위, 필터 통과 후 {fx_before['rank_after_filters']}위 | 후보 {fx_after['keyword_rank_in_pool']}위, 최종 {fx_after['rank_after_filters']}위 |",
    "",
    "원래 질문에서 한국은행의 정책금리 결정이나 그 직후의 원·달러 환율 관측을 묻는지를 확인한다. "
    "기사 제목에는 기관·대상·사건 결과가 함께 드러나야 하며, 환율은 정책 결정과 관측이 연결돼야 한다. "
    "명시 날짜가 있으면 KST 날짜로 비교하고 전망 표현과 기존 제외 제목·검색 기간을 적용한다. "
    "직접 근거를 키워드 상위 후보에 포함한 뒤, 최종 목록에서는 최대 두 건을 먼저 보여주고 나머지는 하이브리드 점수 순으로 배치한다. "
    "공용 RAG는 뉴스 검색에만 원래 질문을 전달한다.",
    "",
    "## 오프라인 순위 검증",
    "",
    "기준 스냅샷 복제본에서 저장된 검색어와 각 질문의 실행 시각을 고정해 수정 전 상위 5건을 18개 모두 재현했다. "
    "수정 후 15개는 제목·URL과 순서가 같았다. 반도체 수출 사례의 비교 기사 두 건은 1·2위를 유지했고, "
    "기준금리 결정 내용 사례는 같은 기사 5건에서 확정 보도 두 건만 4·5위에서 1·2위로 이동했다. "
    "별도 입력으로 다른 기관·통화쌍·날짜, 전망과 무관 제목, 후보 제한 이전 편입을 확인했다. [전체 18개 순위 비교](offline-rankings.json)",
    "",
    "## 실제 Gemini 뉴스 4문항",
    "",
    f"실행 {metadata['started_at_kst']} ~ {metadata['ended_at_kst']}. "
    f"스냅샷 세대 `{metadata['data_generation']}`, 모델 설정 `{metadata['model_config']}`, "
    f"응답 모델 버전 {', '.join(metadata['gemini_response_model_versions']) or '미표기'}. "
    f"문항 실행 {metadata['question_attempts']}회와 SDK 호출 {metadata['gemini_sdk_calls']}회를 기록했다. "
    "표는 기존 채점 기준의 조건 충족 여부이며, 답변·검색 근거의 차이는 문항별로 밝혔다. "
    "[실행 설정과 코드 해시](run-metadata.json) · [호출 기록](request-audit.json)",
    "",
    "| 문항 | 자동 판정 전 → 후 | 맥 실측 시간 전 → 후 | 핵심 관찰 |",
    "| --- | --- | ---: | --- |",
]
for id, current in after.items():
    original = before[id]
    lines.append(
        f"| [{cell(current['case']['question'])}](#{id}) | {states[original['status']]} → {states[current['status']]} "
        f"| {times(original)} → {times(current)} | {cell(observations[id])} |"
    )

lines += [
    "",
    "실제 재평가에서 Gemini가 만든 뉴스 검색어는 이전 실행과 다를 수 있다. "
    "검색 로직만의 영향은 위의 동일 검색어 오프라인 비교에서 확인할 수 있다. "
    "아래 근거 목록은 앱이 반환한 검색 결과이며 모델의 참고 목록은 답변 원문에 있다. "
    "[기존 실제 평가 원본](../full-18-live-01/live-raw.json)",
]
for id, current in after.items():
    original = before[id]
    lines += [
        "", f"### {id}", "", f"**{current['case']['question']}**", "",
        "| 뉴스 순위 | 변경 전 실제 | 변경 후 오프라인 | 변경 후 실제 |",
        "| ---: | --- | --- | --- |",
    ]
    ranked = (evidence(original), replay[id]["after_top5"], evidence(current))
    for position in range(5):
        titles = [cell(articles[position]["title"]) if position < len(articles) else "—" for articles in ranked]
        lines.append(f"| {position+1} | " + " | ".join(titles) + " |")
    lines += [
        "",
        "**검색어 전후**", "",
        f"- 이전 `{original['result']['query_analysis']['news_query']}`",
    ]
    if "result" in current:
        lines.append(f"- 이후 `{current['result']['query_analysis']['news_query']}`")
    for label, item in (("변경 전 실제 답변", original), ("변경 후 실제 답변", current)):
        lines += ["", f"**{label}**", ""]
        lines.extend(f"> {line.rstrip()}" if line.strip() else ">" for line in text_or_error(item).splitlines())

with (folder / "report.md").open("x", encoding="utf-8") as file:
    file.write("\n".join(lines).rstrip() + "\n")
