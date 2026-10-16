"""Inventory, structure, cleanliness and duplicate checks. Read-only.
Usage: python -I -X utf8 inventory.py <data_dir> <out_json>"""
import csv
import hashlib
import os
import re
import sys
import zlib
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402
from common import (TOPICS, crawl_files, detect_lang, dump, is_nfc, pct, processed_path, quantiles,  # noqa: E402
                    read_jsonl)

csv.field_size_limit(10**9)
data_dir, out_path = sys.argv[1], sys.argv[2]
R = {}

# ------------------------------------------------------------------ 1. crawl layer inventory
files = crawl_files(data_dir)
file_rows = []
docs_by_id = defaultdict(list)          # id -> list of (topic, record)
field_types = defaultdict(lambda: defaultdict(Counter))  # source -> field -> type counter
for topic, source, path in files:
    rows, err = read_jsonl(path)
    ids = [r.get("id") for r in rows]
    csv_path = path[:-6] + ".csv"
    csv_rows = None
    if os.path.exists(csv_path):
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            rd = csv.reader(f)
            header = next(rd, [])
            csv_rows = sum(1 for _ in rd)
    n_sections = sum(len(r.get("sections") or []) for r in rows)
    file_rows.append({"topic": topic, "source": source, "bytes": os.path.getsize(path), "rows": len(rows),
                      "parse_errors": err, "dup_ids_in_file": len(ids) - len(set(ids)),
                      "csv_rows": csv_rows, "sections": n_sections,
                      "nonempty_sections": sum(1 for r in rows for s in (r.get("sections") or []) if s.get("text"))})
    for r in rows:
        docs_by_id[r.get("id")].append((topic, r))
        for k, v in r.items():
            field_types[source][k][type(v).__name__] += 1
R["crawl_files"] = file_rows
R["crawl_totals"] = {"files": len(file_rows), "rows": sum(f["rows"] for f in file_rows),
                     "parse_errors": sum(f["parse_errors"] for f in file_rows),
                     "unique_ids": len(docs_by_id), "bytes": sum(f["bytes"] for f in file_rows)}
R["csv_header_example"] = header
R["field_types"] = {s: {k: dict(v) for k, v in d.items()} for s, d in field_types.items()}

REQUIRED = ["id", "source", "url", "title", "lang", "license", "topics", "sections", "full_text", "fetched_at",
            "crawl_commit"]
missing = defaultdict(Counter)
per_source = defaultdict(lambda: Counter())
lang_mismatch, multi_topic, text_diff_same_id = [], Counter(), []
fulltext_len = defaultdict(list)
fetched = []
commits = Counter()
licenses = defaultdict(Counter)
date_fields = defaultdict(Counter)
section_not_in_fulltext = Counter()
empty_docs = []
uniq = {}
for did, lst in docs_by_id.items():
    topics = sorted({t for t, _ in lst})
    multi_topic[len(topics)] += 1
    texts = {r.get("full_text", "") for _, r in lst}
    if len(texts) > 1:
        text_diff_same_id.append(did)
    t0, r = lst[0]
    uniq[did] = r
    src = r.get("source")
    per_source[src]["docs"] += 1
    ft = r.get("full_text") or ""
    per_source[src]["chars"] += len(ft)
    fulltext_len[src].append(len(ft))
    if src == "europepmc":
        per_source[src]["has_fulltext"] += bool(r.get("has_fulltext"))
    for k in REQUIRED:
        v = r.get(k)
        if v is None or v == "" or v == []:
            missing[src][k] += 1
    if not any((s.get("text") or "").strip() for s in r.get("sections") or []):
        empty_docs.append(did)
    det = detect_lang(ft[:20000])
    if det != r.get("lang"):
        lang_mismatch.append((did, r.get("lang"), det))
    fetched.append(r.get("fetched_at") or "")
    commits[r.get("crawl_commit") or "(none)"] += 1
    licenses[src][r.get("license") or "(none)"] += 1
    for k in ("year", "xml_date", "published", "date_published", "date", "updated", "pub_date"):
        if r.get(k):
            date_fields[src][k] += 1
    for s in r.get("sections") or []:
        tx = (s.get("text") or "").strip()
        if tx and tx[:200] not in ft:
            section_not_in_fulltext[src] += 1
