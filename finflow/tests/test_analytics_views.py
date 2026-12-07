"""방문 집계 뷰(analytics/sql/*.sql)를 샘플 데이터로 검증한다.

운영 SQL은 BigQuery용이다. CI에서 BigQuery 없이 돌리기 위해 sqlglot으로 DuckDB SQL로 바꿔
같은 샘플(analytics/sample/sample_data.json)과 기대값으로 확인한다.
BigQuery 자체에서의 확인은 scripts/analytics/register_views.py --check로 한다.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

duckdb = pytest.importorskip("duckdb")
sqlglot = pytest.importorskip("sqlglot")

PROJECT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT / "scripts" / "analytics" / "register_views.py"
DATASET = "finflow_analytics"

SINK_COLUMNS = {
    "insertId": "VARCHAR",
    "timestamp": "TIMESTAMPTZ",
    "resource": "STRUCT(labels STRUCT(revision_name VARCHAR))",
    "jsonPayload": (
        "STRUCT(log_type VARCHAR, message VARCHAR, event_type VARCHAR, session_id VARCHAR, "
        "page VARCHAR, properties STRUCT(app VARCHAR, question_length DOUBLE, "
        "seconds_since_interaction DOUBLE), occurred_at VARCHAR, automated BOOLEAN, internal_device BOOLEAN)"
    ),
}
BACKFILL_COLUMNS = {
    "occurred_at": "TIMESTAMPTZ",
    "logged_at": "TIMESTAMPTZ",
    "event_type": "VARCHAR",
    "session_id": "VARCHAR",
    "page": "VARCHAR",
    "properties": "JSON",
    "revision": "VARCHAR",
    "source": "VARCHAR",
}
INTERNAL_COLUMNS = {"session_id": "VARCHAR", "reason": "VARCHAR", "note": "VARCHAR"}


def load_script():
    spec = importlib.util.spec_from_file_location("register_views", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


register_views = load_script()


def load_table(con, tmp_path: Path, table: str, rows: list[dict], columns: dict[str, str]) -> None:
    path = tmp_path / f"{table}.ndjson"
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8")
    spec = ", ".join(f"'{name}': '{kind}'" for name, kind in columns.items())
    con.execute(
        f"CREATE TABLE {DATASET}.{table} AS "
        f"SELECT * FROM read_json('{path}', format='newline_delimited', columns={{{spec}}})"
    )


@pytest.fixture
def con(tmp_path):
    sample = register_views.load_sample()
    connection = duckdb.connect()
    connection.execute("SET TimeZone = 'UTC'")
    connection.execute(f"CREATE SCHEMA {DATASET}")
    load_table(connection, tmp_path, register_views.SINK_TABLE, sample["sink"], SINK_COLUMNS)
    load_table(connection, tmp_path, "backfill_events", sample["backfill"], BACKFILL_COLUMNS)
    load_table(connection, tmp_path, "internal_sessions", sample["internal_sessions"], INTERNAL_COLUMNS)

    for _, sql in register_views.view_statements(None, DATASET):
        for statement in sqlglot.transpile(sql, read="bigquery", write="duckdb"):
            connection.execute(statement)
    yield connection
    connection.close()


def fetch(con, sql: str) -> list[dict]:
    cursor = con.execute(sql)
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def test_view_files_are_registered_in_dependency_order():
    names = [name for name, _ in register_views.view_statements("p", "d")]
    assert names == ["01_events.sql", "02_sessions.sql", "03_daily_visits.sql"]
    for _, sql in register_views.view_statements("p", "d"):
        assert "{project}" not in sql and "{dataset}" not in sql
        assert "`p.d." in sql


def test_sample_results_match_expected(con):
    expected = register_views.load_sample()["expected"]

    problems = register_views.compare_results(
        fetch(con, f"SELECT * FROM {DATASET}.daily_visits"),
        fetch(con, f"SELECT * FROM {DATASET}.sessions"),
        fetch(con, f"SELECT COUNT(*) AS n FROM {DATASET}.events")[0]["n"],
        {
            row["session_id"]: row["question_length"]
            for row in fetch(con, f"SELECT session_id, MAX(question_length) AS question_length "
                                  f"FROM {DATASET}.events GROUP BY session_id")
        },
        expected,
    )

    assert problems == []


def test_backfill_after_sink_start_is_not_counted_twice(con):
    rows = fetch(con, f"SELECT source FROM {DATASET}.events "
                      f"WHERE session_id = 's5-sink-question' AND event_type = 'page_view'")
    assert [row["source"] for row in rows] == ["log_sink"]


def test_compare_results_reports_differences():
    expected = register_views.load_sample()["expected"]
    wrong_daily = [dict(row, sessions=row["sessions"] + 1) for row in expected["daily_visits"]]

    problems = register_views.compare_results(wrong_daily, [], 0, {}, expected)

    assert any("daily_visits" in p for p in problems)
    assert any("events 행 수" in p for p in problems)


def test_sink_rows_loaded_twice_are_counted_once(con):
    """싱크가 같은 로그 항목(insertId)을 여러 번 적재해도 이벤트는 하나다."""
    raw = fetch(con, f"SELECT COUNT(*) AS n FROM {DATASET}.{register_views.SINK_TABLE} "
                     f"WHERE jsonPayload.session_id = 's6-sink-heartbeat'")[0]["n"]
    rows = fetch(con, f"SELECT event_type FROM {DATASET}.events WHERE session_id = 's6-sink-heartbeat'")
    assert raw == 5
    assert sorted(r["event_type"] for r in rows) == ["heartbeat", "page_view"]
