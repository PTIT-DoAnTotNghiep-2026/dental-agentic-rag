"""Scope / relevance classification (D1-D5), coverage of aspects, question headings, terminology variants.
Read-only. Usage: python -I -X utf8 relevance.py <data_dir> <out_json>"""
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (ASPECTS, CODE, CORE, GROUPS, REL, TOPICS, TOPIC_OF, UMBRELLA_PD, classify, count,  # noqa: E402
                    crawl_files, dump, group_hits, pct, processed_path, read_jsonl)

data_dir, out_path = sys.argv[1], sys.argv[2]
R = {}

REGISTER = {
    "vinmec": "vi_pho_thong", "tamanh": "vi_pho_thong", "suckhoedoisong": "vi_pho_thong", "rhm-tphcm": "vi_pho_thong",
    "rhm-trunguong": "vi_pho_thong", "benhvienranghammatdn": "vi_pho_thong",
    "msd": "vi_chuyen_mon", "qd3108": "vi_chuyen_mon", "tapchiyhoctphcm": "vi_chuyen_mon",
    "nidcr": "en_pho_thong", "medlineplus": "en_pho_thong", "europepmc": "en_hoc_thuat",
}
R["register_map"] = REGISTER

# ------------------------------------------------------------------ load
crawl = {}
for t, s, p in crawl_files(data_dir):
    rows, _ = read_jsonl(p)
    for r in rows:
        crawl.setdefault(r["id"], r)
pdocs = {t: read_jsonl(processed_path(data_dir, t, "documents.jsonl"))[0] for t in TOPICS}
pchunks = {t: read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0] for t in TOPICS}


def body_of(doc):
    return "\n".join(f"{s.get('heading', '')}\n{s.get('text', '')}" for s in doc.get("sections") or [])


# ------------------------------------------------------------------ 1. document-level status, unique docs (processed)
uniq_proc = {}
for t in TOPICS:
    for d in pdocs[t]:
        uniq_proc.setdefault(d["id"], d)
cls = {did: classify(d["title"], body_of(d)) for did, d in uniq_proc.items()}
status = Counter(c["status"] for c in cls.values())
R["doc_status_processed_unique"] = {"n": len(cls), **status}
R["doc_status_by_lang"] = {
    lang: dict(Counter(cls[did]["status"] for did, d in uniq_proc.items() if d["lang"] == lang)) for lang in ("vi", "en")}
R["doc_status_by_source"] = {
    s: dict(Counter(cls[did]["status"] for did, d in uniq_proc.items() if d["source"] == s))
    for s in sorted({d["source"] for d in uniq_proc.values()})}
prim = Counter(c["primary"] for c in cls.values() if c["primary"])
R["doc_primary_group_unique"] = dict(prim)
R["doc_primary_group_by_lang"] = {
    lang: dict(Counter(cls[did]["primary"] for did, d in uniq_proc.items() if d["lang"] == lang and cls[did]["primary"]))
    for lang in ("vi", "en")}
R["multi_group_combos"] = dict(Counter("+".join(sorted(c["groups"])) for c in cls.values() if c["status"] == "multi").most_common(15))
R["umbrella_only_docs"] = sum(1 for c in cls.values() if c.get("umbrella_only"))
sup = [(did, uniq_proc[did]["source"], uniq_proc[did]["title"][:110], {g: v for g, v in cls[did]["rel"].items() if v})
       for did, c in cls.items() if c["status"] == "supportive"]
R["supportive_docs"] = {"n": len(sup), "by_source": dict(Counter(x[1] for x in sup)), "list_vi": [x for x in sup if uniq_proc[x[0]]["lang"] == "vi"],
                        "examples_en": [x for x in sup if uniq_proc[x[0]]["lang"] == "en"][:40]}
R["out_of_scope_docs"] = [(did, uniq_proc[did]["source"], uniq_proc[did]["title"][:110]) for did, c in cls.items() if c["status"] == "out_of_scope"]
R["insufficient_docs"] = [(did, uniq_proc[did]["source"], uniq_proc[did]["title"][:110]) for did, c in cls.items() if c["status"] == "insufficient"]

