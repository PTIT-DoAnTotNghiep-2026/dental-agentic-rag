"""Stratified random sample for manual review (seed fixed). Read-only.
Usage: python -I -X utf8 sample.py <data_dir> <out_docs_txt> <out_chunks_txt> <out_json>"""
import json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, classify, read_jsonl, processed_path
data_dir, out_docs, out_chunks, out_json = sys.argv[1:5]
rng = random.Random(20261015)
picked_docs, picked_chunks = [], []
with open(out_docs, "w", encoding="utf-8") as fd:
    for t in TOPICS:
        docs = read_jsonl(processed_path(data_dir, t, "documents.jsonl"))[0]
        for lang in ("vi", "en"):
            pool = sorted([d for d in docs if d["lang"] == lang], key=lambda d: d["id"])
            for d in rng.sample(pool, min(10, len(pool))):
                body = "\n".join(f"{s.get('heading','')}\n{s.get('text','')}" for s in d["sections"])
                c = classify(d["title"], body)
                heads = [s["heading"].split(" > ")[-1][:50] for s in d["sections"] if s.get("heading")][:10]
                text = " ".join(s["text"] for s in d["sections"] if s.get("text"))
                picked_docs.append({"topic": t, "id": d["id"], "lang": lang, "source": d["source"],
                                    "auto_status": c["status"], "auto_primary": c["primary"], "auto_groups": c["groups"]})
                fd.write(f"### {len(picked_docs)} [{t}] {d['id']} ({d['source']}, {lang}) AUTO={c['status']}/{c['primary']}/{c['groups']}\n")
                fd.write(f"TITLE: {d['title'][:160]}\nHEADS: {' | '.join(heads)}\nTEXT: {text[:650]}\n\n")
with open(out_chunks, "w", encoding="utf-8") as fc:
    for t in TOPICS:
        ch = sorted(read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0], key=lambda c: c["id"])
        for c in rng.sample(ch, 10):
            picked_chunks.append({"topic": t, "id": c["id"], "lang": c["lang"], "source": c["source"]})
            fc.write(f"### {len(picked_chunks)} [{t}] {c['id']} ({c['source']}, {c['lang']}) topics={c['topics']}\n")
            fc.write(c["passage"][:1700] + "\n\n")
json.dump({"docs": picked_docs, "chunks": picked_chunks}, open(out_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(picked_docs), len(picked_chunks))
