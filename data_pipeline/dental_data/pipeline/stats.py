"""
Thống kê mô tả kho đã xử lý (data/<nhóm>/processed/ của mọi nhóm) và vẽ hình cho luận văn / bài báo.

Đầu ra:
    data/corpus_stats.json      số liệu (theo nguồn, nhóm, loại bài, năm, giấy phép, độ dài đoạn) và ma trận nguồn x
                                nhóm: mỗi nguồn có trong config/sources/ (hoặc còn dữ liệu) với từng nhóm bệnh
    docs/figures/*.png, *.pdf   hình 1-4 (PDF là ảnh vector để chèn vào bài báo)

Ô của ma trận nguồn x nhóm (status):
    ok            nhóm dùng nguồn và đã có dữ liệu
    missing       có mục [<nhóm>] trong config/sources/<nguồn>.toml nhưng chưa có data/<nhóm>/<nguồn>.jsonl
    empty         đã crawl nhưng không bài nào (hoặc không bài nào qua bước process)
    unconfigured  còn data/<nhóm>/<nguồn>.jsonl nhưng nhóm không còn trong cấu hình của nguồn
    off           nhóm không dùng nguồn

Cần matplotlib (chỉ cho phần vẽ hình): pip install matplotlib
"""
import json
import statistics
from collections import Counter

from ..schema import now_iso
from ..settings import DATA_DIR, ROOT, topic_processed_dir, topic_source_path
from ..sources import GROUPS, REGISTRY, label
from ..storage import read_jsonl
from ..topics import load_topics

FIG_DIR = ROOT / "docs" / "figures"
YEAR_BINS = [(0, 2009, "<2010"), (2010, 2014, "2010–2014"), (2015, 2019, "2015–2019"), (2020, 2024, "2020–2024"),
             (2025, 9999, "2025–2026")]
PUB_TYPES = ["Meta-analysis", "Systematic review", "Guideline", "RCT / clinical trial", "Review"]

# Bảng màu phân loại đã kiểm tra (CVD / độ sáng), thứ tự cố định; chữ dùng màu mực, không dùng màu chuỗi
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
SURFACE, INK, INK_2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
# Thang tuần tự một sắc (xanh, nhạt -> đậm) cho độ lớn trên heatmap
SEQUENTIAL = ["#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"]


def pub_type(d: dict) -> str:
    p = " ".join(d.get("publication_types") or []).lower()
    if "meta" in p:
        return "Meta-analysis"
    if "systematic" in p:
        return "Systematic review"
    if "guideline" in p or "practice" in p:
        return "Guideline"
    if "random" in p or "clinical trial" in p:
        return "RCT / clinical trial"
    return "Review"


def year_bin(d: dict) -> str:
    y = int(d["year"]) if str(d.get("year", "")).isdigit() else 0
    return next(label for lo, hi, label in YEAR_BINS if lo <= y <= hi)


def group_labels(registry: dict) -> dict:
    """Loại nguồn (GROUP) -> các nhóm trên Hình 1, kèm tên các nguồn thuộc loại đó: "Tiếng Việt (QĐ 3108, MSD)".
    Loại "article" tách thành toàn văn / chỉ abstract. Loại chưa có nguồn nào thì không có nhóm."""
    out = {}
    for group, name in GROUPS.items():
        members = ", ".join(label(m) for m in registry.values() if m.GROUP == group)
        if not members:
            continue
        if group == "article":
            out[group] = [f"{name} toàn văn ({members})", f"{name} chỉ abstract ({members})"]
        else:
            out[group] = [f"{name} ({members})"]
    return out


GROUP_LABELS = group_labels(REGISTRY)
CHUNK_GROUPS = [g for labels in GROUP_LABELS.values() for g in labels]


def chunk_group(c: dict, docs: dict) -> str:
    module = REGISTRY.get(c["source"])
    labels = GROUP_LABELS[module.GROUP] if module else ["(nguồn không còn crawler)"]
    if len(labels) == 2:
        return labels[0] if docs[c["doc_id"]].get("has_fulltext") else labels[1]
    return labels[0]


def load_processed(topics) -> dict:
    """{id nhóm: (documents, chunks)} của các nhóm đã chạy process."""
    out = {}
    for t in topics:
        d = topic_processed_dir(t.id)
        if (d / "chunks.jsonl").exists():
            out[t.id] = (read_jsonl(d / "documents.jsonl"), read_jsonl(d / "chunks.jsonl"))
    return out


