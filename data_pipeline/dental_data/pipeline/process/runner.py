"""Chạy bước process cho từng nhóm: đọc data/<nhóm>/<nguồn>.jsonl, ghép các bước, ghi data/<nhóm>/processed/."""
import argparse
import json
import statistics
from collections import Counter

from ...schema import now_iso
from ...settings import code_version, topic_processed_dir, topic_source_path
from ...sources import REGISTRY
from ...storage import export_flat_csv, read_jsonl, write_jsonl
from ...topics import TopicConfigError, ordered
from .casing import normalize_caps
from .chunk import chunk_doc, select_chunks
from .clean import clean_sections, prepare
from .dedup import dedup_chunks, dedup_docs
from .filtering import doc_topics, reject_reason, trim_off_topic_body, verified_topics

# Tham số xử lý và giá trị mặc định. Thứ tự ưu tiên: tham số dòng lệnh > mục [process] trong config/topics/<nhóm>.toml
# > giá trị ở đây.
DEFAULTS = {
    "max_chars": 1600,
    "min_chars": 400,
    "overlap": 200,
    "min_topic_hits": 2,
    "min_body_density": 5.0,
    "max_chunks_per_doc": 40,
    "keep_methods": False,
}
HELP = {
    "max_chars": "độ dài tối đa một đoạn (~350-450 token)",
    "min_chars": "mục ngắn hơn mức này được gộp với mục kế tiếp",
    "overlap": "số ký tự chồng lấn khi cắt một mục dài",
    "min_topic_hits": "Europe PMC: số lần tối thiểu abstract khớp từ khóa của nhóm để giữ bài khi tiêu đề không khớp "
                      "(1 lần nếu MeSH/keyword cũng khớp)",
    "min_body_density": "Europe PMC toàn văn, tiêu đề không khớp nhóm nào: thân bài nhắc nhóm ít hơn mức này "
                        "(lần / 10.000 ký tự) thì chỉ giữ abstract (0 = tắt)",
    "max_chunks_per_doc": "Europe PMC toàn văn: số đoạn tối đa mỗi bài (0 = không giới hạn)",
    "keep_methods": "giữ mục Methods của Europe PMC",
}
CHUNK_CSV_COLS = ["id", "disease_group","source", "lang", "topics", "title", "heading", "chars", "text", "embed_text", "url"]


def add_arguments(p):
    for key, default in DEFAULTS.items():
        flag = "--" + key.replace("_", "-")
        help_ = f"{HELP[key]} (mặc định {default}; ghi đè mục [process] của nhóm)"
        if isinstance(default, bool):
            p.add_argument(flag, action=argparse.BooleanOptionalAction, default=None, help=help_)
        else:
            p.add_argument(flag, type=type(default), default=None, help=help_)


def _valid(value, default) -> bool:
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return (isinstance(default, float) or isinstance(value, int)) and value >= 0


def resolve_params(topic, args) -> dict:
    """Tham số xử lý của một nhóm: DEFAULTS, ghi đè bởi mục [process] của nhóm, ghi đè bởi tham số dòng lệnh."""
    where = f"config/topics/{topic.id}.toml"
    cfg = topic.process
    if not isinstance(cfg, dict):
        raise TopicConfigError(f"{where}: process phải là mục [process], đang là {cfg!r}")
    unknown = sorted(set(cfg) - set(DEFAULTS))
    if unknown:
        raise TopicConfigError(f"{where}: [process] không có tham số {', '.join(unknown)} "
                               f"(có: {', '.join(DEFAULTS)})")
    for key, value in cfg.items():
        if not _valid(value, DEFAULTS[key]):
            raise TopicConfigError(f"{where}: [process] {key} = {value!r} không hợp lệ "
                                   f"(cần giá trị kiểu như {DEFAULTS[key]!r}, không âm)")
    cli = {k: getattr(args, k) for k in DEFAULTS if getattr(args, k, None) is not None}
    return {**DEFAULTS, **cfg, **cli}


