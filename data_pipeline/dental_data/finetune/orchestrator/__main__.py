"""Dữ liệu fine-tune LLM điều phối (ROUTE, CHECK, ANSWER), sinh theo lô bởi một LLM teacher.

    python -m dental_data.finetune.orchestrator kinds
    python -m dental_data.finetune.orchestrator export --kind route_relabel --n 50 [--batch-size 25]
    python -m dental_data.finetune.orchestrator import --kind route_relabel --generator claude-sonnet-5-5 [--batch <tên>]
    python -m dental_data.finetune.orchestrator status
    python -m dental_data.finetune.orchestrator build-sft            # -> sft/sft_train.jsonl

Mỗi lô đi qua 3 thư mục trong <out-dir> (mặc định data/orchestrator/, hoặc ORCHESTRATOR_OUT_DIR):
    pending/<loại>/<lô>.jsonl          mẫu đầy đủ (id chunk, nguồn, vị trí đoạn đúng), dùng lúc import
    pending/<loại>/<lô>.teacher.jsonl  phần đưa cho teacher (không có tên nguồn, vị trí đoạn đúng)
    answers/<loại>/<lô>.json           kết quả teacher: {"<id mẫu>": <kết quả>, ...}
    raw/<loại>/<lô>.jsonl              bản ghi đã kiểm tra; <lô>.rejects.jsonl là mẫu bị loại kèm lý do

Chạy tiếp sau khi bị ngắt: trạng thái nằm hoàn toàn trong các file trên. Lô đã có raw/ là xong; lô có pending/ mà chưa
có raw/ là lô đang mở (export không cấp lại các mẫu của nó). Mẫu bị loại không vào raw/, nên lần export sau tự bù.
`status` ghi tóm tắt vào <out-dir>/progress.json. `build-sft` ghép mọi raw/ thành sft/sft_train.jsonl (xem sft.py).
"""
import argparse
import json
import os
import random
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from ...settings import DATA_DIR
from ...storage import read_jsonl, setup_console, write_jsonl
from .kinds import KINDS, Kind, export_items, needs_review, norm_query, teacher_view, to_rows
from .sft import SEED, build, system_prompts, to_samples


class Paths:
    def __init__(self, out_dir: str | None = None):
        self.out = Path(out_dir or os.getenv("ORCHESTRATOR_OUT_DIR") or DATA_DIR / "orchestrator").resolve()
        self.finetune = DATA_DIR / "finetune"
        self.chunks = DATA_DIR / "chunk_data"

    def pending(self, kind: str) -> Path:
        return self.out / "pending" / kind

    def answers(self, kind: str) -> Path:
        return self.out / "answers" / kind

    def raw(self, kind: str) -> Path:
        return self.out / "raw" / kind


def batches(paths: Paths, kind: str) -> list[str]:
    return sorted(f.stem for f in paths.pending(kind).glob("*.jsonl") if not f.stem.endswith(".teacher"))


def is_open(paths: Paths, kind: str, batch: str) -> bool:
    return not (paths.raw(kind) / f"{batch}.jsonl").exists()


def raw_rows(paths: Paths, kind: str) -> list[dict]:
    return [r for f in sorted(paths.raw(kind).glob("*.jsonl")) if not f.stem.endswith(".rejects")
            for r in read_jsonl(f)]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def export(paths: Paths, args):
    kind = KINDS[args.kind]
    names = batches(paths, kind.name)
    exported = [r for b in names for r in read_jsonl(paths.pending(kind.name) / f"{b}.jsonl")]
    open_ids = {r.get("source_id") or r["id"] for b in names if is_open(paths, kind.name, b)
                for r in read_jsonl(paths.pending(kind.name) / f"{b}.jsonl")}
    used = open_ids | {r["source_id"] for r in raw_rows(paths, kind.name) if r.get("source_id")}
    # nguồn đã bị teacher loại thì không xuất lại: teacher sẽ loại lần nữa vì đầu vào giống hệt
    rejected = {r["id"] for f in paths.raw(kind.name).glob("*.rejects.jsonl") for r in read_jsonl(f)}
    used |= {r["source_id"] for r in exported if r["id"] in rejected and r.get("source_id")}
    groups = args.groups.split(",") if args.groups else None
    items = export_items(kind, args.n, len(exported), used, paths.finetune, paths.chunks, paths.out, groups)
    if not items:
        print(f"export [{kind.name}]: không còn mẫu nguồn nào chưa dùng")
        return
    number = max((int(b.rsplit("_", 1)[1]) for b in names), default=0)
    for i in range(0, len(items), args.batch_size):
        number += 1
        batch = f"{kind.name}_{number:04d}"
        chunk = items[i:i + args.batch_size]
        write_jsonl(paths.pending(kind.name) / f"{batch}.jsonl", chunk)
        write_jsonl(paths.pending(kind.name) / f"{batch}.teacher.jsonl", [teacher_view(it) for it in chunk])
        print(f"export [{kind.name}] {batch}: {len(chunk)} mẫu -> {paths.pending(kind.name) / batch}.teacher.jsonl")
    print(f"  prompt teacher: {', '.join(str(f) for f in kind.prompt_files())}")
    print(f"  kết quả teacher ghi vào: {paths.answers(kind.name)}/<lô>.json")