def count_crawled(topics) -> dict:
    """{(id nhóm, nguồn): số tài liệu trong data/<nhóm>/<nguồn>.jsonl} cho mọi file đang có (kể cả file rỗng)."""
    names = list(dict.fromkeys([*REGISTRY, *(s for t in topics for s in t.sources)]))
    out = {}
    for t in topics:
        for name in names:
            path = topic_source_path(t.id, name)
            if path.exists():
                with path.open(encoding="utf-8") as f:
                    out[(t.id, name)] = sum(1 for line in f if line.strip())
    return out


def source_names(topics, processed: dict, crawled: dict) -> list[str]:
    """Nguồn có trong config/sources/ của ít nhất một nhóm, hoặc còn dữ liệu; theo thứ tự REGISTRY, nguồn không còn
    crawler xếp cuối."""
    found = {s for t in topics for s in t.sources} | {s for _, s in crawled}
    found |= {d["source"] for docs, _ in processed.values() for d in docs}
    return [s for s in REGISTRY if s in found] + sorted(found - set(REGISTRY))


def source_matrix(topics, processed: dict, crawled: dict) -> dict:
    """Ma trận nguồn x nhóm: mỗi ô gồm trạng thái (xem đầu module), số bài crawl, số bài giữ sau process, số đoạn, số
    đoạn tiếng Việt. kept / chunks là None nếu nhóm chưa chạy process."""
    cells = {}
    for s in source_names(topics, processed, crawled):
        cells[s] = {}
        for t in topics:
            n = crawled.get((t.id, s))
            docs, chunks = processed.get(t.id, (None, None))
            kept = None if docs is None else sum(d["source"] == s for d in docs)
            cs = None if chunks is None else [c for c in chunks if c["source"] == s]
            if s not in t.sources:
                status = "off" if not n and not kept else "unconfigured"
            elif n is None:
                status = "missing"
            elif n == 0 or kept == 0:
                status = "empty"
            else:
                status = "ok"
            cells[s][t.id] = {"status": status, "crawled": n, "kept": kept,
                              "chunks": None if cs is None else len(cs),
                              "chunks_vi": None if cs is None else sum(c["lang"] == "vi" for c in cs)}
    return {"sources": list(cells), "topics": [t.id for t in topics], "cells": cells}


def matrix_problems(matrix: dict) -> list[str]:
    """Các ô cần xử lý: nhóm được cấu hình mà chưa crawl, crawl mà không giữ được bài nào, dữ liệu thừa."""
    out = []
    for s, row in matrix["cells"].items():
        for tid, cell in row.items():
            where = f"{s} / {tid}"
            if cell["status"] == "missing":
                out.append(f"{where}: có trong cấu hình nhưng chưa crawl")
            elif cell["status"] == "empty":
                out.append(f"{where}: crawl được {cell['crawled']} bài nhưng không bài nào được giữ")
            elif cell["status"] == "unconfigured":
                out.append(f"{where}: có dữ liệu nhưng không còn trong cấu hình")
    return out


def source_details(topics, processed: dict, crawled: dict) -> dict:
    """Số liệu từng nguồn trên hợp các nhóm (một bài / đoạn có mặt ở nhiều nhóm chỉ tính một lần)."""
    docs = list({d["id"]: d for ds, _ in processed.values() for d in ds}.values())
    chunks = list({c["id"]: c for _, cs in processed.values() for c in cs}.values())
    out = {}
    for s in source_names(topics, processed, crawled):
        module = REGISTRY.get(s)
        ds = [d for d in docs if d["source"] == s]
        cs = [c for c in chunks if c["source"] == s]
        passages = [c["passage_chars"] for c in cs if "passage_chars" in c]
        out[s] = {
            "label": label(module) if module else s,
            "group": module.GROUP if module else None,
            "lang": sorted({d["lang"] for d in ds}),
            "configured_topics": [t.id for t in topics if s in t.sources],
            "crawled_rows": sum(n for (_, name), n in crawled.items() if name == s),
            "docs": len(ds),
            "chunks": len(cs),
            "chunks_vi": sum(c["lang"] == "vi" for c in cs),
            "chars": sum(c["chars"] for c in cs),
            "chunk_share": round(len(cs) / len(chunks), 4) if chunks else 0,
            "median_chunk_chars": statistics.median(c["chars"] for c in cs) if cs else None,
            "median_passage_chars": statistics.median(passages) if passages else None,
            "licenses": dict(Counter(d["license"] for d in ds).most_common(5)),
        }
    return out


