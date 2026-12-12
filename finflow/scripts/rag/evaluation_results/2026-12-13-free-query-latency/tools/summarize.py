import json,sys
from statistics import mean,median
runs=[r for f in sys.argv[1:] for r in json.load(open(f)) if r.get("outcome")=="ok"]
keys=["query_analysis","term_search","term_rerank","news_search","answer_generation","answer_first_chunk_at","total"]
arms=sorted({r["arm"] for r in runs}); kinds=["term","market","compound"]
def m(rs,k): return mean(r["timings_ms"].get(k,0) for r in rs)/1000
print("arm | n | "+" | ".join(keys)+" | rejected400 | rerank_skipped")
for a in arms:
    rs=[r for r in runs if r["arm"]==a]
    rej=sum(1 for r in rs for c in r["calls"] if c.get("status")==400)
    print(a,"|",len(rs),"|"," | ".join(f"{m(rs,k):.2f}" for k in keys),"|",rej,"|",sum(r.get("rerank_skipped",False) for r in rs))
print("\nper kind TTFT / total (mean of runs)")
for a in arms:
    print(a," ".join(f"{k}: {m([r for r in runs if r['arm']==a and r['kind']==k],'answer_first_chunk_at'):.2f}/{m([r for r in runs if r['arm']==a and r['kind']==k],'total'):.2f}" for k in kinds))
print("\nanswer API: first-text ms / thinking tokens / output tokens / answer chars (mean)")
for a in arms:
    rs=[r for r in runs if r["arm"]==a]
    ans=[[c for c in r["calls"] if c["stage"]=="answer_generation" and not c.get("error")][-1] for r in rs]
    print(a, round(mean(c.get("api_first_text_ms") or 0 for c in ans)), round(mean(c.get("thinking_tokens") or 0 for c in ans)), round(mean(c.get("output_tokens") or 0 for c in ans)), round(mean(len(r["answer"]) for r in rs)))
