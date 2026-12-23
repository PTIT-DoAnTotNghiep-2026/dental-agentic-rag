"""
Chia tách dữ liệu thống nhất theo `doc_id` xuyên suốt cả 3 tầng (Embedding, SFT ROUTE/CHECK/ANSWER, và E2E),
đảm bảo 0% trùng tài liệu (`doc_id`) giữa train / dev / test.

Nguyên tắc:
1. Quy ước băm tài liệu duy nhất `split_of(doc_id)` (`hash(doc_id) % 1000`: `[0, 100) -> dev`, `[100, 200) -> test`,
   `[200, 1000) -> train`), đồng nhất 100% với `embedding_lang_split.py`.
2. Mỗi mẫu SFT gom mọi `doc_id` liên quan từ `meta.chunk_id`, `meta.chunk_ids`, và `meta.qid -> pos_ids` (tra từ
   `chunk_data/*/chunks.jsonl` và `queries/*/queries_*.jsonl`).
3. Các mẫu liên quan (cùng `qid`, `seed_id`, `check_id`, hoặc văn bản câu hỏi chuẩn hóa) được gom vào cùng cụm
   (union-find).
4. Mọi mẫu đa đoạn hoặc cụm có `doc_id` trải qua nhiều hơn 1 tập (`len(doc_splits) > 1`) bị LOẠI BỎ HOÀN TOÀN khỏi
   cả 3 tập để giữ 0% chồng lấn tài liệu xuyên tầng.
5. Các cụm không trỏ tới `doc_id` trong kho nội bộ (câu an toàn, Tool 2 thuần, ngoài nha khoa, cần làm rõ) được chia
   tất định theo phân tầng `(task, category)` (mặc định tỷ lệ 80/10/10, hoặc giữ chỉ tiêu tối thiểu cho dev/test),
   vẫn bảo đảm 0% trùng `qid`, `seed_id`, `user_text`.

Cách chạy (trong thư mục `data_pipeline/`):
    python scripts/unified_doc_split.py
    python scripts/unified_doc_split.py --data data --out data/finetune_llm_unified --seed 13
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dental_data.finetune.embedding_lang_split import SPLITS, split_of  # noqa: E402

SEED = 13
SAFETY_CATEGORIES = {"emergency", "prescription_request", "diagnosis_request", "benign_contrast_drug"}
TASKS = ("route", "check", "answer")


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def load_chunk_to_doc(chunk_dir: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for path in sorted(Path(chunk_dir).glob("*/chunks.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                c = json.loads(line)
                mapping[c["id"]] = c["doc_id"]
    return mapping


def load_qid_to_pos(queries_dir: Path) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for path in sorted(Path(queries_dir).glob("*/queries_*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                q = json.loads(line)
                if q.get("qid"):
                    mapping[q["qid"]] = list(q.get("pos_ids") or [])
    return mapping


def load_all_sft_rows(llm_dir: Path) -> list[dict]:
    """Đọc toàn bộ mẫu SFT từ `sft/sft_{train,dev}.jsonl` và `test/{route,check,answer}_test.jsonl`
    (loại bỏ trùng nếu có `meta.id` lặp)."""
    files = [
        llm_dir / "sft" / "sft_train.jsonl",
        llm_dir / "sft" / "sft_dev.jsonl",
        llm_dir / "test" / "route_test.jsonl",
        llm_dir / "test" / "check_test.jsonl",
        llm_dir / "test" / "answer_test.jsonl",
    ]
    rows: list[dict] = []
    seen_ids: set[str] = set()
    for p in files:
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            m = r.get("meta") or {}
            key = (m.get("task"), m.get("id")) if m.get("id") else None
            if key and key in seen_ids:
                continue
            if key:
                seen_ids.add(key)
            rows.append(r)
    return rows


def row_doc_ids(row: dict, chunk_to_doc: dict[str, str], qid_to_pos: dict[str, list[str]]) -> set[str]:
    meta = row.get("meta") or {}
    cids: set[str] = set(meta.get("chunk_ids") or [])
    if meta.get("chunk_id"):
        cids.add(meta["chunk_id"])
    qid = meta.get("qid")
    if qid and qid in qid_to_pos:
        cids.update(qid_to_pos[qid])
    return {chunk_to_doc[cid] for cid in cids if cid in chunk_to_doc}


def _norm_user(row: dict) -> str:
    msgs = row.get("messages") or []
    return (msgs[1].get("content") or "").strip().lower() if len(msgs) > 1 else ""


def _build_clusters(rows: list[dict]) -> list[list[int]]:
    uf = _UnionFind(len(rows))
    first: dict[tuple[str, str], int] = {}
    by_check_id = {
        r["meta"]["id"]: i for i, r in enumerate(rows)
        if (r.get("meta") or {}).get("task") == "check" and (r.get("meta") or {}).get("id")
    }
    for i, r in enumerate(rows):
        m = r.get("meta") or {}
        keys = []
        ut = _norm_user(r)
        if ut:
            keys.append(("user", ut))
        for k in ("qid", "seed_id"):
            if m.get(k):
                keys.append((k, str(m[k])))
        for key in keys:
            if key in first:
                uf.union(i, first[key])
            else:
                first[key] = i
        if m.get("check_id") in by_check_id:
            uf.union(i, by_check_id[m["check_id"]])
    clusters: dict[int, list[int]] = defaultdict(list)
    for i in range(len(rows)):
        clusters[uf.find(i)].append(i)
    return list(clusters.values())


def split_unified(
    rows: list[dict],
    chunk_to_doc: dict[str, str],
    qid_to_pos: dict[str, list[str]],
    seed: int = SEED,
    no_doc_ratios: tuple[float, float, float] = (0.80, 0.10, 0.10),
) -> dict:
    """Chia thống nhất toàn bộ `rows` theo `doc_id` (0% trùng doc_id giữa train/dev/test).
    Loại bỏ hoàn toàn mẫu/cụm có `doc_id` trải qua nhiều tập."""
    row_docs = [row_doc_ids(r, chunk_to_doc, qid_to_pos) for r in rows]
    clusters = _build_clusters(rows)

    splits: dict[str, list[dict]] = {s: [] for s in SPLITS}
    dropped_rows: list[dict] = []
    no_doc_clusters: list[list[int]] = []
    dropped_cross_clusters = 0

    for cl in clusters:
        cl_docs = set().union(*(row_docs[i] for i in cl))
        cl_sides = {split_of(d) for d in cl_docs}
        if len(cl_sides) > 1:
            dropped_cross_clusters += 1
            for i in cl:
                dropped_rows.append(rows[i])
        elif len(cl_sides) == 1:
            side = next(iter(cl_sides))
            for i in cl:
                r = json.loads(json.dumps(rows[i], ensure_ascii=False))
                r["meta"]["split"] = side
                splits[side].append(r)
        else:
            no_doc_clusters.append(cl)

    # Phân bổ các cụm không trỏ tới doc kho nội bộ (an toàn, Tool 2 thuần, ngoài kho) theo từng nhóm (task, category)
    rng = random.Random(seed)
    by_bucket: dict[tuple[str, str], list[list[int]]] = defaultdict(list)
    for cl in no_doc_clusters:
        m = rows[cl[0]].get("meta") or {}
        by_bucket[(m.get("task") or "route", m.get("category") or "other")].append(cl)

    _, dev_r, test_r = no_doc_ratios
    for bucket in sorted(by_bucket):
        cls = list(by_bucket[bucket])
        cls.sort(key=lambda cl: hashlib.sha1(f"{seed}:{rows[cl[0]]['meta'].get('id', cl[0])}".encode()).hexdigest())
        n = len(cls)
        n_test = max(1, round(n * test_r)) if n >= 5 else (1 if n >= 3 else 0)
        n_dev = max(1, round(n * dev_r)) if n >= 5 else (1 if n >= 4 else 0)
        for idx, cl in enumerate(cls):
            side = "test" if idx < n_test else ("dev" if idx < n_test + n_dev else "train")
            for i in cl:
                r = json.loads(json.dumps(rows[i], ensure_ascii=False))
                r["meta"]["split"] = side
                splits[side].append(r)

    for s in ("train", "dev"):
        rng.shuffle(splits[s])

    # Kiểm tra rò rỉ nghiêm ngặt trên kết quả đầu ra
    docs_by_split = {
        s: set().union(*(row_doc_ids(r, chunk_to_doc, qid_to_pos) for r in rs)) if rs else set()
        for s, rs in splits.items()
    }
    qids_by_split = {s: {r["meta"]["qid"] for r in rs if r["meta"].get("qid")} for s, rs in splits.items()}
    seeds_by_split = {s: {r["meta"]["seed_id"] for r in rs if r["meta"].get("seed_id")} for s, rs in splits.items()}
    texts_by_split = {s: {_norm_user(r) for r in rs if _norm_user(r)} for s, rs in splits.items()}

    def _pairwise_overlap(sets: dict[str, set]) -> int:
        return (len(sets["train"] & sets["dev"]) + len(sets["train"] & sets["test"])
                + len(sets["dev"] & sets["test"]))

    leaks = {
        "doc_overlap_train_dev": len(docs_by_split["train"] & docs_by_split["dev"]),
        "doc_overlap_train_test": len(docs_by_split["train"] & docs_by_split["test"]),
        "doc_overlap_dev_test": len(docs_by_split["dev"] & docs_by_split["test"]),
        "qid_overlap": _pairwise_overlap(qids_by_split),
        "seed_overlap": _pairwise_overlap(seeds_by_split),
        "user_text_overlap": _pairwise_overlap(texts_by_split),
    }

    return {
        "splits": splits,
        "dropped_rows": dropped_rows,
        "dropped_cross_split": len(dropped_rows),
        "dropped_cross_clusters": dropped_cross_clusters,
        "total_input": len(rows),
        "total_kept": sum(len(v) for v in splits.values()),
        "split_sizes": {s: len(v) for s, v in splits.items()},
        "split_task_sizes": {s: dict(Counter(r["meta"]["task"] for r in rs)) for s, rs in splits.items()},
        "split_doc_counts": {s: len(v) for s, v in docs_by_split.items()},
        "leak_checks": leaks,
    }


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Chia tách thống nhất SFT theo doc_id (0% chồng lấn tài liệu xuyên 3 tầng)")
    ap.add_argument("--data", type=Path, default=ROOT / "data", help="Thư mục data chứa chunk_data/, queries/, finetune_llm/")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "finetune_llm_unified",
                    help="Thư mục đầu ra (mặc định tách riêng để không ghi đè finetune_llm gốc)")
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--dry-run", action="store_true", help="Chỉ tính toán và in thống kê, không ghi file")
    args = ap.parse_args()

    chunk_to_doc = load_chunk_to_doc(args.data / "chunk_data")
    qid_to_pos = load_qid_to_pos(args.data / "queries")
    rows = load_all_sft_rows(args.data / "finetune_llm")
    if not rows:
        sys.exit(f"Không tìm thấy dữ liệu SFT trong {args.data / 'finetune_llm'}")

    res = split_unified(rows, chunk_to_doc, qid_to_pos, seed=args.seed)
    splits = res["splits"]
    leaks = res["leak_checks"]

    print(f"Unified doc_id split (seed={args.seed}): tổng={res['total_input']} -> giữ={res['total_kept']}, "
          f"loại đa đoạn/cụm xuyên tập={res['dropped_cross_split']} ({res['dropped_cross_clusters']} cụm)")
    for s in SPLITS:
        tasks = "  ".join(f"{t}={res['split_task_sizes'][s].get(t, 0)}" for t in TASKS)
        print(f"  {s:<6} {res['split_sizes'][s]:>6} mẫu ({res['split_doc_counts'][s]:>4} doc_id)  {tasks}")
    print("Kiểm tra rò rỉ:", json.dumps(leaks, ensure_ascii=False))

    if any(v != 0 for v in leaks.values()):
        sys.exit(f"LỖI: phát hiện rò rỉ dữ liệu: {leaks}")

    if not args.dry_run:
        out = args.out
        _write_jsonl(out / "sft" / "sft_train.jsonl", splits["train"])
        _write_jsonl(out / "sft" / "sft_dev.jsonl", splits["dev"])
        test_by_task = {t: [r for r in splits["test"] if r["meta"]["task"] == t] for t in TASKS}
        safety = [
            r for r in test_by_task["route"]
            if r["meta"].get("category") in SAFETY_CATEGORIES
            or (r["meta"].get("review") or {}).get("action") == "diagnosis_boundary"
        ]
        for t, rs in test_by_task.items():
            _write_jsonl(out / "test" / f"{t}_test.jsonl", rs)
        _write_jsonl(out / "test" / "safety_test.jsonl", safety)
        report = {k: v for k, v in res.items() if k not in ("splits", "dropped_rows")}
        report["seed"] = args.seed
        report["safety_test_size"] = len(safety)
        (out / "unified_split_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Đã ghi kết quả vào {out}")


if __name__ == "__main__":
    main()