def compute(topics, processed: dict, crawled: dict | None = None) -> dict:
    """Số liệu theo nhóm lấy từ dataset của chính nhóm đó; số liệu toàn kho tính trên hợp các nhóm (một bài có mặt ở
    nhiều nhóm chỉ tính một lần). `crawled`: kết quả count_crawled, cho ma trận nguồn x nhóm."""
    crawled = crawled or {}
    matrix = source_matrix(topics, processed, crawled)
    details = source_details(topics, processed, crawled)
    topics = [t for t in topics if t.id in processed]
    docs = list({d["id"]: d for t in topics for d in processed[t.id][0]}.values())
    chunks = list({c["id"]: c for t in topics for c in processed[t.id][1]}.values())
    by_id = {d["id"]: d for d in docs}
    n_chunks = Counter(c["doc_id"] for c in chunks)
    ep = [d for d in docs if d["source"] == "europepmc"]
    lengths = sorted(c["chars"] for c in chunks)

    def pct(q):
        return lengths[min(len(lengths) - 1, int(q * len(lengths)))]

    by_topic = {}
    for t in topics:
        td, tc = processed[t.id]
        by_topic[t.id] = {
            "name": t.name, "docs": len(td), "docs_single_topic": sum(d["topics"] == [t.id] for d in td),
            "docs_fulltext": sum(bool(d.get("has_fulltext")) for d in td), "chunks": len(tc),
            "chunks_vi": sum(c["lang"] == "vi" for c in tc), "chars": sum(c["chars"] for c in tc),
            "docs_by_source": dict(Counter(d["source"] for d in td)),
            "chunks_by_group": {g: sum(chunk_group(c, by_id) == g for c in tc) for g in CHUNK_GROUPS},
            "epmc_pub_types": dict(Counter(pub_type(d) for d in td if d["source"] == "europepmc")),
        }
    return {
        "generated_at": now_iso(),
        "totals": {"docs": len(docs), "chunks": len(chunks), "chars": sum(lengths),
                   "docs_vi": sum(d["lang"] == "vi" for d in docs), "chunks_vi": sum(c["lang"] == "vi" for c in chunks)},
        "by_source": details,
        "source_matrix": matrix,
        "by_topic": by_topic,
        "topics_per_doc": dict(sorted(Counter(len(d["topics"]) for d in docs).items())),
        "topics_per_chunk": dict(sorted(Counter(len(c["topics"]) for c in chunks).items())),
        "topic_pairs": dict(Counter("+".join(d["topics"]) for d in docs if len(d["topics"]) > 1).most_common(10)),
        "europepmc": {
            "docs": len(ep), "fulltext": sum(bool(d.get("has_fulltext")) for d in ep),
            "abstract_only": sum(not d.get("has_fulltext") for d in ep),
            "body_trimmed": sum(bool(d.get("body_trimmed")) for d in ep),
            "chunks_per_fulltext_doc_median": statistics.median(
                [n_chunks[d["id"]] for d in ep if d.get("has_fulltext")] or [0]),
            "pub_types": {p: sum(pub_type(d) == p for d in ep) for p in PUB_TYPES},
            "years": {label: sum(year_bin(d) == label for d in ep) for *_, label in YEAR_BINS},
            "pub_type_by_year": {label: {p: sum(year_bin(d) == label and pub_type(d) == p for d in ep)
                                         for p in PUB_TYPES} for *_, label in YEAR_BINS},
            "licenses": dict(Counter("abstract (bản quyền nhà xuất bản)" if d["license"].startswith("abstract")
                                     else d["license"] for d in ep).most_common()),
            "top_journals": dict(Counter(d.get("journal", "") for d in ep).most_common(10)),
        },
        "chunk_chars": {"p5": pct(.05), "p50": pct(.5), "p95": pct(.95), "max": lengths[-1],
                        "mean": round(statistics.mean(lengths))},
        "chunk_chars_all": lengths,
    }


def cell_text(cell: dict) -> str:
    """Ô của ma trận khi in: "<bài giữ>/<đoạn>"; nhóm chưa process thì "<số bài crawl> bài"."""
    if cell["status"] == "missing":
        return "chưa crawl"
    if cell["status"] == "off":
        return "–"
    if cell["status"] == "unconfigured":
        return f"{cell['crawled']} (thừa)"
    if cell["kept"] is None:
        return f"{cell['crawled']} bài"
    return f"{cell['kept']}/{cell['chunks']}"