R["per_source"] = {s: dict(c) for s, c in per_source.items()}
R["fulltext_len"] = {s: quantiles(v) for s, v in fulltext_len.items()}
R["missing_required"] = {s: dict(c) for s, c in missing.items() if c}
R["empty_docs"] = empty_docs
R["lang_mismatch"] = lang_mismatch[:50]
R["lang_mismatch_n"] = len(lang_mismatch)
R["multi_topic_ids"] = dict(multi_topic)
R["same_id_text_differs"] = text_diff_same_id
R["fetched_range"] = [min(f for f in fetched if f), max(fetched)]
R["crawl_commits"] = dict(commits)
R["licenses"] = {s: dict(c) for s, c in licenses.items()}
R["date_fields"] = {s: dict(c) for s, c in date_fields.items()}
R["section_text_not_in_fulltext"] = dict(section_not_in_fulltext)
R["lang_by_doc"] = dict(Counter(r.get("lang") for r in uniq.values()))
R["chars_by_lang"] = {l: sum(len(r.get("full_text") or "") for r in uniq.values() if r.get("lang") == l)
                      for l in ("vi", "en")}

# europepmc evidence profile
ep = [r for r in uniq.values() if r.get("source") == "europepmc"]
pt = Counter()
for r in ep:
    types = [t.lower() for t in r.get("publication_types") or []]
    if any("meta-analysis" in t for t in types):
        pt["meta-analysis"] += 1
    elif any("systematic review" in t for t in types):
        pt["systematic review"] += 1
    elif any("guideline" in t for t in types):
        pt["guideline"] += 1
    elif any("randomized controlled trial" in t for t in types):
        pt["RCT"] += 1
    elif any("clinical trial" in t for t in types):
        pt["clinical trial"] += 1
    elif any(t == "review" or "review" in t for t in types):
        pt["review"] += 1
    else:
        pt["khác"] += 1
years = Counter()
for r in ep:
    try:
        y = int(str(r.get("year"))[:4])
    except ValueError:
        continue
    years["<2010" if y < 2010 else ("2010-2014" if y < 2015 else ("2015-2019" if y < 2020 else "2020-2026"))] += 1
R["europepmc_pubtypes"] = dict(pt)
R["europepmc_years"] = dict(years)
R["europepmc_cited_by"] = quantiles([r.get("cited_by") or 0 for r in ep])
R["europepmc_license"] = dict(Counter(r.get("license") for r in ep).most_common(12))

# references section in crawl docs (before process removes them)
REF_HEAD = re.compile(r"tài liệu tham khảo|nguồn tham khảo|^tham khảo|references?\b|bibliography", re.I)
REF_INLINE = re.compile(r"(?:^|\n)\s*(?:nguồn|tham khảo|tài liệu tham khảo)\s*:", re.I)
refs = defaultdict(Counter)
for r in uniq.values():
    src = r["source"]
    has = any(REF_HEAD.search(s.get("heading") or "") for s in r.get("sections") or []) or bool(
        REF_INLINE.search(r.get("full_text") or ""))
    refs[src]["with_refs" if has else "without_refs"] += 1
R["reference_sections"] = {s: dict(c) for s, c in refs.items()}

# ------------------------------------------------------------------ 2. text hygiene (crawl full_text + chunks)
CHECKS = {
    "mojibake": re.compile("[ÃÄÆ][ -¿ŒœŠšŸŽžƒ"
                           "ˆ˜–—‘-„†-•…‰‹›€™]"
                           "|á[º»].|â€."),
    "replacement_char": re.compile("�"),
    "pdf_font_u01a3": re.compile("ƣ"),
    "control_chars": re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"),
    "zero_width": re.compile(r"[​-‏⁠﻿­]"),
    "html_tag": re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*(?:\s[^<>]{0,200})?/?>"),
    "html_entity": re.compile(r"&(?:[a-zA-Z]{2,8}|#\d{2,6}|#x[0-9a-fA-F]{2,6});"),
    "eth_for_dj": re.compile("[Ðð]"),
}
SPLIT_VI = re.compile(r"(?<!\w)(?:ng|nh|ch|tr|th|kh|ph|gi|qu|gh|[bcdđghklmnpqrstvx]) "
                      r"(?:[àáảãạâầấẩẫậăằắẳẵặèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ]\w*)", re.I)
