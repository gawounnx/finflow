"""기존 3개 Holdout 순위 파일의 Top-3 O/X 라벨을 기사 ID 단위 라벨로 모은다."""
import json, re, sys
from pathlib import Path
base = Path(sys.argv[1])
labels = {c["id"]: c for c in json.loads((base/"holdout_labels.json").read_text())["cases"]}
fixed = {}
for line in (base/"report.md").read_text().splitlines():
    if "| 근거 있음 |" in line and line.count("`")>=8 and "(1 /" in line or "(0 /" in line and "| 근거 있음 |" in line:
        parts=[p.strip() for p in line.split("|")]
        m=re.search(r"`([OX], [OX], [OX])`", parts[-2])
        if m and parts[1].strip("`") in labels: fixed[parts[1].strip("`")]=m.group(1).split(", ")
runs = {
    "8acec77": (json.loads((base/"holdout_ranking_8acec77.json").read_text()), lambda i: labels[i]["before_86"]["top3_labels"]),
    "ef1e67d": (json.loads((base/"holdout_ranking_ef1e67d.json").read_text()), lambda i: labels[i]["after_86"]["top3_labels"]),
    "fixed":   (json.loads((base/"holdout_ranking_fixed.json").read_text()), lambda i: fixed[i]),
}
out, conflicts = {}, []
for name,(data,get) in runs.items():
    for row in data["results"]:
        if labels[row["id"]]["corpus_status"]!="has_evidence": continue
        for art,lab in zip(row["articles"][:3], get(row["id"])):
            key=(row["id"],art["article_id"])
            prev=out.get(key)
            if prev and prev["label"]!=lab: conflicts.append((key,prev["label"],lab,name))
            out[key]={"label":lab,"title":art["title"]}
print("fixed parsed:",len(fixed),"labeled articles:",len(out),"conflicts:",conflicts, file=sys.stderr)
json.dump({f"{k[0]}|{k[1]}":v for k,v in out.items()}, open(sys.argv[2],"w"), ensure_ascii=False, indent=1)