def print_matrix(matrix: dict, details: dict):
    width = max([len(t) for t in matrix["topics"]] + [11]) + 2
    print("\n[nguồn x nhóm] ô = bài giữ / đoạn (cột tổng: bài, đoạn, đoạn TV duy nhất trên mọi nhóm)")
    print(f"{'nguồn':<22}" + "".join(f"{tid:>{width}}" for tid in matrix["topics"])
          + f"{'bài':>7}{'đoạn':>8}{'TV':>6}")
    for s, row in matrix["cells"].items():
        d = details[s]
        print(f"{s[:21]:<22}" + "".join(f"{cell_text(row[tid]):>{width}}" for tid in matrix["topics"])
              + f"{d['docs']:>7}{d['chunks']:>8}{d['chunks_vi']:>6}")
    for problem in matrix_problems(matrix):
        print(f"[warn] {problem}")


# ---------- Hình ----------

def _style(plt):
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK_2,
        "xtick.color": INK_2, "ytick.color": INK_2, "text.color": INK, "axes.facecolor": SURFACE,
        "figure.facecolor": SURFACE, "axes.spines.top": False, "axes.spines.right": False,
        "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False,
    })


def _save(fig, name: str) -> list[str]:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for ext in ("png", "pdf"):
        path = FIG_DIR / f"{name}.{ext}"
        fig.savefig(path, dpi=300, bbox_inches="tight")
        out.append(str(path))
    return out


def stacked_barh(plt, rows: list[str], series: list[str], values: dict, title: str, xlabel: str, name: str,
                 notes: dict | None = None):
    """Thanh ngang chồng; khe 2px màu nền giữa các đoạn, tổng ghi ở cuối thanh."""
    fig, ax = plt.subplots(figsize=(7.2, 0.45 * len(rows) + 1.6))
    left = [0] * len(rows)
    for i, s in enumerate(series):
        vals = [values[r][s] for r in rows]
        ax.barh(rows, vals, left=left, height=0.6, color=SERIES[i], edgecolor=SURFACE, linewidth=1.5, label=s)
        left = [a + b for a, b in zip(left, vals)]
    xmax = max(left)
    for y, total in enumerate(left):
        label = f"{total:,}".replace(",", ".") + (f"  ({notes[rows[y]]})" if notes else "")
        ax.text(total + xmax * 0.01, y, label, va="center", fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, xmax * (1.3 if notes else 1.12))
    ax.set_xlabel(xlabel)
    ax.xaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.set_title(title)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18 - 0.02 * (6 - len(rows))), ncol=2, fontsize=8)
    paths = _save(fig, name)
    plt.close(fig)
    return paths


def source_topic_heatmap(plt, matrix: dict, names: dict, labels: dict) -> list[str]:
    """Hình 4: số đoạn theo nguồn x nhóm. Màu tuần tự một sắc (xanh, thang log); ô có trong cấu hình mà chưa có dữ liệu
    tô sọc kèm chữ, ô nhóm không dùng nguồn để trống."""
    from matplotlib.colors import LinearSegmentedColormap, LogNorm
    from matplotlib.patches import Rectangle

    rows, cols = matrix["sources"], matrix["topics"]
    values = [[(matrix["cells"][s][t]["chunks"] or 0) for t in cols] for s in rows]
    vmax = max([v for row in values for v in row] + [1])
    cmap = LinearSegmentedColormap.from_list("seq", SEQUENTIAL)
    norm = LogNorm(vmin=1, vmax=max(vmax, 10))
    fig, ax = plt.subplots(figsize=(7.2, 0.34 * len(rows) + 1.4))
    for i, s in enumerate(rows):
        for j, t in enumerate(cols):
            cell, v = matrix["cells"][s][t], values[i][j]
            if cell["status"] == "off":
                ax.text(j, i, "–", ha="center", va="center", fontsize=7.5, color=INK_2)
                continue
            if cell["status"] in ("missing", "empty") or not v:
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, facecolor=SURFACE, edgecolor=INK_2, hatch="////",
                                       linewidth=0))
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False, edgecolor=SURFACE, linewidth=2))
                text = "chưa crawl" if cell["status"] == "missing" else "0"
                ax.text(j, i, text, ha="center", va="center", fontsize=7, color=INK,
                        bbox={"facecolor": SURFACE, "edgecolor": "none", "pad": 1})
                continue
            fill = cmap(norm(v))
            ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, facecolor=fill, edgecolor=SURFACE, linewidth=2))
            luminance = 0.2126 * fill[0] + 0.7152 * fill[1] + 0.0722 * fill[2]  # chữ sáng trên nền tối
            ax.text(j, i, f"{v:,}".replace(",", "."), ha="center", va="center", fontsize=7.5,
                    color=SURFACE if luminance < 0.4 else INK)
    ax.set_xlim(-0.5, len(cols) - 0.5)
    ax.set_ylim(len(rows) - 0.5, -0.5)
    ax.set_xticks(range(len(cols)), [names.get(t, t) for t in cols])
    ax.set_yticks(range(len(rows)), [labels.get(s, s) for s in rows])
    ax.tick_params(length=0)
    ax.xaxis.tick_top()
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(False)
    ax.set_title("Hình 4. Số đoạn văn theo nguồn và nhóm chủ đề", pad=24)
    fig.text(0.01, 0.005, "Màu: số đoạn (thang log). Ô sọc: nhóm dùng nguồn nhưng chưa crawl, hoặc không bài nào được "
                          "giữ (0); –: nhóm không dùng nguồn.", fontsize=7, color=INK_2)
    paths = _save(fig, "fig4_chunks_by_source_topic")
    plt.close(fig)
    return paths


