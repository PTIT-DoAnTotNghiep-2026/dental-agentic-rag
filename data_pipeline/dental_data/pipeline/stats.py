"""
Thống kê mô tả kho đã xử lý (data/<nhóm>/processed/ của mọi nhóm) và vẽ hình cho luận văn / bài báo.

Đầu ra:
    data/corpus_stats.json      số liệu (theo nguồn, nhóm, loại bài, năm, giấy phép, độ dài đoạn)
    docs/figures/*.png, *.pdf   hình 1-3 (PDF là ảnh vector để chèn vào bài báo)

Cần matplotlib (chỉ cho phần vẽ hình): pip install matplotlib
"""
import json
import statistics
from collections import Counter

from ..schema import now_iso
from ..settings import DATA_DIR, ROOT, topic_processed_dir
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


def compute(topics, processed: dict) -> dict:
    """Số liệu theo nhóm lấy từ dataset của chính nhóm đó; số liệu toàn kho tính trên hợp các nhóm (một bài có mặt ở
    nhiều nhóm chỉ tính một lần)."""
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
        "by_source": {s: {"docs": sum(d["source"] == s for d in docs),
                          "chunks": sum(c["source"] == s for c in chunks),
                          "chars": sum(c["chars"] for c in chunks if c["source"] == s)}
                      for s in dict.fromkeys(d["source"] for d in docs)},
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
    stats = compute(topics, processed)
    out = DATA_DIR / "corpus_stats.json"
    out.write_text(json.dumps({k: v for k, v in stats.items() if k != "chunk_chars_all"}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    t = stats["totals"]
    print(f"[stats] {t['docs']} tài liệu, {t['chunks']} đoạn, {t['chars'] / 1e6:.2f} triệu ký tự -> {out}")
    for tid, v in stats["by_topic"].items():
        print(f"  {tid:<17}{v['docs']:>6} bài {v['chunks']:>7} đoạn {v['chunks_vi']:>5} đoạn TV")
    if not args.no_figures:
        try:
            paths = draw(stats, topics)
        except ImportError:
            print("[skip] chưa cài matplotlib (pip install matplotlib), bỏ qua phần vẽ hình")
            return
        print("[figures] " + ", ".join(p for p in paths if p.endswith(".png")))
