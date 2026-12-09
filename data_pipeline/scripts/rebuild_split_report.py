"""
Tạo lại split_report.json cho dữ liệu SFT của LLM điều phối, khớp với các file .jsonl hiện có.

Vì sao cần: split_orchestrator_sft.py ghi split_report.json lúc tách lần đầu (02/11/2026). Sau đó hai lệnh
`python -m dental_data.finetune.orchestrator merge-check-hard` và `merge-tool2` ghép thêm mẫu CHECK / ANSWER thẳng
vào các file đã tách nhưng không ghi lại báo cáo, nên số liệu trong báo cáo cũ lệch với dữ liệu thật.

Script này chỉ đọc các file .jsonl, không sửa dữ liệu:
    - đếm lại số mẫu theo tập / tác vụ / category / nguồn gốc mẫu;
    - chạy lại các kiểm tra rò rỉ của split_orchestrator_sft.py trên dữ liệu hiện tại;
    - giữ thông tin của lần tách gốc (seed, số cụm, cụm bị buộc vào holdout, số mẫu, kiểm tra rò rỉ) trong khóa
      "original_split", lấy từ báo cáo cũ nếu có.

Cách chạy, trong thư mục data_pipeline/:
    python scripts/rebuild_split_report.py
    python scripts/rebuild_split_report.py --old-report data/data_final_20261114/finetune_llm/split_report.json
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from split_orchestrator_sft import SAFETY_CATEGORIES, SEED, chunk_ids  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TASKS = ("route", "check", "answer")
SPLIT_FILES = {"train": "sft/sft_train.jsonl", "dev": "sft/sft_dev.jsonl"}
TEST_FILES = {t: f"test/{t}_test.jsonl" for t in TASKS}
ORIGINAL_KEYS = ["seed", "total", "clusters", "forced_holdout_clusters", "split_sizes", "split_task_sizes",
                 "safety_test", "leak_checks"]


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def origin(meta: dict) -> str:
    """Nguồn gốc mẫu: các mẫu ghép thêm sau lần tách gốc mang meta.kind = check_hard / check_tool2."""
    return meta.get("kind") or meta.get("source") or "split"


def load_dev(emb: Path) -> tuple[set[str], set[str]]:
    qids, pos = set(), set()
    for f in sorted(emb.glob("*/queries_dev.jsonl")):
        for r in read_jsonl(f):
            qids.add(r["qid"])
            pos.update(r.get("pos_ids") or [])
    if not qids:
        sys.exit(f"không tìm thấy queries_dev.jsonl trong {emb}")
    return qids, pos


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Tạo lại split_report.json từ các file .jsonl hiện có")
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "data_final")
    ap.add_argument("--old-report", type=Path,
                    default=ROOT / "data" / "data_final_20261114" / "finetune_llm" / "split_report.json",
                    help="báo cáo của lần tách gốc, để giữ seed / số cụm / kiểm tra rò rỉ ban đầu")
    args = ap.parse_args()
    fl = args.data / "finetune_llm"

    by = {s: read_jsonl(fl / f) for s, f in SPLIT_FILES.items()}
    by["test"] = [r for t in TASKS for r in read_jsonl(fl / TEST_FILES[t])]
    safety = read_jsonl(fl / "test" / "safety_test.jsonl")

    # safety_test phải là tập con của route_test, như lúc tách gốc
    route_test_ids = {r["meta"].get("id") for r in by["test"] if r["meta"]["task"] == "route"}
    not_subset = sum(r["meta"].get("id") not in route_test_ids for r in safety)

    dev_qids, dev_pos = load_dev(args.data / "finetune_embedding")
    train, held = by["train"], by["dev"] + by["test"]
    train_text = {r["messages"][1]["content"].strip().lower() for r in train}
    leaks = {
        "train_route_with_embedding_dev_qid": sum(r["meta"].get("qid") in dev_qids for r in train),  # như bản gốc
        "qid_in_train_and_holdout": len({r["meta"].get("qid") for r in train} & {r["meta"].get("qid") for r in held}
                                        - {None}),
        "seed_in_train_and_holdout": len({r["meta"]["seed_id"] for r in train if r["meta"].get("seed_id")}
                                         & {r["meta"]["seed_id"] for r in held if r["meta"].get("seed_id")}),
        "holdout_user_text_in_train": sum(r["messages"][1]["content"].strip().lower() in train_text for r in held),
        "train_check_answer_with_embedding_dev_chunk": sum(bool(chunk_ids(r["meta"]) & dev_pos) for r in train),
        "safety_test_not_in_route_test": not_subset,
    }

    def per(rows, key):
        out = defaultdict(Counter)
        for r in rows:
            out[r["meta"]["task"]][key(r["meta"])] += 1
        return {t: dict(sorted(out[t].items())) for t in TASKS if t in out}

    report = {
        "generated": date.today().isoformat(),
        "generated_by": "data_pipeline/scripts/rebuild_split_report.py (đếm lại từ các file .jsonl, không sửa dữ liệu)",
        "note": ("Báo cáo đếm lại sau khi ghép thêm mẫu CHECK / ANSWER bằng merge-check-hard và merge-tool2 vào các "
                 "tập đã tách. Phần original_split giữ thông tin của lần tách gốc bằng split_orchestrator_sft.py."),
        "seed": SEED,
        "files": {**SPLIT_FILES, **{f"{t}_test": f for t, f in TEST_FILES.items()},
                  "safety_test": "test/safety_test.jsonl"},
        "total": sum(len(rs) for rs in by.values()),
        "split_sizes": {s: len(rs) for s, rs in by.items()},
        "split_task_sizes": {s: {t: sum(r["meta"]["task"] == t for r in rs) for t in TASKS} for s, rs in by.items()},
        "safety_test": {"size": len(safety), "subset_of": "test/route_test.jsonl",
                        "by_category": dict(sorted(Counter(r["meta"]["category"] for r in safety).items()))},
        "by_category": {s: per(rs, lambda m: m["category"]) for s, rs in by.items()},
        "by_origin": {s: per(rs, origin) for s, rs in by.items()},
        "leak_checks": leaks,
    }
    if args.old_report.is_file():
        old = json.loads(args.old_report.read_text(encoding="utf-8"))
        report["original_split"] = {"date": "2026-11-02", "script": "data_pipeline/scripts/split_orchestrator_sft.py",
                                    **{k: old[k] for k in ORIGINAL_KEYS if k in old}}
        added = {s: {t: report["split_task_sizes"][s][t] - old["split_task_sizes"].get(s, {}).get(t, 0) for t in TASKS}
                 for s in by}
        report["added_after_split"] = {
            "commands": ["python -m dental_data.finetune.orchestrator merge-check-hard",
                         "python -m dental_data.finetune.orchestrator merge-tool2"],
            "by_split_task": added,
        }
    else:
        print(f"cảnh báo: không thấy {args.old_report}, bỏ qua original_split")

    out = fl / "split_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for s in ("train", "dev", "test"):
        print(f"{s:<6} {report['split_sizes'][s]:>6}  " +
              "  ".join(f"{t} {report['split_task_sizes'][s][t]}" for t in TASKS))
    print(f"safety_test {len(safety)}")
    print("kiểm tra rò rỉ:", json.dumps(leaks))
    print(f"đã ghi {out}")


if __name__ == "__main__":
    main()
