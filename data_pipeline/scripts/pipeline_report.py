"""
Thống kê toàn bộ quy trình dữ liệu cho báo cáo: crawl -> process -> chunk -> câu hỏi fine-tune.

Chỉ đọc dữ liệu đã có, không chạy crawl / process / stats và không sửa tệp nào trong data/.

Đầu vào (mặc định trong data_pipeline/data/):
    raw/<nguồn>/                         tệp gốc tải về khi crawl
    <nhóm>/<nguồn>.jsonl                 bài crawl của từng nguồn cho từng nhóm bệnh
    <nhóm>/processed/documents.jsonl     bài được giữ sau process
    <nhóm>/processed/rejected.jsonl      bài bị loại (lý do trong trường reason)
    <nhóm>/processed/process_report.json mục / đoạn bị bỏ khi process
    chunk_data/<nhóm>/chunks.jsonl       đoạn dùng để sinh câu hỏi (nếu không có thì dùng processed/chunks.jsonl)
    queries/<nhóm>/queries_*.jsonl       câu hỏi đã sinh (heading + LLM)

Cách chạy, trong thư mục data_pipeline/ với môi trường ảo đã kích hoạt (cần để nạp danh sách nguồn):
    python scripts/pipeline_report.py                      # in báo cáo Markdown ra màn hình
    python scripts/pipeline_report.py --out reports/        # ghi thêm pipeline_report.md và pipeline_report.json
    python scripts/pipeline_report.py --data <thư_mục_data>
"""
import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dental_data.sources import GROUPS, REGISTRY, label  # noqa: E402
from dental_data.topics import load_topics  # noqa: E402

STYLES = ["heading", "patient", "expert", "keyword", "scenario"]
QUERY_FILES = ["queries_heading.jsonl", "queries_llm.jsonl"]


# ---------------------------------------------------------------- đọc dữ liệu

def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def dir_size(path: Path) -> tuple[int, int]:
    """(số tệp, tổng số byte) trong một thư mục, tính cả thư mục con."""
    files = [p for p in path.rglob("*") if p.is_file()] if path.exists() else []
    return len(files), sum(p.stat().st_size for p in files)


def syllables(text: str) -> int:
    return len(re.findall(r"\w+", text))


