"""cause_grounding을 후보 설정(thinking·재정렬 생략)으로 실행한다. 사용: run_arm.py <env> <arm> <cause_grounding 인자...>"""
import os, sys
from dotenv import load_dotenv
load_dotenv(sys.argv[1])
for key in ("FINFLOW_BUCKET", "CHROMA_SNAPSHOT_OBJECT"):
    os.environ.pop(key, None)
arm = sys.argv[2]
ARMS = {
    "A": dict(analysis="low", rerank="low", skip=False, answer=None, definition=None),
    "B": dict(analysis="minimal", rerank="low", skip=True, answer="low", definition="low"),
    "C": dict(analysis="minimal", rerank="minimal", skip=True, answer="low", definition="minimal"),
    "D": dict(analysis="low", rerank="low", skip=True, answer="low", definition="low"),
}[arm]
from src import llm, rag
llm.QUERY_ANALYSIS_THINKING_LEVEL = ARMS["analysis"]
llm.TERM_RERANK_THINKING_LEVEL = ARMS["rerank"]
llm.ANSWER_THINKING_LEVEL = ARMS["answer"]
llm.DEFINITION_ANSWER_THINKING_LEVEL = ARMS["definition"]
rag.SKIP_RERANK_FOR_EXACT_DEFINITION = ARMS["skip"]
print(f"[arm {arm}] {ARMS}", file=sys.stderr)
sys.argv = ["cause_grounding"] + sys.argv[3:]
from scripts.rag import cause_grounding
raise SystemExit(cause_grounding.main())
