import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, read_jsonl, processed_path
data_dir, inv = sys.argv[1], sys.argv[2]
R = json.load(open(inv, encoding="utf-8"))
present = {t: {d["id"] for d in read_jsonl(processed_path(data_dir, t, "documents.jsonl"))[0]} for t in TOPICS}
pairs = R["near_dup_docs_ge_0.8"]["pairs"]
surv = []
for a, b, j in pairs:
    both = [t for t in TOPICS if a in present[t] and b in present[t]]
    if both:
        surv.append((a, b, j, both))
print("near-dup doc pairs (>=0.8):", len(pairs), "| both kept in same topic:", len(surv))
for s in surv: print("  ", s)
