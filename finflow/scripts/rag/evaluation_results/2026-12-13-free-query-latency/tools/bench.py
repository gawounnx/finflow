import functools
import json
import os
import sys
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv
from streamlit.testing.v1 import AppTest

load_dotenv(sys.argv[1])
for key in ("FINFLOW_BUCKET", "CHROMA_SNAPSHOT_OBJECT"):
    os.environ.pop(key, None)
os.environ["HF_HUB_OFFLINE"] = "1"

from utils import event_logger
event_logger._post_event = lambda payload: True

if len(sys.argv) > 2 and sys.argv[2] == "startup":
    start = perf_counter()
    app = AppTest.from_file(str(Path("app_ui.py").resolve()), default_timeout=150).run()
    print("BENCH_STARTUP", json.dumps({
        "app_test_wall_ms": round((perf_counter() - start)*1000, 1),
        "exceptions": len(app.exception),
        "form_present": bool([button for button in app.button if button.key=="analyze_button"]),
    }), flush=True)
    raise SystemExit(bool(app.exception))

from google.genai.models import Models
from src import llm, news_retriever as news, rag, request_timing, retriever
from src.static_embedding import StaticEmbeddingModel
from src.suggestions import SUGGESTED_QUESTIONS
import google.genai
import streamlit
import chromadb

questions = [
    ("term", "채권의 듀레이션이란 무엇이고 어떻게 해석하나요?"),
    ("market", "이번 주 외국인이 코스피에서 순매도한 배경은 무엇인가요?"),
    ("compound", "최근 원·달러 환율과 수입물가의 관계를 뉴스로 설명하고, 기준금리와 시장금리의 차이도 알려주세요."),
]
assert all(question not in SUGGESTED_QUESTIONS for _, question in questions)
active = None

def ms(start):
    return round((perf_counter()-start)*1000, 2)

def remember(label, start, **info):
    if active is not None:
        active["spans"].append({"name":label, "ms":ms(start), **info})

def wrap(target, attr, label=None):
    fn = getattr(target, attr)
    @functools.wraps(fn)
    def timed(*args, **kwargs):
        start = perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            extra = {"texts": len(args[1])} if target is StaticEmbeddingModel else {}
            remember(label or attr, start, **extra)
    setattr(target, attr, timed)

for target, names in (
    (rag, ("search_financial_terms", "build_rag_prompt")),
    (retriever, ("search_by_keyword", "create_query_embedding")),
    (news, ("load_news_articles", "search_vector_candidates", "search_keyword_candidates",
            "find_event_evidence", "rerank_relation_articles")),
    (StaticEmbeddingModel, ("encode",)),
):
    for name in names:
        wrap(target, name)

def api_summary(response):
    usage = getattr(response, "usage_metadata", None)
    return {
        "model_version": getattr(response,"model_version",None),
        "prompt_tokens": getattr(usage,"prompt_token_count",None),
        "output_tokens": getattr(usage,"candidates_token_count",None),
        "thinking_tokens": getattr(usage,"thoughts_token_count",None),
    }

def api_start(kind, kwargs):
    config = kwargs["config"]
    return {
        "stage": active.get("current_stage") if active else None,
        "kind": kind,
        "alias": kwargs["model"],
        "thinking": str(getattr(config.thinking_config,"thinking_level",None) or "default"),
        "timeout_ms": config.http_options.timeout,
    }

def api_end(row, start):
    if active is not None:
        active["calls"].append({**row,"ms":ms(start)})

normal_api = Models.generate_content
stream_api = Models.generate_content_stream

def normal(self, *args, **kwargs):
    row = api_start("regular", kwargs)
    start = perf_counter()
    try:
        response = normal_api(self,*args,**kwargs)
        row.update(api_summary(response))
        return response
    except Exception as error:
        row.update(error=type(error).__name__, status=getattr(error,"code",None))
        raise
    finally:
        api_end(row,start)

def stream(self, *args, **kwargs):
    row = api_start("stream", kwargs)
    start = perf_counter()
    try:
        for response in stream_api(self,*args,**kwargs):
            row.update({key:value for key,value in api_summary(response).items() if value is not None})
            if "api_first_text_ms" not in row and response.text:
                row["api_first_text_ms"]=ms(start)
            yield response
    except Exception as error:
        row.update(error=type(error).__name__, status=getattr(error,"code",None))
        raise
    finally:
        api_end(row,start)

Models.generate_content = normal
Models.generate_content_stream = stream

