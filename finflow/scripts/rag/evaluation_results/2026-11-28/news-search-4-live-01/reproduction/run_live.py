from contextlib import redirect_stdout
from datetime import datetime
from functools import wraps
from hashlib import file_digest
from importlib.metadata import version
from io import StringIO
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from urllib.parse import quote
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def tree_manifest(root):
    return {str(path.relative_to(root)): digest(path) for path in sorted(root.rglob("*")) if path.is_file()}


def write_json(path, data):
    temp = path.with_suffix(".pending")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def now():
    return datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")


project = Path(sys.argv[1]).resolve()
base = project / "scripts/rag/evaluation_results/2026-11-28"
baseline = base / "full-18-live-01"
previous = json.loads((baseline / "run-metadata.json").read_text(encoding="utf-8"))
offline_file = Path("/tmp/finflow_news_offline_verification_20261128.json")
offline = json.loads(offline_file.read_text(encoding="utf-8"))
assert offline["saved_run_top5_reproduced_count"] == 18 and offline["unchanged_top5_order_count"] == 15
prior_records = tree_manifest(base)
source_data = project / "data/chroma"
cases_file = project / "scripts/rag/evaluation_cases.json"
case_digest = "feb02d673d57a923747f8364a108f091a521e621c246821b94765a702ef11bdf"
assert digest(cases_file) == case_digest
assert digest(baseline / "cases.json") == case_digest == previous["cases_sha256"]
expected_changes = {"src/news_retriever.py", "src/rag.py"}
assert {name for name, value in previous["code_sha256"].items() if digest(project / name) != value} == expected_changes
assert not (project / "data/raw/naver_financial_news.json").exists()
git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project, text=True).strip()
git_branch = subprocess.check_output(["git", "branch", "--show-current"], cwd=project, text=True).strip()
assert git_commit == previous["git_commit"]
source_manifest = tree_manifest(source_data)
assert source_manifest == previous["source_chroma_file_sha256"]
runtime_code = {str(path.relative_to(project)): digest(path) for path in (project / "src").rglob("*.py")}
cli = Path("scripts/rag/evaluate.py")
runtime_code[str(cli)] = digest(project / cli)
with sqlite3.connect((source_data / "chroma.sqlite3").as_uri() + "?mode=ro&immutable=1", uri=True) as db:
    assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
    counts = dict(db.execute("""
       select c.name, count(e.id) from collections c join segments s on s.collection=c.id
       left join embeddings e on e.segment_id=s.id group by c.name
    """))
    news_range = db.execute("select min(string_value),max(string_value) from embedding_metadata where key='published_at'").fetchone()
    ingest = db.execute("select str_value from collection_metadata where key='ingest_cursor_collected_at'").fetchone()[0]

load_dotenv(project / ".env")
key = os.environ["GEMINI_API_KEY"].strip()
assert key
secrets = {key, quote(key, safe="")}


def redact(text):
    for secret in secrets:
        text = text.replace(secret, "[REDACTED]")
    return text


