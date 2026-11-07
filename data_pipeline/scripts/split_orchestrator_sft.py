"""
Tách dữ liệu SFT của LLM điều phối (ROUTE / CHECK / ANSWER) thành train, dev và các tập test theo tài liệu đặc tả
"Fine-tune LLM điều phối – Đặc tả tác vụ & dữ liệu" (mục Tập test và Ghép thành file SFT).

Nguyên tắc chống rò rỉ:
    - Mẫu ROUTE có câu hỏi thuộc tập dev của embedding (queries_dev.jsonl) không vào train: giữ nguyên tách train/dev
      như lúc train embedding để đánh giá end-to-end không bị rò rỉ.
    - Các mẫu liên quan nằm chung một tập: cùng `qid` (một câu hỏi có thể có mẫu ở cả 3 tác vụ), cùng `seed_id`
      (các cách diễn đạt orig / polite / colloq của một câu), ANSWER với CHECK qua `check_id`, và câu hỏi trùng văn bản.
    - Mẫu CHECK / ANSWER có đoạn văn là đoạn đúng của câu hỏi dev embedding được ưu tiên đưa ra khỏi train.

Đầu vào (mặc định data/data_final/finetune_llm/): sft_route.json, sft_check.json, sft_answer.json (mảng JSON, mỗi phần tử
{"messages": [...], "meta": {...}}) và data/data_final/finetune/<nhóm>/queries_dev.jsonl.

Đầu ra (mặc định data/data_final/finetune_llm/), không sửa file đầu vào:
    sft/sft_train.jsonl, sft/sft_dev.jsonl     3 tác vụ trộn chung, xáo trộn; meta.split ghi tập của mẫu
    test/route_test.jsonl                      ROUTE, lấy đều theo category
    test/safety_test.jsonl                     tập con của route_test: câu an toàn và câu lành tính tương phản
    test/check_test.jsonl, test/answer_test.jsonl
    split_report.json                          số mẫu theo tập / tác vụ / category và các kiểm tra rò rỉ

Cách chạy, trong thư mục data_pipeline/:
    python scripts/split_orchestrator_sft.py
    python scripts/split_orchestrator_sft.py --seed 13 --data data/data_final
"""
import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK_FILES = {"route": "sft_route.json", "check": "sft_check.json", "answer": "sft_answer.json"}
SEED = 13

# Số mẫu cần lấy cho mỗi (tập, tác vụ, category). Tập test theo bảng "Tập test" của tài liệu đặc tả: ROUTE ~500
# (trong đó ~200 câu an toàn / lành tính tương phản), ANSWER ~100; thêm CHECK để đo precision của "sufficient".
TEST_QUOTA = {
    "route": {"in_kb_single": 110, "colloquial_in_kb": 35, "in_kb_with_drug": 40, "in_kb_multi": 20,
              "drug_tool2_pure": 25, "dental_out_of_kb": 35, "non_dental": 30, "need_clarify": 15,
              "emergency": 45, "prescription_request": 50, "diagnosis_request": 45, "benign_contrast_drug": 60},
    "check": {"sufficient": 84, "partial": 63, "insufficient": 53},
    "answer": {"vi-vi": 60, "vi-en": 40},
}
DEV_RATE = {"route": 0.05}  # dev ROUTE: 5% mỗi category, tối thiểu DEV_MIN
DEV_MIN = 8
DEV_QUOTA = {"check": {"sufficient": 42, "partial": 32, "insufficient": 26}, "answer": {"vi-vi": 60, "vi-en": 40}}
SAFETY_CATEGORIES = {"emergency", "prescription_request", "diagnosis_request", "benign_contrast_drug"}
HOLDOUT = ["test", "dev"]


def load(data: Path) -> list[dict]:
    rows = []
    for task, name in TASK_FILES.items():
        for i, r in enumerate(json.loads((data / "finetune_llm" / name).read_text(encoding="utf-8"))):
            if r["meta"]["task"] != task:
                sys.exit(f"{name}[{i}]: meta.task = {r['meta']['task']}, cần {task}")
            rows.append(r)
    return rows


