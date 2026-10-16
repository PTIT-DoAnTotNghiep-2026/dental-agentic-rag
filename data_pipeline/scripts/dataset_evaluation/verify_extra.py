"""Targeted read-only checks of findings from the manual sample."""
import os, re, sys, json
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, read_jsonl, processed_path, dump
data_dir, out = sys.argv[1], sys.argv[2]
R = {}
chunks, docs_by_topic = {}, {}
for t in TOPICS:
    for c in read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0]:
        chunks.setdefault(c["id"], c)
    docs_by_topic[t] = read_jsonl(processed_path(data_dir, t, "documents.jsonl"))[0]
c = chunks.get("vinmec-bi-sau-rang-co-lay-sang-rang-khac-khong-vi#002")
n = chunks.get("vinmec-bi-sau-rang-co-lay-sang-rang-khac-khong-vi#003")
R["vinmec_002"] = {"chars": c["chars"], "text": c["text"], "next": (n["text"][:300] if n else None)} if c else None
# chunks whose last line ends with ':' (lead-in separated from its list)
colon = [k for k, v in chunks.items() if v["text"].rstrip().endswith(":")]
R["ends_with_colon"] = {"n": len(colon), "by_source": dict(Counter(chunks[k]["source"] for k in colon)), "examples": colon[:15]}
# label noise: "non-carious" docs labelled sau-rang
NC = re.compile(r"non-?\s?carious|noncarious", re.I)
CAR = re.compile(r"(?<!non-)(?<!non )(?<!non)\bcari(?:es|ous)\b|tooth decay", re.I)
nccl = {}
for t in TOPICS:
    for d in docs_by_topic[t]:
        if NC.search(d["title"]):
            nccl.setdefault(d["id"], {"title": d["title"][:100], "folders": set(), "topics": set()})
            nccl[d["id"]]["folders"].add(t)
            nccl[d["id"]]["topics"].update(d["topics"])
R["nccl_docs"] = len(nccl)
R["nccl_docs_labelled_sau_rang"] = sum(1 for v in nccl.values() if "sau-rang" in v["topics"])
R["nccl_docs_in_sau_rang_folder"] = sorted(k for k, v in nccl.items() if "sau-rang" in v["folders"])
# chunks labelled sau-rang whose text mentions caries only as "non-carious"
mis = [k for k, v in chunks.items() if "sau-rang" in v["topics"] and NC.search(v["text"] + v["title"]) and not CAR.search(v["text"])]
R["chunks_sau_rang_label_only_via_noncarious"] = {"n": len(mis), "examples": mis[:10]}
# pericoronitis (viêm lợi trùm) docs in viem-loi folder
PERI = re.compile(r"lợi trùm|nướu trùm|pericoronitis", re.I)
R["pericoronitis_docs_viem_loi"] = [(d["id"], d["title"][:90]) for d in docs_by_topic["viem-loi"] if PERI.search(d["title"])]
R["pericoronitis_chunks_viem_loi"] = sum(1 for t in ["viem-loi"] for c in read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0] if PERI.search(c["title"]))
# e-buot folder composition by title themes
TH = {"bleaching/tẩy trắng": r"bleach|whiten|tẩy trắng", "post-operative sensitivity": r"post-?operative sensitivity|ê buốt sau",
      "NCCL/restoration": r"non-?\s?carious|noncarious|cervical lesion|restoration|adhesive|composite|glass ionomer",
      "erosion/tooth wear": r"erosi|tooth wear|mòn răng|mòn men|ăn mòn", "dentin hypersensitivity": r"hypersensitiv|desensiti|ê buốt|nhạy cảm|sensitive teeth|tooth sensitivity",
      "pulp/tủy": r"pulp|tủy|tuỷ"}
comp = Counter()
for d in docs_by_topic["e-buot"]:
    hit = [k for k, p in TH.items() if re.search(p, d["title"], re.I)]
    comp["; ".join(hit) if hit else "(khác)"] += 1
R["e_buot_title_themes"] = dict(comp.most_common(25))
R["e_buot_docs"] = len(docs_by_topic["e-buot"])
# "Xem ngay"/"Xem thêm" cross-link residue in chunks
XL = re.compile(r"(?:^|\n)\s*(?:xem ngay|xem thêm|đọc thêm|tham khảo thêm)\s*[:：]", re.I)
xl = [k for k, v in chunks.items() if XL.search(v["text"])]
R["crosslink_residue"] = {"n": len(xl), "by_source": dict(Counter(chunks[k]["source"] for k in xl)), "examples": xl[:10]}
# citation-removal artifacts in europepmc chunks: ", –, –" / " ,." / "( )" / "[]"
ART = re.compile(r"\s[,–-]\s?[,–-]\s|\s,\.|\(\s*\)|\[\s*\]|\s–,", re.U)
art = [k for k, v in chunks.items() if v["source"] == "europepmc" and ART.search(v["text"])]
R["citation_artifacts_epmc"] = {"n": len(art), "examples": [(k, chunks[k]["text"][max(0, ART.search(chunks[k]["text"]).start()-60):ART.search(chunks[k]["text"]).end()+30]) for k in art[:8]]}
# chunks starting with a broken statistical fragment
BRK = re.compile(r"^\s*(?:[<>=−\-–]?\s?[.,]?\d|[;,)\]])")
brk = [k for k, v in chunks.items() if BRK.match(v["text"])]
R["starts_with_fragment"] = {"n": len(brk), "by_source": dict(Counter(chunks[k]["source"] for k in brk)), "examples": [(k, chunks[k]["text"][:80]) for k in brk[:10]]}
dump(R, out)
print(json.dumps({k: v for k, v in R.items() if k != "vinmec_002"}, ensure_ascii=False, default=list)[:6000])
print("VINMEC_002:", json.dumps(R["vinmec_002"], ensure_ascii=False)[:900])