def normalize(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def load(data: Path, topics) -> dict:
    out = {}
    for t in topics:
        processed = data / t.id / "processed"
        chunk_file = data / "chunk_data" / t.id / "chunks.jsonl"
        out[t.id] = {
            "name": t.name,
            "sources": list(t.sources),
            "crawled": {p.stem: read_jsonl(p) for p in sorted((data / t.id).glob("*.jsonl"))},
            "docs": read_jsonl(processed / "documents.jsonl"),
            "rejected": read_jsonl(processed / "rejected.jsonl"),
            "report": read_json(processed / "process_report.json"),
            "chunks": read_jsonl(chunk_file if chunk_file.exists() else processed / "chunks.jsonl"),
            "queries": [q for f in QUERY_FILES for q in read_jsonl(data / "queries" / t.id / f)],
        }
    return out


# ---------------------------------------------------------------- tính số liệu

def median(values) -> int | None:
    values = list(values)
    return round(statistics.median(values)) if values else None


def mean(values, digits: int = 1) -> float | None:
    values = list(values)
    return round(statistics.mean(values), digits) if values else None


def reject_reason(reason: str) -> str:
    """Gom lý do loại bài: "trùng với epmc-MED-123" -> "trùng lặp", "lạc đề (tiêu đề ...)" -> "lạc đề"."""
    reason = reason.split("(")[0].strip()
    return "trùng lặp" if reason.startswith("trùng") else reason


def source_stats(data: Path, groups: dict) -> dict:
    """Số liệu từng nguồn trên hợp các nhóm: một bài / đoạn có mặt ở nhiều nhóm chỉ tính một lần."""
    names = list(dict.fromkeys([*REGISTRY, *(s for g in groups.values() for s in g["crawled"])]))
    chunk_source = {c["id"]: c["source"] for g in groups.values() for c in g["chunks"]}
    out = {}
    for s in names:
        crawled = {d["id"] for g in groups.values() for d in g["crawled"].get(s, [])}
        docs = {d["id"]: d for g in groups.values() for d in g["docs"] if d["source"] == s}
        chunks = {c["id"]: c for g in groups.values() for c in g["chunks"] if c["source"] == s}
        rejected = {d["id"] for g in groups.values() for d in g["rejected"] if d.get("source") == s}
        queries = [q for g in groups.values() for q in g["queries"] if chunk_source.get(q["pos_id"]) == s]
        if not crawled and not docs:
            continue
        module = REGISTRY.get(s)
        n_files, n_bytes = dir_size(data / "raw" / s)
        out[s] = {
            "label": label(module) if module else s,
            "type": GROUPS.get(module.GROUP, module.GROUP) if module else None,
            "lang": sorted({d.get("lang", "?") for d in docs.values()}),
            "topics": [tid for tid, g in groups.items() if g["crawled"].get(s)],
            "raw_files": n_files, "raw_mb": round(n_bytes / 2**20, 1),
            "crawled_docs": len(crawled), "kept_docs": len(docs), "rejected_docs": len(rejected - set(docs)),
            "fulltext_docs": sum(bool(d.get("has_fulltext")) for d in docs.values()) if s == "europepmc" else None,
            "chunks": len(chunks), "chunks_vi": sum(c.get("lang") == "vi" for c in chunks.values()),
            "chars": sum(int(c.get("chars") or 0) for c in chunks.values()),
            "median_chunk_chars": median(int(c["chars"]) for c in chunks.values() if c.get("chars")),
            "queries": len(queries),
        }
    total = sum(v["chunks"] for v in out.values()) or 1
    for v in out.values():
        v["chunk_share"] = round(v["chunks"] / total, 4)
    return out


def topic_stats(groups: dict) -> dict:
    out = {}
    for tid, g in groups.items():
        chunks, queries, report = g["chunks"], g["queries"], g["report"]
        llm = [q for q in queries if q.get("method") == "llm"]
        covered = {q["pos_id"] for q in queries}
        per_chunk = Counter(q["pos_id"] for q in queries)
        out[tid] = {
            "name": g["name"],
            "sources_configured": len(g["sources"]),
            "sources_with_data": sum(bool(rows) for rows in g["crawled"].values()),
            "crawled_docs": sum(len(rows) for rows in g["crawled"].values()),
            "kept_docs": len(g["docs"]),
            "rejected_docs": len(g["rejected"]),
            "rejected_reasons": dict(Counter(reject_reason(d.get("reason", "")) for d in g["rejected"]).most_common()),
            "sections_dropped": report.get("sections_dropped", {}),
            "chunks_dropped": report.get("chunks_dropped", {}),
            "chunks": len(chunks),
            "chunks_vi": sum(c.get("lang") == "vi" for c in chunks),
            "chunks_en": sum(c.get("lang") == "en" for c in chunks),
            "chars": sum(int(c.get("chars") or 0) for c in chunks),
            "median_chunk_chars": median(int(c["chars"]) for c in chunks if c.get("chars")),
            "queries": len(queries),
            "queries_heading": len(queries) - len(llm),
            "queries_llm": len(llm),
            "lang_pairs": dict(Counter(q.get("lang_pair") for q in queries).most_common()),
            "styles": {s: sum(q.get("style") == s for q in queries) for s in STYLES},
            "chunks_with_queries": len(covered),
            "chunk_coverage": round(len(covered) / len(chunks), 4) if chunks else 0,
            "queries_per_covered_chunk": mean(per_chunk.values(), 2),
            "query_syllables_by_style": {s: mean(syllables(q["query"]) for q in queries if q.get("style") == s)
                                         for s in STYLES},
            "generators": dict(Counter(q.get("generator") for q in llm).most_common()),
        }
    return out


def query_overlap(groups: dict) -> dict:
    """Câu hỏi trùng nguyên văn (sau chuẩn hóa) trong một nhóm và giữa các nhóm. Giữa các nhóm: "same_chunk" là cùng
    trỏ một đoạn (đoạn có mặt ở nhiều nhóm), "other_chunk" là trỏ đoạn khác (nhãn mâu thuẫn nếu gộp các nhóm)."""
    by_text = defaultdict(list)
    for tid, g in groups.items():
        for q in g["queries"]:
            by_text[normalize(q["query"])].append((tid, q["pos_id"]))
    within = sum(len(v) - len({t for t, _ in v}) for v in by_text.values())
    cross = [v for v in by_text.values() if len({t for t, _ in v}) > 1]
    return {
        "unique_texts": len(by_text),
        "within_group_duplicates": within,
        "cross_group_texts": len(cross),
        "cross_group_same_chunk": sum(len({c for _, c in v}) == 1 for v in cross),
        "cross_group_other_chunk": sum(len({c for _, c in v}) > 1 for v in cross),
    }


def totals(groups: dict, sources: dict) -> dict:
    docs = {d["id"]: d for g in groups.values() for d in g["docs"]}
    chunks = {c["id"]: c for g in groups.values() for c in g["chunks"]}
    queries = [q for g in groups.values() for q in g["queries"]]
    return {
        "topics": len(groups),
        "sources_configured": len({s for g in groups.values() for s in g["sources"]}),
        "sources_with_data": len(sources),
        "raw_files": sum(v["raw_files"] for v in sources.values()),
        "raw_mb": round(sum(v["raw_mb"] for v in sources.values()), 1),
        "crawled_docs": sum(v["crawled_docs"] for v in sources.values()),
        "crawled_rows": sum(len(rows) for g in groups.values() for rows in g["crawled"].values()),
        "kept_docs": len(docs),
        "kept_docs_vi": sum(d.get("lang") == "vi" for d in docs.values()),
        "chunks": len(chunks),
        "chunks_vi": sum(c.get("lang") == "vi" for c in chunks.values()),
        "chunk_rows": sum(len(g["chunks"]) for g in groups.values()),
        "chars": sum(int(c.get("chars") or 0) for c in chunks.values()),
        "median_chunk_chars": median(int(c["chars"]) for c in chunks.values() if c.get("chars")),
        "queries": len(queries),
        "queries_llm": sum(q.get("method") == "llm" for q in queries),
        "queries_heading": sum(q.get("method") == "heading" for q in queries),
        "lang_pairs": dict(Counter(q.get("lang_pair") for q in queries).most_common()),
        "styles": {s: sum(q.get("style") == s for q in queries) for s in STYLES},
        "chunks_with_queries": len({q["pos_id"] for q in queries}),
    }


def compute(data: Path) -> dict:
    topics = load_topics()
    groups = load(data, topics)
    sources = source_stats(data, groups)
    return {"totals": totals(groups, sources), "by_source": sources, "by_topic": topic_stats(groups),
            "query_overlap": query_overlap(groups),
            "source_matrix": {s: {tid: [len(g["crawled"].get(s, [])), sum(d["source"] == s for d in g["docs"]),
                                        sum(c["source"] == s for c in g["chunks"])] for tid, g in groups.items()}
                              for s in sources}}


# ---------------------------------------------------------------- in báo cáo

def fmt(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:,.1f}".replace(",", " ")
    if isinstance(v, int):
        return f"{v:,}".replace(",", " ")
    return str(v)


def pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "–"


def table(head: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    return lines + ["| " + " | ".join(fmt(c) for c in r) + " |" for r in rows]


def to_markdown(r: dict) -> str:
    t, src, top, ov = r["totals"], r["by_source"], r["by_topic"], r["query_overlap"]
    tids = list(top)
    out = ["# Thống kê quy trình dữ liệu", "", "## 1. Tổng quan", ""]
    out += table(["Chỉ số", "Giá trị"], [
        ["Nhóm bệnh", t["topics"]],
        ["Nguồn được cấu hình / có dữ liệu", f"{t['sources_configured']} / {t['sources_with_data']}"],
        ["Tệp gốc tải về (raw)", f"{fmt(t['raw_files'])} tệp, {fmt(t['raw_mb'])} MB"],
        ["Bài crawl (không trùng / tổng theo nhóm)", f"{fmt(t['crawled_docs'])} / {fmt(t['crawled_rows'])}"],
        ["Bài giữ sau process (tiếng Việt)", f"{fmt(t['kept_docs'])} ({fmt(t['kept_docs_vi'])})"],
        ["Đoạn (không trùng / tổng theo nhóm)", f"{fmt(t['chunks'])} / {fmt(t['chunk_rows'])}"],
        ["Đoạn tiếng Việt", f"{fmt(t['chunks_vi'])} ({pct(t['chunks_vi'], t['chunks'])})"],
        ["Tổng ký tự / trung vị ký tự mỗi đoạn", f"{fmt(t['chars'])} / {fmt(t['median_chunk_chars'])}"],
        ["Câu hỏi (LLM + heading)", f"{fmt(t['queries'])} ({fmt(t['queries_llm'])} + {fmt(t['queries_heading'])})"],
        ["Cặp ngôn ngữ", ", ".join(f"{k} {fmt(v)}" for k, v in t["lang_pairs"].items())],
        ["Đoạn có câu hỏi", f"{fmt(t['chunks_with_queries'])} ({pct(t['chunks_with_queries'], t['chunks'])})"],
    ])
    out += ["", "## 2. Theo nguồn", ""]
    out += table(["Nguồn", "Loại", "Ngôn ngữ", "Nhóm", "Tệp raw", "MB", "Bài crawl", "Bài giữ", "Bài loại", "Đoạn",
                  "% đoạn", "Trung vị ký tự", "Câu hỏi"],
                 [[v["label"], v["type"], ",".join(v["lang"]), len(v["topics"]), v["raw_files"], v["raw_mb"],
                   v["crawled_docs"], v["kept_docs"], v["rejected_docs"], v["chunks"], f"{100 * v['chunk_share']:.1f}%",
                   v["median_chunk_chars"], v["queries"]] for v in src.values()])
    epmc = src.get("europepmc")
    if epmc and epmc["fulltext_docs"] is not None:
        out += ["", f"Europe PMC: {fmt(epmc['fulltext_docs'])} bài toàn văn, "
                    f"{fmt(epmc['kept_docs'] - epmc['fulltext_docs'])} bài chỉ có abstract."]
    out += ["", "## 3. Ma trận nguồn × nhóm (bài crawl / bài giữ / đoạn)", ""]
    out += table(["Nguồn", *tids], [[src[s]["label"], *("/".join(map(str, row[tid])) if row[tid][0] else "–"
                                                       for tid in tids)]
                                    for s, row in r["source_matrix"].items()])
    out += ["", "## 4. Theo nhóm bệnh: crawl và process", ""]
    out += table(["Nhóm", "Nguồn có dữ liệu", "Bài crawl", "Bài giữ", "Bài loại", "Lý do loại", "Đoạn", "Đoạn vi",
                  "Đoạn en", "Trung vị ký tự"],
                 [[tid, f"{v['sources_with_data']}/{v['sources_configured']}", v["crawled_docs"], v["kept_docs"],
                   v["rejected_docs"], ", ".join(f"{k} {n}" for k, n in v["rejected_reasons"].items()) or "–",
                   v["chunks"], v["chunks_vi"], v["chunks_en"], v["median_chunk_chars"]] for tid, v in top.items()])
    out += ["", "Mục và đoạn bị bỏ khi process:", ""]
    for tid, v in top.items():
        dropped = {**v["sections_dropped"], **v["chunks_dropped"]}
        out.append(f"- {tid}: " + ("; ".join(f"{k}: {fmt(n)}" for k, n in dropped.items()) or "–"))
    out += ["", "## 5. Theo nhóm bệnh: câu hỏi", ""]
    out += table(["Nhóm", "Câu hỏi", "LLM", "Heading", "vi-vi", "vi-en", *STYLES[1:], "Đoạn có câu hỏi", "Câu/đoạn"],
                 [[tid, v["queries"], v["queries_llm"], v["queries_heading"], v["lang_pairs"].get("vi-vi", 0),
                   v["lang_pairs"].get("vi-en", 0), *(v["styles"][s] for s in STYLES[1:]),
                   f"{fmt(v['chunks_with_queries'])} ({100 * v['chunk_coverage']:.0f}%)", v["queries_per_covered_chunk"]]
                  for tid, v in top.items()])
    out += ["", "Độ dài trung bình câu hỏi (âm tiết) theo kiểu câu:", ""]
    out += table(["Nhóm", *STYLES], [[tid, *(v["query_syllables_by_style"][s] for s in STYLES)]
                                     for tid, v in top.items()])
    out += ["", "## 6. Trùng lặp câu hỏi", ""]
    out += table(["Chỉ số", "Giá trị"], [
        ["Câu hỏi khác nhau (sau chuẩn hóa)", ov["unique_texts"]],
        ["Trùng trong cùng nhóm", ov["within_group_duplicates"]],
        ["Trùng giữa các nhóm, cùng đoạn", ov["cross_group_same_chunk"]],
        ["Trùng giữa các nhóm, khác đoạn (nhãn mâu thuẫn khi gộp)", ov["cross_group_other_chunk"]],
    ])
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(ROOT / "data"), help="thư mục data (mặc định data_pipeline/data)")
    ap.add_argument("--out", help="thư mục ghi pipeline_report.md và pipeline_report.json")
    args = ap.parse_args()
    if not REGISTRY:
        print("Cảnh báo: không nạp được crawler nào (thiếu thư viện?), tên và loại nguồn sẽ thiếu. "
              "Chạy trong môi trường ảo của data_pipeline.", file=sys.stderr)
    report = compute(Path(args.data))
    md = to_markdown(report)
    sys.stdout.reconfigure(encoding="utf-8")
    print(md)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "pipeline_report.md").write_text(md, encoding="utf-8")
        (out / "pipeline_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Đã ghi {out / 'pipeline_report.md'} và {out / 'pipeline_report.json'}")


if __name__ == "__main__":
    main()