BOILER = {
    "dat_lich_hotline": re.compile(r"đặt lịch|hotline|tổng đài|đăng ký (?:khám|tư vấn)|liên hệ (?:ngay|với chúng tôi|hotline|tổng đài|qua)", re.I),
    "so_dien_thoai": re.compile(r"(?<!\d)(?:1900|1800)[ .]?\d{3,4}(?:[ .]?\d{2,3})?(?!\d)|(?<!\d)0\d{2,3}[ .]\d{3,4}[ .]\d{3,4}(?!\d)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "quang_cao_san_pham": re.compile(r"thực phẩm bảo vệ sức khỏe|chịu trách nhiệm về chất lượng sản phẩm|khuyến mãi|giảm giá|ưu đãi", re.I),
    "website_app": re.compile(r"website|fanpage|zalo|tải ứng dụng|myvinmec|truy cập (?:trang|website)", re.I),
    "byline_tu_van": re.compile(r"bài viết được tư vấn chuyên môn|tham vấn y khoa|được tham vấn bởi", re.I),
    "xem_them": re.compile(r"(?:^|\n)\s*xem thêm\b|tìm hiểu thêm:", re.I),
    "en_web": re.compile(r"click here|subscribe|all rights reserved|cookie", re.I),
}
CITE = re.compile(r"\[\s*\d{1,3}(?:\s*[,–-]\s*\d{1,3})*\s*\]")
FIGREF = re.compile(r"\b(?:Table|Tables|Fig\.|Figs\.|Figure|Figures)\s*\d|\b(?:Bảng|Hình|Biểu đồ)\s*\d", re.I)


def hygiene(texts_by_src, label):
    res = {}
    examples = defaultdict(list)
    for src, items in texts_by_src.items():
        c = Counter()
        n = 0
        for key, txt, lang in items:
            n += 1
            for name, pat in CHECKS.items():
                if name == "eth_for_dj" and lang != "vi":
                    continue
                if pat.search(txt):
                    c[name] += 1
                    if len(examples[name]) < 6:
                        m = pat.search(txt)
                        examples[name].append((key, txt[max(0, m.start() - 60):m.end() + 60]))
            if not is_nfc(txt):
                c["non_nfc"] += 1
                if len(examples["non_nfc"]) < 6:
                    examples["non_nfc"].append((key, ""))
            if lang == "vi":
                m = SPLIT_VI.search(txt)
                if m:
                    c["split_diacritics"] += 1
                    if len(examples["split_diacritics"]) < 25:
                        examples["split_diacritics"].append((key, txt[max(0, m.start() - 40):m.end() + 40]))
            for name, pat in BOILER.items():
                m = pat.search(txt)
                if m:
                    c["boiler:" + name] += 1
                    if len(examples["boiler:" + name]) < 25:
                        examples["boiler:" + name].append((key, txt[max(0, m.start() - 100):m.end() + 100]))
            if CITE.search(txt):
                c["citation_brackets"] += 1
                if len(examples["citation_brackets"]) < 10:
                    m = CITE.search(txt)
                    examples["citation_brackets"].append((key, txt[max(0, m.start() - 60):m.end() + 30]))
            if FIGREF.search(txt):
                c["figure_table_ref"] += 1
                if len(examples["figure_table_ref"]) < 10:
                    m = FIGREF.search(txt)
                    examples["figure_table_ref"].append((key, txt[max(0, m.start() - 80):m.end() + 40]))
        res[src] = {"n": n, **c}
    return {"by_source": res, "examples": examples}


crawl_texts = defaultdict(list)
for did, r in uniq.items():
    crawl_texts[r["source"]].append((did, r.get("title", "") + "\n" + (r.get("full_text") or ""), r.get("lang")))
R["hygiene_crawl"] = hygiene(crawl_texts, "crawl")

# ------------------------------------------------------------------ 3. processed layer
proc = {}
chunks_all = {}           # (topic, id) -> chunk
chunk_by_hash_topics = defaultdict(set)
doc_rows = {}
for t in TOPICS:
    ch, e1 = read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))
    dc, e2 = read_jsonl(processed_path(data_dir, t, "documents.jsonl"))
    rj, e3 = read_jsonl(processed_path(data_dir, t, "rejected.jsonl"))
    with open(processed_path(data_dir, t, "chunks.csv"), encoding="utf-8-sig", newline="") as f:
        rd = csv.reader(f)
        chdr = next(rd, [])
        csv_n = sum(1 for _ in rd)
    bad = Counter()
    for c in ch:
        if c.get("chars") != len(c.get("text", "")):
            bad["chars_mismatch"] += 1
        if c.get("passage_chars") is not None and c.get("passage_chars") != len(c.get("passage", "")):
            bad["passage_chars_mismatch"] += 1
        if c.get("hash") != hashlib.sha1(c.get("text", "").encode("utf-8")).hexdigest()[:16]:
            bad["hash_mismatch"] += 1
        if not (c.get("text") or "").strip():
            bad["empty_text"] += 1
        if c.get("disease_group") != t:
            bad["disease_group_ne_folder"] += 1
        if t not in (c.get("topics") or []):
            bad["folder_topic_not_in_topics"] += 1
        for k in ("id", "doc_id", "source", "url", "lang", "license", "title", "text", "embed_text", "passage", "hash"):
            if not c.get(k):
                bad["missing:" + k] += 1
        chunks_all[(t, c["id"])] = c
        chunk_by_hash_topics[c["hash"]].add(t)
    ids = [c["id"] for c in ch]
    hashes = [c["hash"] for c in ch]
    doc_ids_in_chunks = {c["doc_id"] for c in ch}
    for d in dc:
        doc_rows[(t, d["id"])] = d
    proc[t] = {"chunks": len(ch), "chunks_csv_rows": csv_n, "chunks_csv_header": chdr, "documents": len(dc),
               "rejected": len(rj), "parse_errors": e1 + e2 + e3, "dup_chunk_ids": len(ids) - len(set(ids)),
               "dup_chunk_hash_in_topic": len(hashes) - len(set(hashes)),
               "docs_without_chunks": len({d["id"] for d in dc} - doc_ids_in_chunks),
               "docs_without_chunks_ids": sorted({d["id"] for d in dc} - doc_ids_in_chunks)[:20],
               "integrity": dict(bad),
               "rejected_reasons": dict(Counter(re.sub(r"\(.*", "", x.get("reason", "")).strip() for x in rj)),
               "chunk_fields": sorted(ch[0].keys()) if ch else [],
               "doc_fields": sorted(dc[0].keys()) if dc else [],
               "lang_chunks": dict(Counter(c["lang"] for c in ch)),
               "chars_vi": sum(c["chars"] for c in ch if c["lang"] == "vi"),
               "chars_en": sum(c["chars"] for c in ch if c["lang"] == "en"),
               "by_source_chunks": dict(Counter(c["source"] for c in ch)),
               "by_source_docs": dict(Counter(d["source"] for d in dc))}