def run(args, selected, topics):
    """Xử lý từng nhóm trong `selected`; `topics` (mọi nhóm) dùng để gắn nhãn đa nhóm cho tài liệu và đoạn."""
    params = {t.id: resolve_params(t, args) for t in selected}  # báo lỗi cấu hình trước khi chạy nhóm nào
    for t in selected:
        print(f"\n===== {t.id} / process =====")
        process_topic(t, topics, params[t.id])


def process_topic(topic, topics, params: dict):
    """Dựng lại toàn bộ data/<nhóm>/processed/ từ dữ liệu crawl của nhóm. Trả về thư mục kết quả, None nếu chưa có dữ
    liệu. Nguồn đọc theo thứ tự REGISTRY (nguồn tiếng Việt, chính thống trước): thứ tự ưu tiên khi khử trùng lặp đoạn."""
    docs, rejected = [], []
    sec_stats, n_in = Counter(), Counter()
    crawl_commits = {}
    for source in REGISTRY:
        path = topic_source_path(topic.id, source)
        if not path.exists():
            if source in topic.sources:
                print(f"[skip] chưa có {path} (chạy crawl {source} --topic {topic.id})")
            continue
        for raw in read_jsonl(path):
            n_in[source] += 1
            crawl_commits.setdefault(source, Counter())[raw.get("crawl_commit") or "(không rõ)"] += 1
            r = prepare(raw)
            r["disease_group"] = topic.id
            r["sections"] = clean_sections(r, params["keep_methods"], sec_stats)
            normalize_caps(r)
            r["topics"] = doc_topics(r, topics)
            reason = reject_reason(r, topic, topics, params["min_topic_hits"])
            if reason:
                rejected.append((r, reason))
                continue
            if r["source"] == "europepmc":
                r["topics"] = verified_topics(r, topics, params["min_topic_hits"])
            docs.append(r)
    if not n_in:
        print(f"[skip] {topic.id}: chưa có dữ liệu crawl")
        return None

    docs, dups = dedup_docs(docs)
    rejected += dups
    chunk_stats = Counter()
    for r in docs:
        r["topics"] = ordered(r["topics"], topics)
        if params["min_body_density"] and trim_off_topic_body(r, topics, params["min_body_density"]):
            chunk_stats["bài chỉ giữ abstract (thân bài lạc đề)"] += 1
        r["full_text"] = "\n\n".join(f"## {s['heading']}\n{s['text']}" if s["heading"] else s["text"]
                                     for s in r["sections"])

    chunks = []
    for r in docs:
        doc_chunks = chunk_doc(r, topics, params["max_chars"], params["min_chars"], params["overlap"])
        chunks += select_chunks(r, doc_chunks, topics, params["max_chunks_per_doc"], chunk_stats)
    chunks, n_dup_chunks = dedup_chunks(chunks)

    out = topic_processed_dir(topic.id)
    write_jsonl(out / "documents.jsonl", docs)
    write_jsonl(out / "chunks.jsonl", chunks)
    write_jsonl(out / "rejected.jsonl", [
        {"id": r["id"], "source": r["source"], "title": r["title"], "url": r.get("url", ""),
         "topics": r["topics"], "query": r.get("query", ""), "reason": why} for r, why in rejected])
    export_flat_csv(out / "chunks.jsonl", CHUNK_CSV_COLS)

    report(n_in, docs, rejected, chunks, topics)
    print(f"[chunks] bỏ {n_dup_chunks} đoạn trùng"
          + "".join(f", {k} {v}" for k, v in chunk_stats.most_common()))
    print("[sections] đã bỏ: " + (", ".join(f"{k} {v}" for k, v in sec_stats.most_common()) or "không có"))
    chunk_stats["đoạn trùng nội dung"] = n_dup_chunks
    write_run_report(out / "process_report.json", topic, params, n_in, docs, rejected, chunks, topics, sec_stats,
                     chunk_stats, crawl_commits)
    print(f"[done] {topic.id}: {out}/documents.jsonl, chunks.jsonl (+ .csv), rejected.jsonl, process_report.json")
    return out


