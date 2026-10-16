"""Measure properties of the existing chunks (no re-chunking). Read-only.
Usage: python -I -X utf8 chunking.py <data_dir> <out_json>"""
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, detect_lang, dump, pct, processed_path, quantiles, read_jsonl  # noqa: E402

data_dir, out_path = sys.argv[1], sys.argv[2]
chunks = {}
for t in TOPICS:
    for c in read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0]:
        chunks.setdefault(c["id"], c)
docs = {}
for t in TOPICS:
    for d in read_jsonl(processed_path(data_dir, t, "documents.jsonl"))[0]:
        docs.setdefault(d["id"], d)

R = {"n_chunks": len(chunks), "n_docs": len(docs)}

START_EN = re.compile(r"^(?:it|this|these|those|they|their|its|such|however|moreover|furthermore|in addition|additionally|"
                      r"therefore|thus|hence|also|similarly|likewise|nevertheless|consequently|in contrast|on the other hand|"
                      r"he|she|both|the latter|the former)\b", re.I)
START_VI = re.compile(r"^(?:ngoài ra|tuy nhiên|do đó|vì vậy|vì thế|bên cạnh đó|hơn nữa|điều này|những điều này|nó|chúng|"
                      r"các bệnh này|bệnh này|tình trạng này|trường hợp này|như vậy|mặt khác|đồng thời|thêm vào đó|cũng|còn)\b", re.I)
END_OK = re.compile(r"[.!?…:;)\]\"”’'%»]\s*$")
FIG = re.compile(r"\b(?:Table|Tables|Fig\.|Figs\.|Figure|Figures|Supplementary)\s*S?\d|\b(?:Bảng|Hình|Biểu đồ)\s*\d|"
                 r"\((?:xem|see) (?:bảng|hình|table|figure)", re.I)
METHOD_LAST = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s*)?(?:methods?|methodology|materials? and methods?|methods? and materials?|"
                         r"material and methodology|search (?:methods|strategy)(?: for identification of studies)?|"
                         r"data collection and analysis|selection of studies|study design|statistical analys[ie]s|"
                         r"eligibility criteria|inclusion criteria|exclusion criteria|risk of bias(?: assessment)?|"
                         r"quality assessment|data extraction|information sources|"
                         r"đối tượng (?:và|-|–) phương pháp(?: nghiên cứu)?|phương pháp(?: nghiên cứu)?|đối tượng nghiên cứu|"
                         r"phương tiện và phương pháp(?: nghiên cứu)?)\s*$", re.I)

per_src = defaultdict(lambda: defaultdict(list))
flags = defaultdict(Counter)
ex = defaultdict(list)
per_doc = Counter()
for cid, c in chunks.items():
    s = c["source"]
    txt = c["text"]
    per_src[s]["chars"].append(c["chars"])
    per_src[s]["passage_chars"].append(c.get("passage_chars") or len(c.get("passage", "")))
    per_doc[c["doc_id"]] += 1
    f = flags[s]
    f["n"] += 1
    if not c.get("heading"):
        f["no_heading"] += 1
    if " / " in (c.get("heading") or ""):
        f["merged_sections"] += 1
    if c["chars"] < 200:
        f["lt200"] += 1
        if len(ex["lt200"]) < 12:
            ex["lt200"].append((cid, txt[:160]))
    if c["chars"] > 1600:
        f["gt1600"] += 1
    if c["chars"] > 2000:
        f["gt2000"] += 1
    first = txt.lstrip("-•*+ \n")
    if (START_EN if c["lang"] == "en" else START_VI).match(first):
        f["starts_with_reference_word"] += 1
        if len(ex["starts_" + c["lang"]]) < 10:
            ex["starts_" + c["lang"]].append((cid, first[:140]))
    last_line = txt.rstrip().split("\n")[-1]
    if not END_OK.search(last_line):
        f["ends_without_punct"] += 1
        if len(ex["ends_" + c["lang"]]) < 10:
            ex["ends_" + c["lang"]].append((cid, last_line[-140:]))
    if last_line.rstrip().endswith("?"):
        f["ends_with_question"] += 1
        if len(ex["ends_q"]) < 15:
            ex["ends_q"].append((cid, last_line[-160:]))
    if FIG.search(txt):
        f["fig_table_ref"] += 1
    last_head = (c.get("heading") or "").split(" > ")[-1].split(" / ")[-1].strip()
    if METHOD_LAST.match(last_head):
        f["method_section"] += 1
        if len(ex["method"]) < 15:
            ex["method"].append((cid, c.get("heading", "")[:120]))
    # heading repeated inside text (redundant in passage)
    if last_head and len(last_head) > 6 and txt.lstrip().startswith(last_head):
        f["heading_repeated_in_text"] += 1
    det = detect_lang(txt)
    if det != c["lang"]:
        f["lang_mismatch"] += 1
        if len(ex["lang_mismatch"]) < 12:
            ex["lang_mismatch"].append((cid, c["lang"], det, txt[:120]))