# crawl layer status (unique ids, before processing)
cls_crawl = {did: classify(r["title"], body_of(r)) for did, r in crawl.items()}
R["doc_status_crawl_unique"] = {"n": len(cls_crawl), **Counter(c["status"] for c in cls_crawl.values())}


# ------------------------------------------------------------------ 2. folder agreement (documents in each topic folder)
def agreement(t, d, c):
    g = CODE[t]
    if c["primary"] == g:
        return "trong_tam"
    if g in c["groups"]:
        return "dong_trong_tam"
    if c["title_hits"][g] or c["body_hits"][g]:
        return "chi_nhac_toi"
    rel_key = {"D1": "D1", "D2": "D2D3", "D3": "D2D3", "D4": "D4", "D5": "D5"}[g]
    if c["rel"].get(rel_key) or (g in ("D2", "D3") and c["umbrella_pd"]):
        return "chi_yeu_to_lien_quan"
    return "khong_nhac"


agree = {}
agree_examples = defaultdict(list)
for t in TOPICS:
    a = {"all": Counter(), "vi": Counter(), "en": Counter()}
    for d in pdocs[t]:
        c = cls[d["id"]]
        k = agreement(t, d, c)
        a["all"][k] += 1
        a[d["lang"]][k] += 1
        if k in ("chi_nhac_toi", "chi_yeu_to_lien_quan", "khong_nhac") and d["lang"] == "vi":
            agree_examples[t].append((d["id"], k, d["title"][:100], c["primary"],
                                      {gg: c["body_hits"][gg] + c["title_hits"][gg] for gg in GROUPS if c["body_hits"][gg] + c["title_hits"][gg]}))
    agree[t] = {k: dict(v) for k, v in a.items()}
R["folder_agreement_docs"] = agree
R["folder_agreement_vi_examples"] = agree_examples

# cross-group dominance: documents in folder t whose primary is another group
dom = {}
for t in TOPICS:
    cnt = Counter()
    for d in pdocs[t]:
        c = cls[d["id"]]
        if c["primary"] and c["primary"] != CODE[t]:
            cnt[c["primary"]] += 1
    dom[t] = dict(cnt)
R["folder_docs_primary_other_group"] = dom


# ------------------------------------------------------------------ 3. chunk-level relevance
def chunk_text(c):
    return f"{c.get('heading', '')}\n{c['text']}"


REL_KEY = {"D1": "D1", "D2": "D2D3", "D3": "D2D3", "D4": "D4", "D5": "D5"}


def related_hits(text, g):
    n = count(REL[REL_KEY[g]], text)
    if g in ("D2", "D3"):
        n += count(UMBRELLA_PD, text)
    return n


ch_rel = {}
ch_examples = defaultdict(list)
for t in TOPICS:
    g = CODE[t]
    st = {"all": Counter(), "vi": Counter(), "en": Counter()}
    for c in pchunks[t]:
        txt = chunk_text(c)
        h = group_hits(txt)
        ht = group_hits(c["title"])
        lang = c["lang"]
        if h[g]:
            cat = "core_in_text"
        elif related_hits(txt, g):
            cat = "related_in_text"
        elif ht[g] or related_hits(c["title"], g):
            cat = "only_title"
        else:
            cat = "none"
        if cat == "none" and lang == "vi" and len(ch_examples[t]) < 8:
            ch_examples[t].append((c["id"], c["title"][:80], (c.get("heading") or "")[:60], c["text"][:140]))
        for bucket in ("all", lang):
            st[bucket]["n"] += 1
            st[bucket][cat] += 1
            if not any(h.values()):
                st[bucket]["text_mentions_no_group"] += 1
            others = max(v for k, v in h.items() if k != g)
            if others > h[g]:
                st[bucket]["other_group_dominates"] += 1
    ch_rel[t] = {k: dict(v) for k, v in st.items()}
R["chunk_relevance"] = ch_rel
R["chunk_none_examples_vi"] = ch_examples

