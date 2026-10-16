"""Additional read-only metrics for coverage, provenance and balance."""
import os, re, sys, json
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, CODE, CORE, classify, read_jsonl, processed_path, crawl_files, dump, group_hits, pct
data_dir, out = sys.argv[1], sys.argv[2]
F = re.I | re.U
R = {}
REG = {"vinmec": "vi_pho_thong", "tamanh": "vi_pho_thong", "suckhoedoisong": "vi_pho_thong", "rhm-tphcm": "vi_pho_thong",
       "rhm-trunguong": "vi_pho_thong", "benhvienranghammatdn": "vi_pho_thong", "msd": "vi_chuyen_mon", "qd3108": "vi_chuyen_mon",
       "tapchiyhoctphcm": "vi_chuyen_mon", "nidcr": "en_pho_thong", "medlineplus": "en_pho_thong", "europepmc": "en_hoc_thuat"}
AUTH = {"qd3108": "huong_dan_nha_nuoc", "nidcr": "co_quan_y_te_cong", "medlineplus": "co_quan_y_te_cong", "msd": "cam_nang_chuyen_mon",
        "europepmc": "bai_bao_binh_duyet", "tapchiyhoctphcm": "bai_bao_binh_duyet", "rhm-tphcm": "benh_vien_cong",
        "rhm-trunguong": "benh_vien_cong", "benhvienranghammatdn": "benh_vien_cong", "vinmec": "benh_vien_tu",
        "tamanh": "benh_vien_tu", "suckhoedoisong": "bao_suc_khoe"}
docs = {t: read_jsonl(processed_path(data_dir, t, "documents.jsonl"))[0] for t in TOPICS}
chunks = {t: read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0] for t in TOPICS}
# 1. folder-level auto status by lang (comparable with stratified sample)
fs = {}
for t in TOPICS:
    c = {"vi": Counter(), "en": Counter()}
    for d in docs[t]:
        body = "\n".join(f"{s.get('heading','')}\n{s.get('text','')}" for s in d["sections"])
        k = classify(d["title"], body)
        c[d["lang"]][k["status"]] += 1
    fs[t] = {l: dict(v) for l, v in c.items()}
R["folder_auto_status"] = fs
# 2. register & authority per topic (docs and chunks)
R["register_docs"] = {t: dict(Counter(REG[d["source"]] for d in docs[t])) for t in TOPICS}
R["authority_chunks"] = {t: dict(Counter(AUTH[c["source"]] for c in chunks[t])) for t in TOPICS}
R["authority_docs"] = {t: dict(Counter(AUTH[d["source"]] for d in docs[t])) for t in TOPICS}
# 3. europepmc years / fulltext per topic (crawl records hold year)
crawl = {}
for t, s, p in crawl_files(data_dir):
    for r in read_jsonl(p)[0]:
        crawl.setdefault(r["id"], r)
yrs = {}
for t in TOPICS:
    c = Counter(); ft = Counter()
    for d in docs[t]:
        if d["source"] != "europepmc":
            continue
        r = crawl.get(d["id"], {})
        try:
            y = int(str(r.get("year"))[:4])
        except ValueError:
            y = None
        c["<2010" if y and y < 2010 else ("2010-2014" if y and y < 2015 else ("2015-2019" if y and y < 2020 else ("2020+" if y else "?")))] += 1
        ft["fulltext" if r.get("has_fulltext") else "abstract"] += 1
    yrs[t] = {"years": dict(c), "fulltext": dict(ft)}
