"""방문 집계 뷰(analytics/sql/*.sql)를 BigQuery에 한 번에 등록한다.

    python scripts/analytics/register_views.py              # finflow_analytics에 뷰 등록
    python scripts/analytics/register_views.py --dry-run    # 실행할 SQL만 출력
    python scripts/analytics/register_views.py --check      # 샘플 데이터로 BigQuery에서 결과 검증

--check는 임시 데이터셋(<dataset>_check_<시각>)을 같은 위치에 만들고 analytics/sample/sample_data.json을
넣은 뒤, 같은 뷰를 만들어 기대값과 비교하고 임시 데이터셋을 지운다. 운영 데이터셋은 건드리지 않는다.
같은 샘플과 기대값을 tests/test_analytics_views.py가 DuckDB로도 검증한다(CI).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = PROJECT_ROOT / "analytics" / "sql"
SAMPLE_PATH = PROJECT_ROOT / "analytics" / "sample" / "sample_data.json"

DEFAULT_PROJECT = "melodic-furnace-501500-g4"
DEFAULT_DATASET = "finflow_analytics"
DEFAULT_LOCATION = "asia-northeast3"
SINK_TABLE = "run_googleapis_com_stdout"


def render(sql: str, project: str | None, dataset: str) -> str:
    """{project}.{dataset} 자리를 채운다. project가 없으면 데이터셋 이름만 쓴다(DuckDB 테스트)."""
    target = f"{project}.{dataset}" if project else dataset
    return sql.replace("{project}.{dataset}", target)


def view_statements(project: str | None, dataset: str) -> list[tuple[str, str]]:
    """(파일 이름, SQL) 목록. 파일 이름 순서(01_, 02_, …)대로 등록해야 앞 뷰를 참조할 수 있다."""
    return [
        (path.name, render(path.read_text(encoding="utf-8"), project, dataset))
        for path in sorted(SQL_DIR.glob("*.sql"))
    ]


def load_sample() -> dict[str, Any]:
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def compare_results(
    daily_rows: list[dict[str, Any]],
    session_rows: list[dict[str, Any]],
    event_count: int,
    question_lengths: dict[str, int | None],
    expected: dict[str, Any],
) -> list[str]:
    """뷰 결과를 기대값과 비교해 다른 점을 문장으로 돌려준다. 빈 목록이면 일치."""
    problems: list[str] = []

    def normalize(row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        out["kst_date"] = str(out["kst_date"])[:10]
        out["question_rate"] = round(float(out["question_rate"]), 3)
        out["avg_dwell_seconds"] = round(float(out["avg_dwell_seconds"]), 1)
        for key in ("sessions", "question_sessions", "questions"):
            out[key] = int(out[key])
        out["dwell_tracked_with_heartbeat"] = bool(out["dwell_tracked_with_heartbeat"])
        return out

    actual_daily = sorted((normalize(r) for r in daily_rows), key=lambda r: r["kst_date"])
    if actual_daily != expected["daily_visits"]:
        problems.append(f"daily_visits가 다릅니다: {actual_daily} != {expected['daily_visits']}")

    sessions = {r["session_id"]: r for r in session_rows}
    for session_id, want in expected["sessions"].items():
        got = sessions.get(session_id)
        if got is None:
            problems.append(f"sessions에 {session_id}가 없습니다.")
            continue
        got_values = {
            "dwell_seconds": int(got["dwell_seconds"]),
            "questions": int(got["questions"]),
            "internal": bool(got["internal"]),
        }
        if got_values != want:
            problems.append(f"sessions[{session_id}]가 다릅니다: {got_values} != {want}")
    extra = set(sessions) - set(expected["sessions"])
    if extra:
        problems.append(f"sessions에 없어야 할 세션이 있습니다: {sorted(extra)}")

    if event_count != expected["event_count"]:
        problems.append(f"events 행 수가 다릅니다: {event_count} != {expected['event_count']}")

    for session_id, want in expected["question_length"].items():
        if question_lengths.get(session_id) != want:
            problems.append(
                f"question_length[{session_id}]가 다릅니다: {question_lengths.get(session_id)} != {want}"
            )
    return problems


# ---------------------------------------------------------------- BigQuery

def _bigquery_schemas():
    from google.cloud import bigquery

    field = bigquery.SchemaField
    sink = [
        field("insertId", "STRING"),
        field("timestamp", "TIMESTAMP"),
        field("resource", "RECORD", fields=[
            field("labels", "RECORD", fields=[field("revision_name", "STRING")]),
        ]),
        field("jsonPayload", "RECORD", fields=[
            field("log_type", "STRING"),
            field("message", "STRING"),
            field("event_type", "STRING"),
            field("session_id", "STRING"),
            field("page", "STRING"),
            field("properties", "RECORD", fields=[
                field("app", "STRING"),
                field("question_length", "FLOAT"),
                field("seconds_since_interaction", "FLOAT"),
            ]),
            field("occurred_at", "STRING"),
            field("automated", "BOOLEAN"),
            field("internal_device", "BOOLEAN"),
        ]),
    ]
    backfill = [
        field("occurred_at", "TIMESTAMP"),
        field("logged_at", "TIMESTAMP"),
        field("event_type", "STRING"),
        field("session_id", "STRING"),
        field("page", "STRING"),
        field("properties", "JSON"),
        field("revision", "STRING"),
        field("source", "STRING"),
    ]
    internal = [field("session_id", "STRING"), field("reason", "STRING"), field("note", "STRING")]
    return sink, backfill, internal


def register(client, project: str, dataset: str) -> None:
    for name, sql in view_statements(project, dataset):
        client.query(sql).result()
        print(f"[등록] {name}")


def check_on_bigquery(client, project: str, dataset: str, location: str) -> list[str]:
    from google.cloud import bigquery

    sample = load_sample()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    check_dataset = f"{dataset}_check_{stamp}"
    ref = bigquery.Dataset(f"{project}.{check_dataset}")
    ref.location = location
    ref.default_table_expiration_ms = 60 * 60 * 1000  # 지우기에 실패해도 1시간 뒤 사라진다.
    client.create_dataset(ref)
    print(f"[검증] 임시 데이터셋 {project}.{check_dataset} ({location})")

    try:
        sink_schema, backfill_schema, internal_schema = _bigquery_schemas()
        # JSON 열에는 객체를 그대로 넘긴다. 문자열(json.dumps)로 넘기면 JSON 문자열 값이 되어
        # JSON_VALUE(properties, '$.question_length')가 NULL이 된다(실제로 겪은 문제).
        backfill_rows = sample["backfill"]
        for table, rows, schema in (
            (SINK_TABLE, sample["sink"], sink_schema),
            ("backfill_events", backfill_rows, backfill_schema),
            ("internal_sessions", sample["internal_sessions"], internal_schema),
        ):
            job = client.load_table_from_json(
                rows, f"{project}.{check_dataset}.{table}",
                job_config=bigquery.LoadJobConfig(schema=schema),
            )
            job.result()

        register(client, project, check_dataset)

        def rows(sql: str) -> list[dict[str, Any]]:
            return [dict(row.items()) for row in client.query(sql).result()]

        target = f"`{project}.{check_dataset}`"
        return compare_results(
            rows(f"SELECT * FROM {target}.daily_visits"),
            rows(f"SELECT * FROM {target}.sessions"),
            rows(f"SELECT COUNT(*) AS n FROM {target}.events")[0]["n"],
            {r["session_id"]: r["question_length"] for r in rows(
                f"SELECT session_id, MAX(question_length) AS question_length FROM {target}.events GROUP BY session_id"
            )},
            sample["expected"],
        )
    finally:
        client.delete_dataset(f"{project}.{check_dataset}", delete_contents=True, not_found_ok=True)
        print(f"[검증] 임시 데이터셋 삭제: {check_dataset}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", default=os.getenv("GCP_PROJECT_ID") or DEFAULT_PROJECT)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--location", default=DEFAULT_LOCATION)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="실행할 SQL만 출력한다.")
    mode.add_argument("--check", action="store_true", help="샘플 데이터로 BigQuery에서 결과를 검증한다.")
    args = parser.parse_args(argv)

    if args.dry_run:
        for name, sql in view_statements(args.project, args.dataset):
            print(f"-- {name}\n{sql}\n")
        return 0

    from google.cloud import bigquery

    client = bigquery.Client(project=args.project, location=args.location)
    if args.check:
        problems = check_on_bigquery(client, args.project, args.dataset, args.location)
        if problems:
            for problem in problems:
                print(f"[불일치] {problem}")
            return 1
        print("[검증] 샘플 결과가 기대값과 같습니다.")
        return 0

    register(client, args.project, args.dataset)
    return 0


if __name__ == "__main__":
    sys.exit(main())