# chunk label stats from pipeline field `topics`
lab = {}
for t in TOPICS:
    n = len(pchunks[t])
    multi = sum(1 for c in pchunks[t] if len(c.get("topics") or []) > 1)
    lab[t] = {"n": n, "multi_label": multi, "label_sizes": dict(Counter(len(c.get("topics") or []) for c in pchunks[t]))}
R["chunk_labels"] = lab

# ------------------------------------------------------------------ 4. register / audience mix per topic (chunks)
reg = {}
for t in TOPICS:
    cnt, chars = Counter(), Counter()
    for c in pchunks[t]:
        k = REGISTER.get(c["source"], "khac")
        cnt[k] += 1
        chars[k] += c["chars"]
    reg[t] = {"chunks": dict(cnt), "chars": dict(chars)}
R["register_by_topic"] = reg

# ------------------------------------------------------------------ 5. aspect coverage per topic
HEAD_LAST = re.compile(r"[^>]*$")
asp = {}
for t in TOPICS:
    g = CODE[t]
    a = defaultdict(Counter)
    docs_with = defaultdict(lambda: defaultdict(set))
    for c in pchunks[t]:
        lang = c["lang"]
        head = c.get("heading") or ""
        txt = chunk_text(c)
        mentions = group_hits(txt)[g] > 0 or group_hits(c["title"])[g] > 0
        for name, pat in ASPECTS.items():
            if pat.search(head):
                a[f"{lang}_heading"][name] += 1
                if mentions:
                    docs_with[f"{lang}_heading"][name].add(c["doc_id"])
            if pat.search(txt) and group_hits(txt)[g] > 0:
                a[f"{lang}_text_strict"][name] += 1
                docs_with[f"{lang}_text_strict"][name].add(c["doc_id"])
    asp[t] = {"chunks": {k: dict(v) for k, v in a.items()},
              "docs": {k: {n: len(s) for n, s in v.items()} for k, v in docs_with.items()}}
R["aspects"] = asp

# ------------------------------------------------------------------ 6. question-like headings (VI + EN)
QVI = re.compile(r"\?\s*$|^(?:hỏi|câu hỏi)\b|\blà gì\b|\bcó\b.*\bkhông\b|\btại sao\b|\bvì sao\b|\bnhư thế nào\b|"
                 r"\bthế nào\b|\bbao lâu\b|\bkhi nào\b|\bở đâu\b|\blàm sao\b|\blàm gì\b|\bcó nên\b|\bcó phải\b|\bnên\b.*\bgì\b",
                 re.I)
QEN = re.compile(r"\?\s*$|^(?:what|why|how|when|can|should|is|are|do|does|who|which)\b", re.I)


def qtype(h):
    hl = h.lower()
    if re.search(r"là gì|what (?:is|are)|nghĩa là", hl):
        return "khai_niem"
    if re.search(r"tại sao|vì sao|nguyên nhân|why|do đâu", hl):
        return "nguyen_nhan"
    if re.search(r"khi nào|when|lúc nào|bao giờ", hl):
        return "khi_nao"
    if re.search(r"như thế nào|thế nào|làm sao|cách|how|làm gì|nên làm", hl):
        return "cach_lam"
    if re.search(r"bao lâu|how long|mấy lần|bao nhiêu", hl):
        return "tan_suat_thoi_gian"
    if re.search(r"có .*không|có nên|có phải|can |should |is |are |do |does ", hl):
        return "co_khong"
    return "khac"


qh = {}
for t in TOPICS:
    seen = set()
    cnt = Counter()
    types = Counter()
    ex = []
    for d in pdocs[t]:
        for s in d.get("sections") or []:
            h = (s.get("heading") or "").split(" > ")[-1].strip()
            if not h or (d["id"], h) in seen:
                continue
            pat = QVI if d["lang"] == "vi" else QEN
            if pat.search(h) and len(h) < 160:
                seen.add((d["id"], h))
                cnt[d["lang"]] += 1
                if d["lang"] == "vi":
                    types[qtype(h)] += 1
                    if len(ex) < 12:
                        ex.append(h)
    qh[t] = {"by_lang": dict(cnt), "vi_types": dict(types), "vi_examples": ex}
R["question_headings"] = qh