def _route_seen(paths: Paths) -> set[str]:
    return {norm_query(r["query"]) for k in KINDS.values() if k.task == "route" for r in raw_rows(paths, k.name)}


def import_batches(paths: Paths, args):
    kind = KINDS[args.kind]
    todo = [args.batch] if args.batch else [b for b in batches(paths, kind.name) if is_open(paths, kind.name, b)
                                            and (paths.answers(kind.name) / f"{b}.json").exists()]
    if not todo:
        print(f"import [{kind.name}]: không có lô nào đang mở có kết quả teacher")
        return
    seen = _route_seen(paths) if kind.task == "route" else set()
    meta = {"generator": args.generator, "prompt_version": kind.prompt_version()}
    for batch in todo:
        items = read_jsonl(paths.pending(kind.name) / f"{batch}.jsonl")
        answers = json.loads((paths.answers(kind.name) / f"{batch}.json").read_text(encoding="utf-8"))
        rows, rejects = [], []
        for item in items:
            try:
                new = to_rows(kind, item, answers.get(item["id"]))
                for r in new:
                    if kind.task == "route" and norm_query(r["query"]) in seen:
                        raise ValueError(f"câu hỏi trùng với bản ghi đã có: {r['query']}")
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                rejects.append({"id": item["id"], "reason": str(e), "answer": answers.get(item["id"])})
                continue
            for r in new:
                seen.add(norm_query(r["query"]))
                rows.append({**r, **meta, "batch": batch, "split": r.get("split", "train"), "created_at": _now(),
                             "needs_review": needs_review(kind, r["id"]), "reviewed": False})
        write_jsonl(paths.raw(kind.name) / f"{batch}.jsonl", rows)
        write_jsonl(paths.raw(kind.name) / f"{batch}.rejects.jsonl", rejects)
        print(f"import [{kind.name}] {batch}: {len(rows)} bản ghi, {len(rejects)} mẫu bị loại")
        for r in Counter(x["reason"].split(":")[0] for x in rejects).most_common():
            print(f"    - {r[0]}: {r[1]}")
        if kind.name == "route_relabel" and rows:
            agree = sum(r["relabel_agree"] for r in rows)
            print(f"    nhãn nhóm khớp nhóm gốc: {agree}/{len(rows)} (câu lệch cần người xem lại)")


def status(paths: Paths, args):
    report = {}
    print(f"{'loại':<18}{'tác vụ':<14}{'có':>6}{'mục tiêu':>10}{'lô mở':>7}{'bị loại':>9}  teacher")
    for kind in KINDS.values():
        rows = raw_rows(paths, kind.name)
        rejected = sum(len(read_jsonl(f)) for f in paths.raw(kind.name).glob("*.rejects.jsonl"))
        open_batches = [b for b in batches(paths, kind.name) if is_open(paths, kind.name, b)]
        gens = dict(Counter(r["generator"] for r in rows))
        report[kind.name] = {"task": kind.task, "rows": len(rows), "target": kind.target, "rejected": rejected,
                             "open_batches": open_batches, "generators": gens,
                             "review_pending": sum(r["needs_review"] and not r["reviewed"] for r in rows)}
        print(f"{kind.name:<18}{kind.task:<14}{len(rows):>6}{kind.target:>10}{len(open_batches):>7}{rejected:>9}  "
              f"{', '.join(f'{g} ({n})' for g, n in gens.items())}")
    total = sum(v["rows"] for v in report.values())
    print(f"tổng: {total} / {sum(k.target for k in KINDS.values())} bản ghi")
    paths.out.mkdir(parents=True, exist_ok=True)
    (paths.out / "progress.json").write_text(json.dumps({"updated_at": _now(), "kinds": report}, ensure_ascii=False,
                                                        indent=2), encoding="utf-8")