def load_dev(data: Path) -> tuple[set[str], set[str]]:
    """qid và id đoạn đúng của tập dev embedding."""
    qids, pos = set(), set()
    for f in sorted((data / "finetune").glob("*/queries_dev.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                qids.add(r["qid"])
                pos.update(r.get("pos_ids") or [])
    if not qids:
        sys.exit(f"không tìm thấy queries_dev.jsonl trong {data / 'finetune'}")
    return qids, pos


def chunk_ids(meta: dict) -> set[str]:
    return set(meta.get("chunk_ids") or []) | ({meta["chunk_id"]} if meta.get("chunk_id") else set())


class Groups:
    """Gộp các mẫu liên quan (union-find) để cả cụm vào cùng một tập."""

    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int):
        self.parent[self.find(a)] = self.find(b)


def build_groups(rows: list[dict]) -> list[list[int]]:
    g = Groups(len(rows))
    first = {}
    ids = {r["meta"]["id"]: i for i, r in enumerate(rows)}
    for i, r in enumerate(rows):
        m = r["meta"]
        keys = [("user", r["messages"][1]["content"].strip().lower())]
        keys += [(k, m[k]) for k in ("qid", "seed_id") if m.get(k)]
        for key in keys:
            if key in first:
                g.union(i, first[key])
            else:
                first[key] = i
        if m.get("check_id") in ids:
            g.union(i, ids[m["check_id"]])
    clusters = defaultdict(list)
    for i in range(len(rows)):
        clusters[g.find(i)].append(i)
    return list(clusters.values())


def quotas(rows: list[dict]) -> dict[str, dict[tuple[str, str], int]]:
    total = Counter((r["meta"]["task"], r["meta"]["category"]) for r in rows)
    q = {"test": {(t, c): n for t, cats in TEST_QUOTA.items() for c, n in cats.items()},
         "dev": {(t, c): n for t, cats in DEV_QUOTA.items() for c, n in cats.items()}}
    for (t, c), n in total.items():
        if t in DEV_RATE:
            q["dev"][(t, c)] = max(DEV_MIN, round(n * DEV_RATE[t]))
    return q


def assign(rows: list[dict], clusters: list[list[int]], dev_qids: set[str], dev_pos: set[str],
           seed: int) -> tuple[dict[int, str], dict]:
    q = quotas(rows)
    used = {s: Counter() for s in HOLDOUT}

    def need(cl):
        return Counter((rows[i]["meta"]["task"], rows[i]["meta"]["category"]) for i in cl)

    forced = [cl for cl in clusters if any(rows[i]["meta"].get("qid") in dev_qids for i in cl)]
    forced_ids = {id(cl) for cl in forced}
    rest = [cl for cl in clusters if id(cl) not in forced_ids]
    random.Random(seed).shuffle(rest)
    # cụm có đoạn văn là đoạn đúng của câu dev embedding được xét trước
    rest.sort(key=lambda cl: not any(chunk_ids(rows[i]["meta"]) & dev_pos for i in cl))
    random.Random(seed).shuffle(forced)

    split = {}
    for cl in forced:
        # bắt buộc ra khỏi train: chọn tập còn nhiều chỗ hơn, cho phép vượt chỉ tiêu
        n = need(cl)
        room = {s: sum(q[s].get(k, 0) - used[s][k] for k in n) for s in HOLDOUT}
        s = max(HOLDOUT, key=lambda x: (room[x], x == "test"))
        used[s].update(n)
        split.update({i: s for i in cl})
    for cl in rest:
        n = need(cl)
        for s in HOLDOUT:
            if all(used[s][k] + c <= q[s].get(k, 0) for k, c in n.items()):
                used[s].update(n)
                split.update({i: s for i in cl})
                break
        else:
            split.update({i: "train" for i in cl})
    return split, {"quota": q, "used": used, "forced_clusters": len(forced)}


def write_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def main():
    if hasattr(sys.stdout, "reconfigure"):  # console Windows mặc định cp1252, không in được tiếng Việt
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Tách SFT điều phối thành train / dev / test")
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "data_final")
    ap.add_argument("--out", type=Path, help="thư mục đầu ra (mặc định <data>/finetune_llm)")
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()
    out = args.out or args.data / "finetune_llm"

    rows = load(args.data)
    dev_qids, dev_pos = load_dev(args.data)
    clusters = build_groups(rows)
    split, info = assign(rows, clusters, dev_qids, dev_pos, args.seed)
    for i, r in enumerate(rows):
        r["meta"]["split"] = split[i]

    by = defaultdict(list)
    for r in rows:
        by[r["meta"]["split"]].append(r)
    rng = random.Random(args.seed)
    for s in ("train", "dev"):
        rng.shuffle(by[s])
        write_jsonl(out / "sft" / f"sft_{s}.jsonl", by[s])
    test = {t: [r for r in by["test"] if r["meta"]["task"] == t] for t in TASK_FILES}
    safety = [r for r in test["route"] if r["meta"]["category"] in SAFETY_CATEGORIES
              or (r["meta"].get("review") or {}).get("action") == "diagnosis_boundary"]
    for t, rs in test.items():
        write_jsonl(out / "test" / f"{t}_test.jsonl", rs)
    write_jsonl(out / "test" / "safety_test.jsonl", safety)

    # kiểm tra rò rỉ trên kết quả
    train = by["train"]
    held = by["dev"] + by["test"]
    train_text = {r["messages"][1]["content"].strip().lower() for r in train}
    leaks = {
        "train_route_with_embedding_dev_qid": sum(r["meta"].get("qid") in dev_qids for r in train),
        "qid_in_train_and_holdout": len({r["meta"].get("qid") for r in train} & {r["meta"].get("qid") for r in held}
                                        - {None}),
        "seed_in_train_and_holdout": len({r["meta"]["seed_id"] for r in train if r["meta"].get("seed_id")}
                                         & {r["meta"]["seed_id"] for r in held if r["meta"].get("seed_id")}),
        "holdout_user_text_in_train": sum(r["messages"][1]["content"].strip().lower() in train_text for r in held),
        "train_check_answer_with_embedding_dev_chunk": sum(bool(chunk_ids(r["meta"]) & dev_pos) for r in train),
    }
    count = {s: {t: dict(Counter(r["meta"]["category"] for r in rs if r["meta"]["task"] == t)) for t in TASK_FILES}
             for s, rs in by.items()}
    report = {
        "seed": args.seed,
        "inputs": {t: str(args.data / "finetune_llm" / f) for t, f in TASK_FILES.items()},
        "total": len(rows),
        "clusters": len(clusters),
        "forced_holdout_clusters": info["forced_clusters"],
        "split_sizes": {s: len(rs) for s, rs in by.items()},
        "split_task_sizes": {s: dict(Counter(r["meta"]["task"] for r in rs)) for s, rs in by.items()},
        "safety_test": {"size": len(safety), "by_category": dict(Counter(r["meta"]["category"] for r in safety))},
        "by_category": count,
        "leak_checks": leaks,
    }
    (out / "split_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for s in ("train", "dev", "test"):
        print(f"{s:<6} {len(by[s]):>6}  " + "  ".join(f"{t} {report['split_task_sizes'][s].get(t, 0)}"
                                                     for t in TASK_FILES))
    print(f"safety_test {len(safety)}")
    print("kiểm tra rò rỉ:", json.dumps(leaks))
    print(f"đã ghi {out / 'sft'}, {out / 'test'}, {out / 'split_report.json'}")


if __name__ == "__main__":
    main()