def _reasons(rejected) -> Counter:
    return Counter("trùng lặp" if why.startswith("trùng") else why.split(" (")[0] for _, why in rejected)


def report(n_in: Counter, docs: list[dict], rejected: list, chunks: list[dict], topics):
    kept_by = Counter(r["source"] for r in docs)
    rej_by = Counter(r["source"] for r, _ in rejected)
    print(f"\n{'nguồn':<14}{'đầu vào':>9}{'giữ':>7}{'loại':>7}{'đoạn':>8}{'ký tự/đoạn':>12}")
    for source in n_in:
        cs = [c for c in chunks if c["source"] == source]
        med = int(statistics.median(c["chars"] for c in cs)) if cs else 0
        print(f"{source:<14}{n_in[source]:>9}{kept_by[source]:>7}{rej_by[source]:>7}{len(cs):>8}{med:>12}")

    # một tài liệu / đoạn có thể mang nhãn của nhiều nhóm (vd. đoạn về ê buốt trong bài sâu răng)
    print(f"\n{'nhãn nhóm':<17}{'tài liệu':>10}{'đoạn':>8}{'đoạn TV gốc':>13}{'triệu ký tự':>13}")
    for t in topics:
        cs = [c for c in chunks if t.id in c["topics"]]
        print(f"{t.id:<17}{sum(t.id in r['topics'] for r in docs):>10}{len(cs):>8}"
              f"{sum(c['lang'] == 'vi' for c in cs):>13}{sum(c['chars'] for c in cs) / 1e6:>13.2f}")

    total = sum(c["chars"] for c in chunks)
    print(f"\n[chunks] {len(chunks)} đoạn, {total / 1e6:.2f} triệu ký tự")
    print("[rejected] " + (", ".join(f"{k} {v}" for k, v in _reasons(rejected).most_common()) or "không có"))


def write_run_report(path, topic, params, n_in, docs, rejected, chunks, topics, sec_stats, chunk_stats,
                     crawl_commits=None):
    """Số liệu từng bước của lần chạy này (kèm tham số, cấu hình nguồn của nhóm và phiên bản mã nguồn đã dùng để crawl
    và xử lý), để ghi nhật ký xử lý / phần Phương pháp của bài báo."""
    by_source = {}
    for s in n_in:
        cs = [c for c in chunks if c["source"] == s]
        by_source[s] = {"input_docs": n_in[s], "kept_docs": sum(r["source"] == s for r in docs),
                        "rejected_docs": sum(r["source"] == s for r, _ in rejected), "chunks": len(cs),
                        "chars": sum(c["chars"] for c in cs),
                        "median_chunk_chars": int(statistics.median(c["chars"] for c in cs)) if cs else 0}
    ep = [r for r in docs if r["source"] == "europepmc"]
    report_data = {
        "run_at": now_iso(),
        "topic": topic.id,
        "params": params,
        "params_from_config": dict(topic.process),
        "process_commit": code_version(),
        "crawl_commits": {s: dict(c) for s, c in (crawl_commits or {}).items()},
        "source_config": dict(topic.sources),
        "by_source": by_source,
        "europepmc": {"fulltext_docs": sum(bool(r.get("has_fulltext")) for r in ep),
                      "abstract_only_docs": sum(not r.get("has_fulltext") for r in ep),
                      "body_trimmed_docs": sum(bool(r.get("body_trimmed")) for r in ep)},
        "by_topic_label": {t.id: {"docs": sum(t.id in r["topics"] for r in docs),
                                  "chunks": sum(t.id in c["topics"] for c in chunks),
                                  "chunks_vi": sum(t.id in c["topics"] and c["lang"] == "vi" for c in chunks)}
                           for t in topics},
        "rejected_reasons": dict(_reasons(rejected)),
        "sections_dropped": dict(sec_stats),
        "chunks_dropped": dict(chunk_stats),
        "totals": {"docs": len(docs), "chunks": len(chunks), "chars": sum(c["chars"] for c in chunks)},
    }
    path.write_text(json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8")