def draw(stats: dict, topics) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _style(plt)
    names = {t.id: t.name.split(" (")[0] for t in topics}
    paths = []

    rows = [names[t] for t in stats["by_topic"]]
    vals = {names[t]: v["chunks_by_group"] for t, v in stats["by_topic"].items()}
    notes = {names[t]: f"tiếng Việt: {v['chunks_vi']}" for t, v in stats["by_topic"].items()}
    paths += stacked_barh(plt, rows, CHUNK_GROUPS, vals, "Hình 1. Số đoạn văn theo nhóm chủ đề và nguồn",
                          "Số đoạn (một đoạn có thể thuộc nhiều nhóm)", "fig1_doan_theo_nhom_nguon", notes)

    if stats["europepmc"]["docs"]:
        years = [label for *_, label in YEAR_BINS]
        paths += stacked_barh(plt, years, PUB_TYPES, stats["europepmc"]["pub_type_by_year"],
                              "Hình 2. Bài Europe PMC theo năm xuất bản và loại bài", "Số bài",
                              "fig2_europepmc_nam_loai_bai")
    else:
        print("[skip] hình 2: chưa có bài Europe PMC")

    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    ax.hist(stats["chunk_chars_all"], bins=range(0, 2450, 50), color=SERIES[0], edgecolor=SURFACE, linewidth=0.8)
    cc = stats["chunk_chars"]
    ax.axvline(cc["p50"], color=INK_2, linewidth=1, linestyle="--")
    ax.text(cc["p50"] - 25, ax.get_ylim()[1] * 0.92, f"trung vị {cc['p50']:,}".replace(",", "."), color=INK,
            fontsize=8, ha="right")
    ax.set_xlabel("Độ dài đoạn (ký tự)")
    ax.set_ylabel("Số đoạn")
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_title(f"Hình 3. Phân bố độ dài {stats['totals']['chunks']:,} đoạn văn".replace(",", "."))
    paths += _save(fig, "fig3_do_dai_doan")
    plt.close(fig)

    labels = {s: d["label"] for s, d in stats["by_source"].items()}
    paths += source_topic_heatmap(plt, stats["source_matrix"], names, labels)
    return paths


def add_arguments(p):
    p.add_argument("--no-figures", action="store_true", help="chỉ ghi corpus_stats.json, không vẽ hình")


def run(args, topics=None):
    topics = topics or load_topics()
    processed = load_processed(topics)
    missing = [t.id for t in topics if t.id not in processed]
    if missing:
        print(f"[skip] chưa chạy process: {', '.join(missing)}")
    if not any(chunks for _, chunks in processed.values()):
        print("[stats] chưa có đoạn văn nào; chạy python -m dental_data process --topic <nhóm> trước")
        return
    stats = compute(topics, processed, count_crawled(topics))
    out = DATA_DIR / "corpus_stats.json"
    out.write_text(json.dumps({k: v for k, v in stats.items() if k != "chunk_chars_all"}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    t = stats["totals"]
    print(f"[stats] {t['docs']} tài liệu, {t['chunks']} đoạn, {t['chars'] / 1e6:.2f} triệu ký tự -> {out}")
    for tid, v in stats["by_topic"].items():
        print(f"  {tid:<17}{v['docs']:>6} bài {v['chunks']:>7} đoạn {v['chunks_vi']:>5} đoạn TV")
    print_matrix(stats["source_matrix"], stats["by_source"])
    if not args.no_figures:
        try:
            paths = draw(stats, topics)
        except ImportError:
            print("[skip] chưa cài matplotlib (pip install matplotlib), bỏ qua phần vẽ hình")
            return
        print("[figures] " + ", ".join(p for p in paths if p.endswith(".png")))