R["by_source"] = {s: {**{k: v for k, v in flags[s].items()},
                      "chars": quantiles(per_src[s]["chars"], (0, 5, 50, 95, 100)),
                      "passage_chars": quantiles(per_src[s]["passage_chars"], (50, 95, 100))} for s in flags}
allc = [c["chars"] for c in chunks.values()]
R["chars_all"] = quantiles(allc, (0, 5, 25, 50, 75, 95, 99, 100))
R["passage_all"] = quantiles([c.get("passage_chars") or 0 for c in chunks.values()], (50, 95, 99, 100))
R["totals"] = dict(sum((flags[s] for s in flags), Counter()))
R["examples"] = ex

# chunks per document (unique docs)
cpd = list(per_doc.values())
R["chunks_per_doc"] = quantiles(cpd, (0, 25, 50, 75, 90, 99, 100))
R["docs_single_chunk"] = sum(1 for v in cpd if v == 1)
R["docs_ge_20"] = sum(1 for v in cpd if v >= 20)
R["docs_at_40"] = sum(1 for v in cpd if v >= 40)
by_src_docs = defaultdict(list)
for did, n in per_doc.items():
    by_src_docs[docs[did]["source"] if did in docs else "?"].append(n)
R["chunks_per_doc_by_source"] = {s: quantiles(v, (50, 90, 100)) for s, v in by_src_docs.items()}


# overlap between consecutive chunks of the same document
def overlap(a, b, max_len=400):
    best = 0
    for k in range(20, min(len(a), len(b), max_len) + 1):
        if a[-k:] == b[:k]:
            best = k
    return best


def seq(cid):
    return int(cid.rsplit("#", 1)[1])


by_doc = defaultdict(list)
for cid, c in chunks.items():
    by_doc[c["doc_id"]].append(c)
pairs = ov = 0
ov_len = []
for did, lst in by_doc.items():
    lst.sort(key=lambda c: seq(c["id"]))
    for a, b in zip(lst, lst[1:]):
        if seq(b["id"]) != seq(a["id"]) + 1:
            continue
        pairs += 1
        k = overlap(a["text"], b["text"])
        if k:
            ov += 1
            ov_len.append(k)
R["adjacent_pairs"] = pairs
R["adjacent_pairs_with_overlap"] = ov
R["overlap_len"] = quantiles(ov_len, (50, 95, 100)) if ov_len else {}

# structure of documents: sections per doc and heading presence (processed docs)
sec = defaultdict(list)
for did, d in docs.items():
    n = sum(1 for s in d["sections"] if (s.get("text") or "").strip())
    sec[d["source"]].append(n)
R["sections_per_doc"] = {s: quantiles(v, (0, 50, 100)) for s, v in sec.items()}

# Q&A style documents (VI): question headings inside docs and whether the answer stays in the same chunk
QH = re.compile(r"\?\s*$")
qa_docs = [d for d in docs.values() if sum(1 for s in d["sections"] if QH.search((s.get("heading") or "").split(" > ")[-1])) >= 2]
R["qa_style_docs"] = {"n": len(qa_docs), "by_source": dict(Counter(d["source"] for d in qa_docs)),
                      "by_lang": dict(Counter(d["lang"] for d in qa_docs))}
# explicit question-answer blocks (consult format)
CONSULT = re.compile(r"(?:^|\n)\s*(?:hỏi|câu hỏi)\s*[:：]|(?:^|\n)\s*(?:trả lời|bác sĩ trả lời|đáp)\s*[:：]|khách hàng ẩn danh|"
                     r"chào bác sĩ|bác sĩ cho (?:em|tôi|cháu|mình) hỏi|xin chào bác sĩ", re.I)
consult_docs = [d for d in docs.values() if CONSULT.search(d.get("full_text") or "")]
R["consult_docs"] = {"n": len(consult_docs), "by_source": dict(Counter(d["source"] for d in consult_docs)),
                     "ids": sorted(d["id"] for d in consult_docs)[:80]}
dump(R, out_path)
print("ok", out_path)
