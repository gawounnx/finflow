import json
import subprocess
import sys
from pathlib import Path

from scripts.rag.cause_grounding import DEFAULT_CASES, cause_questions, load_cases, score, write_json

work = Path(__file__).resolve().parents[1]
analysis = Path("scripts/rag/evaluation_results/2026-12-07-cause-grounding/analysis.json")
questions = cause_questions(load_cases(DEFAULT_CASES))
if set(questions) - json.loads(analysis.read_text()).keys() or len(questions) != 7:
    raise SystemExit("Expected seven questions with saved analyses")
base = [sys.executable, "-m", "scripts.rag.cause_grounding"]

def workers(commands, phase):
    processes = []
    for index, arguments in enumerate(commands):
        with (work / f"{phase}-{index}.log").open("w") as log:
            processes.append(subprocess.Popen([*base, *arguments], stdout=log, stderr=log))
    failed = [index for index, process in enumerate(processes) if process.wait() != 0]
    if failed:
        raise SystemExit(f"{phase} failed for workers {failed}")
    print(f"{phase} complete", flush=True)

run_paths = [work / f"runs-{index}.json" for index in range(3)]
judged_paths = [work / f"judged-{index}.json" for index in range(3)]
workers([
    [
        "run", "--chroma", "data/eval-snapshots/1796612454094442/chroma/chroma",
        "--analysis", str(analysis), "--as-of", "2026-12-07T12:03:35+09:00", "--repeats", "3",
        "--out", str(path),
        *(value for question in questions[index::3] for value in ("--question", question)),
    ]
    for index, path in enumerate(run_paths)
], "generation")
workers([
    ["judge", "--runs", str(runs), "--reuse", str(judged), "--out", str(judged)]
    for runs, judged in zip(run_paths, judged_paths)
], "judging")
parts = [json.loads(path.read_text()) for path in judged_paths]
judged = {**parts[0], "judged": [row for part in parts for row in part["judged"]]}
summary = score(judged)
write_json(work / "judged.json", judged)
write_json(work / "summary.json", summary)
print(json.dumps(summary, ensure_ascii=False), flush=True)