with TemporaryDirectory(prefix="finflow-frozen-18-") as temporary:
    frozen = Path(temporary).resolve()
    for path in runtime_code:
        destination = frozen / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(project / path, destination)
        assert digest(destination) == runtime_code[path]
    frozen_cases = frozen / "scripts/rag/evaluation_cases.json"
    full_cases = json.loads((baseline / "cases.json").read_text(encoding="utf-8"))
    news_cases = [case for case in full_cases if case["category"] == "뉴스"]
    write_json(frozen_cases, news_cases)
    news_case_digest = digest(frozen_cases)
    data = frozen / "data/chroma"
    data.parent.mkdir()
    shutil.copytree(source_data, data)
    assert tree_manifest(data) == source_manifest

    sys.path.insert(0, str(frozen))
    os.chdir(frozen)
    from scripts.rag import evaluate
    from src import llm, news_retriever, rag, retriever

    assert Path(evaluate.__file__) == frozen / cli
    assert retriever.CHROMA_PATH == news_retriever.CHROMA_PATH == data
    assert llm.get_model_name() == previous["model_config"]
    cases = evaluate.load_cases(frozen_cases)
    assert [case["id"] for case in cases] == [
        "policy-rate-news", "policy-rate-news-decision",
        "usd-krw-november-news", "semiconductor-export-news",
    ]
    client = llm.load_gemini_client()
    api = client._api_client
    max_attempts = api._retry.stop.max_attempt_number
    assert max_attempts == 1 and api._http_options.retry_options is None

    output = base / "news-search-4-live-01"
    output.mkdir(exist_ok=False)
    shutil.copy2(frozen_cases, output / "cases.json")
    shutil.copy2(offline_file, output / "offline-rankings.json")
    metadata = {
        "mode": "live_gemini", "status": "running", "started_at_kst": now(),
        "host": f"Darwin {platform.mac_ver()[0]} {platform.machine()}", "python": platform.python_version(),
        "git_commit": git_commit, "git_branch": git_branch,
        "code_origin": "Current working tree frozen to an isolated copy before execution",
        "code_sha256": runtime_code,
        "distance_fix_provenance": "4f884d7 keyword distance already in Cloud Run finflow-app-00014-kos, applied earlier to the older local worktree",
        "cases_sha256": news_case_digest, "baseline_suite_sha256": case_digest,
        "changed_code_since_baseline": sorted(expected_changes),
        "baseline_code_sha256": previous["code_sha256"],
        "baseline_full_report_sha256": digest(baseline / "live-raw.json"),
        "model_config": llm.get_model_name(),
        "sdk_api_version": api._http_options.api_version,
        "package_versions": {name: version(name) for name in ("google-genai", "chromadb", "sentence-transformers", "httpx", "tenacity")},
        "retry_options": None, "max_sdk_attempts_per_request": max_attempts,
        "application_question_attempt_policy": "At most one ask_finflow invocation per question in the saved order",
        "data_generation": previous["data_generation"], "source_chroma_path": str(source_data),
        "source_chroma_file_sha256": source_manifest,
        "collection_counts": counts, "news_published_range_utc": news_range, "news_ingest_cursor_utc": ingest,
        "latency_definition": "Mac elapsed time measured by existing CLI around ask_finflow, including Gemini and local model loading on first use",
    }
    write_json(output / "run-metadata.json", metadata)
    print(f"Started {output} at {metadata['started_at_kst']}", flush=True)

    ask = rag.ask_finflow
    model_class = type(client.models)
    generate = model_class.generate_content
    audit = []
    current = None

    def checkpoint(event):
        with (output / "checkpoint.jsonl").open("a", encoding="utf-8") as file:
            file.write(redact(json.dumps(event, ensure_ascii=False)) + "\n")
            file.flush()
            os.fsync(file.fileno())

    @wraps(generate)
    def observe_generate(self, *args, **kwargs):
        assert current is not None
        event = {"model": kwargs.get("model"), "status": "started"}
        current["gemini_calls"].append(event)
        try:
            response = generate(self, *args, **kwargs)
        except Exception as error:
            code = getattr(error, "code", None)
            event.update(status="error", type=type(error).__name__, code=code if isinstance(code, int) else None)
            raise
        event.update(status="returned", model_version=getattr(response, "model_version", None))
        return response

    def ask_once(question):
        global current
        index = len(audit)
        assert index < len(cases) and question == cases[index]["question"]
        case = cases[index]
        current = {"id": case["id"], "attempt": 1, "started_at_kst": now(), "gemini_calls": []}
        audit.append(current)
        checkpoint({"event": "started", "id": case["id"], "at_kst": current["started_at_kst"]})
        print(f"[{index+1}/{len(cases)}] {case['id']} started", file=sys.stderr, flush=True)
        started = perf_counter()
        try:
            result = ask(question)
        except Exception as error:
            current["status"] = "error"
            checkpoint({"event": "completed", "case": case, "audit": current,
                        "latency_ms": round((perf_counter() - started) * 1000, 1),
                        "error": {"type": type(error).__name__, "message": str(error)}})
            raise
        else:
            current["status"] = "returned"
            checkpoint({"event": "completed", "case": case, "audit": current,
                        "latency_ms": round((perf_counter() - started) * 1000, 1), "result": result})
            return result
        finally:
            current["ended_at_kst"] = now()
            print(f"[{index+1}/{len(cases)}] {case['id']} {current.get('status', 'interrupted')} (SDK calls {len(current['gemini_calls'])})", file=sys.stderr, flush=True)
            current = None

    stream = StringIO()
    try:
        with (
            patch.object(rag, "ask_finflow", ask_once),
            patch.object(model_class, "generate_content", observe_generate),
            patch.object(sys, "argv", ["evaluate.py", "--cases", str(frozen_cases)]),
            redirect_stdout(stream),
        ):
            exit_code = evaluate.main()
        raw = redact(stream.getvalue())
        report = json.loads(raw)
        assert [item["case"] for item in report["cases"]] == cases
        assert [entry["id"] for entry in audit] == [case["id"] for case in cases]
        with (output / "live-raw.json").open("x", encoding="utf-8") as file:
            file.write(raw)
        metadata.update(status="completed", cli_exit_code=exit_code, credential_redacted=raw != stream.getvalue(), summary=report["summary"])
    except BaseException as error:
        metadata.update(status="interrupted", error={"type": type(error).__name__, "message": redact(str(error))})
        raise
    finally:
        client.close()
        model_calls = [call for entry in audit for call in entry["gemini_calls"]]
        metadata.update(
            ended_at_kst=now(), question_attempts=len(audit), gemini_sdk_calls=len(model_calls),
            gemini_response_model_versions=sorted({call["model_version"] for call in model_calls if call.get("model_version")}),
            frozen_chroma_sqlite_sha256_after=digest(data / "chroma.sqlite3"),
            source_chroma_unchanged=tree_manifest(source_data) == source_manifest,
            source_cases_unchanged=digest(cases_file) == case_digest,
            source_code_unchanged=all(digest(project / path) == sha for path, sha in runtime_code.items()),
            prior_records_unchanged=all(digest(base / path) == sha for path, sha in prior_records.items()),
        )
        write_json(output / "request-audit.json", audit)
        write_json(output / "run-metadata.json", metadata)
    with (output / "checkpoint.jsonl").open(encoding="utf-8") as file:
        assert sum(json.loads(line)["event"] == "completed" for line in file) == len(cases)
    (output / "checkpoint.jsonl").unlink()
    print(json.dumps({"output": str(output), "summary": report["summary"], "sdk_calls": metadata["gemini_sdk_calls"]}, ensure_ascii=False), flush=True)
