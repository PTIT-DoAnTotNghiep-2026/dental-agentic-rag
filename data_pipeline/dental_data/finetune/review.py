"""Đối chiếu câu hỏi với chunk để kiểm tra thủ công: mỗi chunk kèm các câu hỏi trỏ tới nó.

    python -m dental_data.finetune.review --data-dir data --group e-buot viem-loi
    python -m dental_data.finetune.review --data-dir data --group e-buot --sample 50 --lang en

Đầu vào: <nhóm>/queries_heading.jsonl, <nhóm>/queries_llm.jsonl (lệnh heading / merge của queries), <nhóm>/selection.jsonl
(số thứ tự idx) và chunks.jsonl của nhóm (cùng cách tìm đường dẫn với queries: --data-dir, --chunks, FINETUNE_DATA_DIR).

Đầu ra trong <out-dir>/<nhóm>/:
    review.md   mỗi chunk một mục: thông tin chunk, toàn văn đoạn văn, rồi các câu hỏi (dễ đọc trong VS Code / trình xem
                Markdown)
    review.csv  mỗi câu hỏi một dòng, kèm đoạn văn và hai cột trống `ok`, `note` để đánh dấu khi duyệt bằng Excel

Thứ tự theo idx trong selection.jsonl (khớp --from/--to của queries); chunk ngoài kế hoạch xếp sau. --sample N lấy ngẫu
nhiên N chunk (cố định theo --seed) để kiểm tra mẫu.
"""
import argparse
import csv
import random
from collections import Counter
from pathlib import Path

from ..storage import read_jsonl, setup_console
from .queries import DISEASE_GROUPS, Paths, load_chunks

QUERY_FILES = ["queries_heading.jsonl", "queries_llm.jsonl"]
CSV_COLS = ["qid", "idx", "chunk_id", "lang_pair", "method", "style", "query", "title", "heading", "text", "url",
            "ok", "note"]


def build_review(chunks: list[dict], queries: list[dict], selection: list[dict]) -> list[dict]:
    """Gom câu hỏi theo positive: một mục cho mỗi bộ pos_ids (câu hỏi heading có thể trỏ tới nhiều chunk liên tiếp)."""
    by_id = {c["id"]: c for c in chunks}
    idx = {s["chunk_id"]: s["idx"] for s in selection}
    items: dict[tuple[str, ...], dict] = {}
    for q in queries:
        key = tuple(q.get("pos_ids") or [q["pos_id"]])
        item = items.setdefault(key, {"pos_ids": list(key), "idx": idx.get(key[0]),
                                      "chunks": [by_id.get(cid) for cid in key], "queries": []})
        item["queries"].append(q)
    return sorted(items.values(), key=lambda it: (it["idx"] is None, it["idx"] or 0, it["pos_ids"][0]))


def _lang(item: dict) -> str:
    c = item["chunks"][0]
    return c["lang"] if c else "?"


def _quote(text: str) -> str:
    return "\n".join("> " + line if line.strip() else ">" for line in (text or "").splitlines())


def to_markdown(group: str, items: list[dict]) -> str:
    n_q = sum(len(it["queries"]) for it in items)
    out = [f"# Đối chiếu câu hỏi – chunk: {group}", "", f"{len(items)} chunk, {n_q} câu hỏi.", ""]
    for it in items:
        head = f"#{it['idx']}" if it["idx"] is not None else "ngoài kế hoạch"
        out += [f"## {head} · `{' + '.join(it['pos_ids'])}`", ""]
        for cid, c in zip(it["pos_ids"], it["chunks"]):
            if c is None:
                out += [f"**! Không thấy chunk `{cid}` trong chunks.jsonl**", ""]
                continue
            out += [f"- **Nguồn:** {c.get('source') or ''} ({c['lang']}) – {c.get('url') or ''}",
                    f"- **Tiêu đề:** {c.get('title') or ''}",
                    f"- **Mục:** {c.get('heading') or ''}", "", _quote(c.get("text")), ""]
        out.append("**Câu hỏi:**")
        out.append("")
        for n, q in enumerate(it["queries"], 1):
            out.append(f"{n}. [{q['style']}] {q['query']}  <sub>{q['qid']}</sub>")
        out += ["", "---", ""]
    return "\n".join(out)


def write_csv(path: Path, items: list[dict]):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLS)
        for it in items:
            found = [c for c in it["chunks"] if c]
            text = "\n\n".join(c.get("text") or "" for c in found)
            first = found[0] if found else {}
            for q in it["queries"]:
                w.writerow([q["qid"], it["idx"] or "", " + ".join(it["pos_ids"]), q["lang_pair"], q["method"],
                            q["style"], q["query"], first.get("title") or "", first.get("heading") or "", text,
                            first.get("url") or "", "", ""])


def review(paths: Paths, group: str, args):
    gdir = paths.group_dir(group)
    queries = [q for name in QUERY_FILES for q in read_jsonl(gdir / name)]
    if not queries:
        print(f"review [{group}]: chưa có câu hỏi trong {gdir} (chạy heading / merge của queries trước)")
        return
    items = build_review(load_chunks(paths, group), queries, read_jsonl(gdir / "selection.jsonl"))
    if args.lang:
        items = [it for it in items if (_lang(it) == "vi") == (args.lang == "vi")]
    if args.method:
        items = [it for it in items if it["queries"][0]["method"] == args.method]
    if args.sample and args.sample < len(items):
        keep = {id(it) for it in random.Random(args.seed).sample(items, args.sample)}
        items = [it for it in items if id(it) in keep]
    missing = sum(c is None for it in items for c in it["chunks"])

    suffix = f"_sample{args.sample}" if args.sample else ""
    md, csv_path = gdir / f"review{suffix}.md", gdir / f"review{suffix}.csv"
    md.write_text(to_markdown(group, items), encoding="utf-8")
    write_csv(csv_path, items)
    pairs = Counter(q["lang_pair"] for it in items for q in it["queries"])
    print(f"review [{group}]: {len(items)} chunk, {sum(pairs.values())} câu hỏi ({dict(pairs)}) -> {md}, {csv_path.name}")
    if missing:
        print(f"  ! {missing} pos_id không có trong chunks.jsonl (chunks.jsonl khác lúc sinh câu hỏi?)")


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.review")
    p.add_argument("--data-dir", help="thư mục chứa <nhóm>/chunks.jsonl (như queries)")
    p.add_argument("--chunks", help="file chunks.jsonl, thay cho --data-dir (chỉ với một nhóm)")
    p.add_argument("--out-dir", help="thư mục kết quả của queries (mặc định: $FINETUNE_OUT_DIR hoặc data/finetune/)")
    p.add_argument("--group", nargs="+", required=True, choices=DISEASE_GROUPS + ["all"])
    p.add_argument("--sample", type=int, help="chỉ lấy ngẫu nhiên N chunk")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--lang", choices=["vi", "en"], help="chỉ chunk tiếng Việt / tiếng Anh")
    p.add_argument("--method", choices=["llm", "heading"], help="chỉ câu hỏi LLM / heading")
    args = p.parse_args()
    groups = DISEASE_GROUPS if "all" in args.group else args.group
    if args.chunks and len(groups) > 1:
        raise SystemExit("--chunks chỉ dùng với một nhóm")
    paths = Paths.resolve(args.data_dir, args.out_dir, args.chunks)
    for group in groups:
        review(paths, group, args)


if __name__ == "__main__":
    main()