R["processed"] = proc
R["unique_chunk_hashes"] = len(chunk_by_hash_topics)
R["unique_chunk_ids"] = len({cid for _, cid in chunks_all})
R["unique_processed_docs"] = len({did for _, did in doc_rows})
R["chunk_hash_in_n_topics"] = dict(Counter(len(v) for v in chunk_by_hash_topics.values()))

chunk_texts = defaultdict(list)
seen = set()
for (t, cid), c in chunks_all.items():
    if cid in seen:
        continue
    seen.add(cid)
    chunk_texts[c["source"]].append((cid, c["text"], c["lang"]))
R["hygiene_chunks"] = hygiene(chunk_texts, "chunks")

# admin / method headings that survived in chunks
ADMIN = re.compile(r"author.{0,3}s?.{0,2} contributions?|contributors?\b|consent for publication|availability of (?:data|supporting)"
                   r"|data availability|trial registration|prospero|registration|funding|conflicts? of interest|competing"
                   r"|acknowledg|abbreviations?|ethic|disclosure|tác giả liên (?:hệ|lạc)|đóng góp của (?:các )?tác giả|lời cảm ơn"
                   r"|orcid", re.I)
METHOD = re.compile(r"(?:^|> |\d\.?\s)(?:methods?|methodology|data collection and analysis|selection of studies|search (?:methods|strategy)"
                    r"|study design|statistical analys[ie]s|eligibility criteria|inclusion criteria|exclusion criteria"
                    r"|risk of bias|quality assessment|data extraction|materials? and methods?|methods? and materials?"
                    r"|đối tượng (?:và|-|–) phương pháp|phương pháp nghiên cứu|đối tượng nghiên cứu)\b", re.I)
admin_c, method_c = Counter(), Counter()
admin_ex, method_ex = [], []
done = set()
for (t, cid), c in chunks_all.items():
    if cid in done:
        continue
    done.add(cid)
    h = c.get("heading") or ""
    if ADMIN.search(h):
        admin_c[c["source"]] += 1
        if len(admin_ex) < 15:
            admin_ex.append((cid, h[:120], c["text"][:160]))
    if METHOD.search(h):
        method_c[c["source"]] += 1
        if len(method_ex) < 15:
            method_ex.append((cid, h[:120]))
R["admin_heading_chunks"] = dict(admin_c)
R["admin_examples"] = admin_ex
R["method_heading_chunks"] = dict(method_c)
R["method_examples"] = method_ex
_u = {}
for (t, cid), c in chunks_all.items():
    _u.setdefault(cid, c)