R["epmc_by_topic"] = yrs
# 4. date availability for chunks (doc-level year available?)
date_src = {"europepmc", "tapchiyhoctphcm", "medlineplus", "qd3108"}  # qd3108: decision dated 2015 (document-level)
R["chunks_with_pub_date"] = {t: pct(sum(1 for c in chunks[t] if c["source"] in date_src), len(chunks[t])) for t in TOPICS}
R["vi_lay_chunks_without_date"] = {t: sum(1 for c in chunks[t] if REG[c["source"]] == "vi_pho_thong") for t in TOPICS}
# 5. expert attribution lines in crawl VI web docs
BY = re.compile(r"tư vấn chuyên môn|tham vấn (?:y khoa|chuyên môn)|chia sẻ của (?:bác sĩ|BS|ThS|TS|PGS|TTND|CKI)|(?:bác sĩ|BS\.?|ThS\.?|TS\.?|PGS\.?|CKI|CKII)\s+[A-ZĐ][a-zà-ỹ]+\s+[A-ZĐ]", re.U)
att = Counter(); tot = Counter()
att_proc = Counter()
procdocs = {}
for t in TOPICS:
    for d in docs[t]:
        procdocs.setdefault(d["id"], d)
for did, r in crawl.items():
    if REG.get(r["source"]) == "vi_pho_thong":
        tot[r["source"]] += 1
        if BY.search(r.get("full_text") or ""):
            att[r["source"]] += 1
        p = procdocs.get(did)
        if p and BY.search("\n".join(s["text"] for s in p["sections"])):
            att_proc[p["source"]] += 1
R["expert_attribution_crawl"] = {s: f"{att[s]}/{tot[s]}" for s in tot}
R["expert_attribution_processed"] = {s: f"{att_proc[s]}/{tot[s]}" for s in tot}
# 6. specific aspects (VI / EN chunks)
SPEC = {
    "D3_khac_biet_voi_D2": ("D3", r"phân biệt|khác nhau|khác biệt|so với|giai đoạn|tiến triển (?:thành|sang)|chuyển (?:thành|sang)|differ\w*|distinguish\w*|progress\w* (?:to|into)|stage", "D2"),
    "D4_tac_nhan_kich_thich": ("D4", r"nóng|lạnh|chua|ngọt|gió|không khí|chải răng|cold|hot|sweet|acid\w*|air|thermal|tactile|evaporative", None),
    "D4_bien_phap_giam": ("D4", r"kem (?:đánh|chải) răng|kem chống|potassium nitrate|kali nitrat|stannous|fluor\w*|vecni|véc ni|varnish|lông mềm|desensiti\w*|toothpaste|dentifrice", None),
    "D4_phan_biet_dau_rang": ("D4", r"(?:viêm tủy|viêm tuỷ|đau răng|nứt răng|pulpitis|toothache|crack\w*)", None),
    "D5_lam_sach_luoi": ("D5", r"lưỡi|tongue", None),
    "D5_khi_nao_kham": ("D5", r"khi nào|nên đi khám|cần đi khám|gặp (?:nha sĩ|bác sĩ)|đến (?:gặp )?(?:nha sĩ|bác sĩ|cơ sở)|see (?:a|your) dentist|consult", None),
    "D1_che_do_an_duong": ("D1", r"đường|ngọt|bánh kẹo|ăn vặt|sugar\w*|sweet\w*|diet\w*|snack\w*", None),
    "D2_dau_hieu_chay_mau": ("D2", r"chảy máu|sưng|đỏ|bleed\w*|swell\w*|red\w*", None),
}
spec = {}
for name, (g, cue, g2) in SPEC.items():
    pat = re.compile(cue, F)
    res = {}
    for lang in ("vi", "en"):
        n_ch, ds = 0, set()
        seen = set()
        for t in TOPICS:
            for c in chunks[t]:
                if c["lang"] != lang or c["id"] in seen:
                    continue
                seen.add(c["id"])
                txt = c["heading"] + "\n" + c["text"]
                h = group_hits(txt)
                if h[g] and pat.search(txt) and (g2 is None or h[g2]):
                    n_ch += 1
                    ds.add(c["doc_id"])
        res[lang] = f"{n_ch} đoạn / {len(ds)} bài"
    spec[name] = res
R["specific_aspects"] = spec
dump(R, out)
print(json.dumps(R, ensure_ascii=False, indent=0)[:7000])