# ------------------------------------------------------------------ 7. terminology / orthography variants (VI chunks, unique)
uniq_vi = {}
for t in TOPICS:
    for c in pchunks[t]:
        if c["lang"] == "vi":
            uniq_vi.setdefault(c["id"], c)
VARIANTS = {
    "viêm lợi": r"viêm lợi(?! trùm)", "viêm nướu": r"viêm nướu(?! trùm)",
    "viêm quanh răng": r"viêm quanh răng", "viêm nha chu": r"viêm nha chu", "nha chu viêm": r"nha chu viêm",
    "ê buốt": r"ê buốt", "ê răng": r"ê răng", "nhạy cảm ngà": r"nhạy cảm ngà", "quá cảm ngà": r"quá cảm ngà",
    "răng nhạy cảm": r"răng (?:bị )?nhạy cảm",
    "cao răng": r"cao răng", "vôi răng": r"vôi răng",
    "hôi miệng": r"hôi miệng", "hơi thở có mùi/hôi": r"hơi thở (?:có mùi|hôi)",
    "fluor": r"fluor(?!ide)", "fluoride": r"fluoride", "flo": r"\bflo\b", "florua": r"florua",
    "tủy (dấu ở u)": r"tủy", "tuỷ (dấu ở y)": r"tuỷ", "hóa": r"hóa", "hoá": r"hoá", "khỏe": r"khỏe", "khoẻ": r"khoẻ",
}
var = {}
for name, p in VARIANTS.items():
    pat = re.compile(r"(?<!\w)" + p + r"(?!\w)", re.I)
    chunks_with = [c for c in uniq_vi.values() if pat.search(c["text"])]
    var[name] = {"chunks": len(chunks_with), "sources": len({c["source"] for c in chunks_with})}
R["vi_variants"] = var
R["vi_unique_chunks"] = len(uniq_vi)
mixed_docs = Counter()
for did in {c["doc_id"] for c in uniq_vi.values()}:
    txt = " ".join(c["text"] for c in uniq_vi.values() if c["doc_id"] == did)
    if re.search(r"(?<!\w)tủy", txt) and re.search(r"(?<!\w)tuỷ", txt):
        mixed_docs["tủy+tuỷ cùng bài"] += 1
R["vi_mixed_spelling_docs"] = dict(mixed_docs)

# ------------------------------------------------------------------ 8. size per group: documents, chunks, chars, sources
size = {}
for t in TOPICS:
    docs = pdocs[t]
    ch = pchunks[t]
    by_src = Counter(c["source"] for c in ch)
    top_src, top_n = by_src.most_common(1)[0]
    size[t] = {"docs": len(docs), "docs_vi": sum(1 for d in docs if d["lang"] == "vi"),
               "docs_en": sum(1 for d in docs if d["lang"] == "en"),
               "chunks": len(ch), "chunks_vi": sum(1 for c in ch if c["lang"] == "vi"),
               "chunks_en": sum(1 for c in ch if c["lang"] == "en"),
               "chars": sum(c["chars"] for c in ch), "chars_vi": sum(c["chars"] for c in ch if c["lang"] == "vi"),
               "sources": len(by_src), "sources_vi": len({c["source"] for c in ch if c["lang"] == "vi"}),
               "top_source": top_src, "top_source_share": pct(top_n, len(ch)),
               "epmc_docs_top10pct_chunk_share": None}
    # concentration: share of chunks from top 10% EPMC docs
    per_doc = Counter(c["doc_id"] for c in ch if c["source"] == "europepmc")
    vals = sorted(per_doc.values(), reverse=True)
    k = max(1, len(vals) // 10)
    size[t]["epmc_docs_top10pct_chunk_share"] = pct(sum(vals[:k]), sum(vals)) if vals else 0
    size[t]["epmc_docs_at_cap_40"] = sum(1 for v in vals if v >= 40)
    size[t]["epmc_single_chunk_docs"] = sum(1 for v in vals if v == 1)
R["size_by_topic"] = size

# docs present in folder but whose primary focus (VI) lies elsewhere -> list for manual reading
dump(R, out_path)
print("ok", out_path)