ask = rag.ask_finflow
def trace_ask(question, *, on_stage=None, **kwargs):
    def stage(name):
        active["current_stage"] = name
        if on_stage is not None:
            on_stage(name)
    try:
        result = ask(question,on_stage=stage,**kwargs)
        active["fallbacks"] = {
            "analysis":result["query_analysis"]["used_fallback"],
            "term_rerank":result["rerank_info"]["used_fallback"],
        }
        active["rerank_skipped"] = result["rerank_info"].get("skipped", False)
        active["answer"] = result["answer"]
        active["news_query"] = result["query_analysis"]["news_query"]
        active["terms"] = [s.get("term") or s.get("title") for s in result["sources"]]
        active["news_titles"] = [s.get("title") for s in result["news_sources"]]
        return result
    finally:
        active["return_at"] = perf_counter()
rag.ask_finflow = trace_ask

original_log = request_timing.log_question_timings
def trace_log(outcome, timings, **fields):
    if active is not None:
        active["outcome"]=outcome
        active["timings_ms"]=timings
        active["fields"]=fields
        if "return_at" in active:
            active["return_to_rendered_ms"]=ms(active.pop("return_at"))
    return original_log(outcome,timings,**fields)
request_timing.log_question_timings = trace_log

app = AppTest.from_file(str(Path("app_ui.py").resolve()),default_timeout=165).run()
if app.exception or not [b for b in app.button if b.key=="analyze_button"]:
    print("BENCH_APP_INIT_FAILED", len(app.exception),flush=True)
    raise SystemExit(1)
started = perf_counter()
retriever.search_financial_terms("채권")
warm_term = ms(started)
started = perf_counter()
news.search_financial_news("최근 코스피", original_query="최근 코스피")
warm_news = ms(started)
print("BENCH_ENV",json.dumps({
    "api_key_available":bool(os.environ.get("GEMINI_API_KEY")),
    "api_version":llm.get_api_version(),"alias":llm.get_model_name(),
    "sdk":google.genai.__version__,"streamlit":streamlit.__version__,"chromadb":chromadb.__version__,
    "first_local_term_lookup_ms":warm_term,"first_local_news_lookup_ms":warm_news,
}),flush=True)


OUT = Path(sys.argv[2])
REPEATS = int(sys.argv[3])
ARMS = {
    "A": dict(analysis="low", rerank="low", skip=False, answer=None, definition=None),
    "B": dict(analysis="minimal", rerank="low", skip=True, answer="low", definition="low"),
    "C": dict(analysis="minimal", rerank="minimal", skip=True, answer="low", definition="minimal"),
    "D": dict(analysis="low", rerank="low", skip=True, answer="low", definition="low"),
}
ARM_LIST = sys.argv[4].split(",")
def set_arm(cfg):
    llm.QUERY_ANALYSIS_THINKING_LEVEL = cfg["analysis"]
    llm.TERM_RERANK_THINKING_LEVEL = cfg["rerank"]
    llm.ANSWER_THINKING_LEVEL = cfg["answer"]
    llm.DEFINITION_ANSWER_THINKING_LEVEL = cfg["definition"]
    rag.SKIP_RERANK_FOR_EXACT_DEFINITION = cfg["skip"]

def one(arm, kind, question, repeat):
    global active
    set_arm(ARMS[arm])
    active = {"arm":arm,"repeat":repeat,"kind":kind,"question":question,"spans":[],"calls":[]}
    app.text_input(key="search_question").input(question)
    started=perf_counter()
    app.button(key="analyze_button").click().run()
    active["app_test_wall_ms"]=ms(started)
    active["app_exceptions"]=len(app.exception)
    active["rendered_reply"]=any("ff-answer-q" in str(item.value) for item in app.markdown)
    active.pop("current_stage",None); active.pop("return_at",None)
    row=active; active=None
    app.button(key="new_search").click().run()
    return row

# warm-up (discarded): one full request on the baseline arm
one("A","warmup","기준금리와 시장금리의 차이는 무엇인가요?",0)
all_runs=[]
n=len(ARM_LIST)
for repeat in range(1,REPEATS+1):
    for qi,(kind,question) in enumerate(questions):
        k=(repeat+qi)%n
        for arm in ARM_LIST[k:]+ARM_LIST[:k]:
            row=one(arm,kind,question,repeat)
            all_runs.append(row)
            OUT.write_text(json.dumps(all_runs,ensure_ascii=False,indent=2))
            t=row.get("timings_ms",{})
            print("RUN",arm,repeat,kind,row.get("outcome"),round(t.get("answer_first_chunk_at",0)/1000,2),round(t.get("total",0)/1000,2),row.get("rerank_skipped"),[c["thinking"] for c in row["calls"]],flush=True)
set_arm(ARMS["A"])
print("DONE",flush=True)