def build_sft(paths: Paths, args):
    rows = [r for k in KINDS.values() for r in raw_rows(paths, k.name)]
    if args.reviewed_only:
        rows = [r for r in rows if r["reviewed"] or not r["needs_review"]]
    samples = build(rows)
    path = paths.out / "sft" / "sft_train.jsonl"
    write_jsonl(path, samples)
    by_task = Counter(s["meta"]["task"] for s in samples)
    print(f"build-sft: {len(rows)} bản ghi -> {len(samples)} mẫu ({', '.join(f'{t} {n}' for t, n in by_task.items())})"
          f" -> {path}")
    if not args.reviewed_only:
        waiting = sum(r["needs_review"] and not r["reviewed"] for r in rows)
        print(f"  gồm {waiting} bản ghi cần duyệt mà chưa duyệt (bỏ ra bằng --reviewed-only)")


def merge_tool2(paths: Paths, args):
    """Đưa mẫu CHECK + ANSWER có đoạn Tool 2 (raw/check_tool2) vào các tập đã tách (train / dev / test), theo tập của
    câu ROUTE gốc. Chạy lại được: mẫu check_tool2 cũ trong các file đích được thay bằng bản mới."""
    final = Path(args.final_dir) if args.final_dir else DATA_DIR / "data_final" / "finetune_llm"
    systems = system_prompts()
    new = {}
    for r in raw_rows(paths, "check_tool2"):
        for s in to_samples(r, systems):
            task = s["meta"]["task"]
            s["meta"].update(split=r["split"], qid=r.get("qid"), seed_id=r["source_id"], source="tool2",
                             category=r["label"]["verdict"] if task == "check" else "tool2",
                             question_category=r.get("category"), tool2_source=r.get("tool2_source"),
                             mixed=r.get("mixed", False))
            rel = f"sft/sft_{r['split']}.jsonl" if r["split"] != "test" else f"test/{task}_test.jsonl"
            new.setdefault(rel, []).append(s)
    targets = ["sft/sft_train.jsonl", "sft/sft_dev.jsonl", "test/check_test.jsonl", "test/answer_test.jsonl"]
    for rel in targets:
        path = final / rel
        kept = [s for s in read_jsonl(path) if s["meta"].get("kind") != "check_tool2"]
        rows = kept + new.get(rel, [])
        if rel.startswith("sft/"):
            random.Random(SEED).shuffle(rows)
        write_jsonl(path, rows)
        print(f"merge-tool2: {rel}: {len(kept)} mẫu cũ + {len(new.get(rel, []))} mẫu Tool 2 = {len(rows)}")


def list_kinds(paths: Paths, args):
    for k in KINDS.values():
        print(f"{k.name:<18}{k.task:<14}{k.source:<10}{k.target:>6}  {k.prompt.relative_to(k.prompt.parents[2])}")


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.orchestrator")
    p.add_argument("--out-dir", help="thư mục dữ liệu (mặc định: $ORCHESTRATOR_OUT_DIR hoặc data/orchestrator/)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("kinds", help="danh sách loại mẫu, mục tiêu và prompt teacher")
    e = sub.add_parser("export", help="xuất một lô mẫu cho teacher")
    e.add_argument("--kind", required=True, choices=list(KINDS))
    e.add_argument("--n", type=int, default=50, help="số mẫu (mặc định 50)")
    e.add_argument("--batch-size", type=int, default=25, help="số mẫu mỗi lô (mặc định 25)")
    e.add_argument("--groups", help="chỉ lấy triplet của các nhóm này, cách nhau dấu phẩy (mặc định cả 5 nhóm)")
    i = sub.add_parser("import", help="kiểm tra kết quả teacher và ghi raw/")
    i.add_argument("--kind", required=True, choices=list(KINDS))
    i.add_argument("--generator", required=True, help="tên mô hình teacher, ví dụ claude-sonnet-5-5")
    i.add_argument("--batch", help="chỉ nhập một lô (mặc định: mọi lô đang mở đã có kết quả)")
    sub.add_parser("status", help="tiến độ theo loại, ghi progress.json")
    b = sub.add_parser("build-sft", help="ghép raw/ thành file SFT dạng messages: sft/sft_train.jsonl")
    b.add_argument("--reviewed-only", action="store_true", help="bỏ bản ghi cần duyệt mà chưa được duyệt")
    m = sub.add_parser("merge-tool2", help="đưa mẫu check_tool2 vào train / dev / test đã tách theo tập của câu gốc")
    m.add_argument("--final-dir", help="thư mục các tập đã tách (mặc định data/data_final/finetune_llm)")
    args = p.parse_args()
    {"kinds": list_kinds, "export": export, "import": import_batches, "status": status,
     "build-sft": build_sft, "merge-tool2": merge_tool2}[args.cmd](
        Paths(args.out_dir), args)


if __name__ == "__main__":
    main()