R["chunks_by_source_unique"] = dict(Counter(c["source"] for c in _u.values()))
R["chars_by_source_unique"] = {s: sum(c["chars"] for c in _u.values() if c["source"] == s)
                               for s in R["chunks_by_source_unique"]}
R["chunk_lang_unique"] = dict(Counter(c["lang"] for c in _u.values()))
R["chunk_chars_lang_unique"] = {l: sum(c["chars"] for c in _u.values() if c["lang"] == l) for l in ("vi", "en")}


# ------------------------------------------------------------------ 4. duplicates (exact + near) via MinHash/LSH
def norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s.lower())).strip()


def shingles(s, k):
    w = norm(s).split()
    if len(w) < k:
        return {" ".join(w)} if w else set()
    return {" ".join(w[i:i + k]) for i in range(len(w) - k + 1)}


rng = np.random.default_rng(20261015)
NPERM = 64
P = np.uint64(4294967311)
A = rng.integers(1, 2**31 - 1, NPERM, dtype=np.uint64)
B = rng.integers(0, 2**32 - 1, NPERM, dtype=np.uint64)


def minhash(sh):
    x = np.fromiter((zlib.crc32(s.encode("utf-8")) for s in sh), dtype=np.uint64, count=len(sh))
    return ((A[:, None] * x[None, :] + B[:, None]) % P).min(axis=1)


def near_dups(items, k, thr, bands=16):
    """items: list of (key, text). Returns verified pairs with jaccard >= thr."""
    sets = {}
    buckets = defaultdict(list)
    rows = NPERM // bands
    for key, txt in items:
        sh = shingles(txt, k)
        if len(sh) < 3:
            continue
        sets[key] = sh
        sig = minhash(list(sh))
        for b in range(bands):
            buckets[(b, sig[b * rows:(b + 1) * rows].tobytes())].append(key)
    cand = set()
    for lst in buckets.values():
        if 1 < len(lst) < 200:
            for i in range(len(lst)):
                for j in range(i + 1, len(lst)):
                    cand.add((lst[i], lst[j]) if lst[i] < lst[j] else (lst[j], lst[i]))
    out = []
    for a, b in cand:
        sa, sb = sets[a], sets[b]
        jac = len(sa & sb) / len(sa | sb)
        if jac >= thr:
            out.append((a, b, round(jac, 3)))
    return sorted(out, key=lambda x: (-x[2], x[0], x[1]))  # thứ tự ổn định giữa các lần chạy


# exact duplicate documents (different ids, same normalized text)
h2ids = defaultdict(list)
for did, r in uniq.items():
    h2ids[hashlib.sha1(norm(r.get("full_text") or "").encode()).hexdigest()].append(did)
R["exact_dup_doc_groups"] = [v for v in h2ids.values() if len(v) > 1]

doc_pairs = near_dups([(did, r.get("full_text") or "") for did, r in uniq.items()], 5, 0.8)
R["near_dup_docs_ge_0.8"] = {"n": len(doc_pairs), "pairs": doc_pairs[:60],
                             "cross_source": sum(1 for a, b, _ in doc_pairs if uniq[a]["source"] != uniq[b]["source"])}
doc_pairs_05 = near_dups([(did, r.get("full_text") or "") for did, r in uniq.items() if r.get("lang") == "vi"], 5, 0.5)
R["near_dup_vi_docs_ge_0.5"] = {"n": len(doc_pairs_05), "pairs": doc_pairs_05[:60]}

# near-duplicate chunks within each topic dataset
nd_chunk = {}
for t in TOPICS:
    items = [(cid, c["text"]) for (tt, cid), c in chunks_all.items() if tt == t]
    pairs = near_dups(items, 8, 0.7)
    src = {cid: chunks_all[(t, cid)] for cid, _ in items}
    same_doc = sum(1 for a, b, _ in pairs if src[a]["doc_id"] == src[b]["doc_id"])
    cross_src = sum(1 for a, b, _ in pairs if src[a]["source"] != src[b]["source"])
    nd_chunk[t] = {"chunks": len(items), "pairs": len(pairs), "same_doc": same_doc, "cross_source": cross_src,
                   "chunks_involved": len({x for a, b, _ in pairs for x in (a, b)}),
                   "examples": pairs[:15]}
R["near_dup_chunks_ge_0.7"] = nd_chunk

dump(R, out_path)
print("ok", out_path)
