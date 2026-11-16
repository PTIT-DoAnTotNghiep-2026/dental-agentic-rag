"""
So sánh cách gộp kết quả của Tool 1 (không dùng mô hình reranker), ghi kết quả ra một file JSON.

Tool 1 có hai danh sách cho mỗi câu hỏi, trong kho cùng ngôn ngữ: vector (mô hình nhúng fine-tune của nhóm) và BM25.
Script so sánh các cách gộp hai danh sách đó:
    rrf          cách hiện tại của benchmark_system.py: RRF, trọng số bằng nhau, k = 60
    wrrf         RRF có trọng số: w / (k + hạng vector) + (1 - w) / (k + hạng BM25)
    convex       cộng điểm đã chuẩn hóa: alpha * cosine + (1 - alpha) * BM25, mỗi điểm đưa về [0, 1] (min-max) trong
                 tập ứng viên của câu
    + doc cap    sau khi gộp, mỗi bài (doc_id) chỉ giữ tối đa 1 hoặc 2 đoạn ở đầu danh sách; các đoạn bị dời xuống cuối
Tham số (w, k, alpha) chọn trên queries_dev.jsonl, gộp 5 nhóm, riêng cho từng ngôn ngữ, theo mrr@10; kết quả báo trên
queries_test.jsonl (bài không dùng để huấn luyện hay chọn mô hình), kèm khoảng tin cậy 95% (bootstrap ghép cặp) và
p-value (kiểm định hoán vị ghép cặp, đảo dấu theo bài) so với rrf, cho hit@1, hit@3, hit@5 và mrr@10. hit@3 ứng với số
đoạn Tool 1 đưa vào CHECK. Ứng viên giống pipeline: CANDIDATES đoạn đầu của mỗi danh sách (--pool).

Dùng lại phần tải dữ liệu, BM25, mô hình nhúng của benchmark_system.py: hai file phải nằm cùng thư mục.

Cách chạy (cần HF_TOKEN đọc được tài khoản embedding):
    python benchmark_fusion.py --group all                  # cả 5 nhóm -> benchmark_fusion_<thời gian>.json
    python benchmark_fusion.py --group hoi-mieng --quick    # chạy thử
"""
import argparse
import json
import os
import random
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))  # molab bật PYTHONSAFEPATH: thêm thư mục script thủ công
import benchmark_system as bs  # noqa: E402

WRRF_W = [round(0.1 + 0.05 * i, 2) for i in range(18)]   # 0.10 .. 0.95
WRRF_K = [2, 5, 10, 20, 30, 60]
CONVEX_A = [round(0.05 * i, 2) for i in range(21)]        # 0.00 .. 1.00
DOC_CAPS = (2, 1)
BOOT = 2000
PERM = 10000  # số lần đảo dấu của kiểm định hoán vị
CI_METRICS = ("hit@1", "hit@3", "hit@5", "mrr@10")


def bm25_scores(bm: bs.Bm25, query: str) -> np.ndarray:
    """Điểm BM25 của mọi đoạn (cùng công thức Bm25.search)."""
    scores = np.zeros(len(bm.ids), dtype=np.float32)
    for tok in set(bs.tokenize(query)):
        if tok in bm.postings:
            idf, idx, tf = bm.postings[tok]
            scores[idx] += idf * tf * (bm.k1 + 1) / (tf + bm.norm[idx])
    return scores


def candidates(dense: np.ndarray, sparse: np.ndarray, ids: list[str], pool: int) -> list[dict]:
    """Ứng viên của một câu: `pool` đoạn đầu theo vector và theo BM25 (BM25 chỉ lấy đoạn có điểm > 0), kèm hạng và điểm
    ở cả hai danh sách (điểm lấy cả khi đoạn chỉ nằm trong một danh sách)."""
    d_top = np.argsort(-dense)[:pool]
    s_top = [i for i in np.argsort(-sparse)[:pool] if sparse[i] > 0]
    d_rank = {int(i): r for r, i in enumerate(d_top, 1)}
    s_rank = {int(i): r for r, i in enumerate(s_top, 1)}
    return [{"id": ids[i], "d": float(dense[i]), "s": float(sparse[i]), "rd": d_rank.get(i), "rs": s_rank.get(i)}
            for i in sorted(set(d_rank) | set(s_rank))]


def minmax(values: list[float]) -> list[float]:
    lo, hi = min(values), max(values)
    return [0.0] * len(values) if hi - lo < 1e-9 else [(v - lo) / (hi - lo) for v in values]


def fuse(cands: list[dict], method: str, **p) -> list[str]:
    if method == "dense":
        key = [c["d"] if c["rd"] else -1e9 for c in cands]
    elif method == "bm25":
        key = [c["s"] if c["rs"] else -1e9 for c in cands]
    elif method in ("rrf", "wrrf"):
        w, k = (0.5, bs.RRF_K) if method == "rrf" else (p["w"], p["k"])
        key = [(w / (k + c["rd"]) if c["rd"] else 0.0) + ((1 - w) / (k + c["rs"]) if c["rs"] else 0.0) for c in cands]
    elif method == "convex":
        nd, ns = minmax([c["d"] for c in cands]), minmax([c["s"] for c in cands])
        key = [p["alpha"] * a + (1 - p["alpha"]) * b for a, b in zip(nd, ns)]
    else:
        raise ValueError(method)
    order = sorted(range(len(cands)), key=lambda i: -key[i])
    return [cands[i]["id"] for i in order if key[i] > -1e9]


def doc_cap(ranked: list[str], doc_of: dict[str, str], cap: int) -> list[str]:
    """Mỗi bài giữ tối đa `cap` đoạn theo thứ tự; đoạn vượt mức dời xuống cuối (vẫn giữ thứ tự giữa chúng)."""
    kept, moved, seen = [], [], Counter()
    for c in ranked:
        doc = doc_of.get(c) or c
        (kept if seen[doc] < cap else moved).append(c)
        seen[doc] += 1
    return kept + moved


def mrr10(ranks: list[int | None]) -> float:
    return sum(1 / r for r in ranks if r is not None and r <= 10) / max(len(ranks), 1)


def ranks_of(queries: list[dict], method: str, cap: int = 0, **p) -> list[int | None]:
    out = []
    for q in queries:
        ranked = fuse(q["cands"], method, **p)
        if cap:
            ranked = doc_cap(ranked, q["doc_of"], cap)
        out.append(bs.best_rank(ranked, q["pos_ids"]))
    return out


def docs_in_top(queries: list[dict], method: str, cap: int = 0, top: int = 3, **p) -> float:
    """Số bài khác nhau trung bình trong `top` đoạn đầu (số đoạn đưa vào CHECK)."""
    total = 0
    for q in queries:
        ranked = fuse(q["cands"], method, **p)
        if cap:
            ranked = doc_cap(ranked, q["doc_of"], cap)
        total += len({q["doc_of"].get(c) or c for c in ranked[:top]})
    return round(total / max(len(queries), 1), 3)


def paired_diff(base: list[int | None], new: list[int | None], metric: str) -> np.ndarray:
    """Hiệu điểm từng câu (new - base) của một chỉ số, tính từ hạng của đoạn đúng."""
    if metric == "mrr@10":
        f = lambda r: 1 / r if r is not None and r <= 10 else 0.0  # noqa: E731
    else:
        k = int(metric.split("@")[1])
        f = lambda r: float(r is not None and r <= k)  # noqa: E731
    return np.array([f(b) - f(a) for a, b in zip(base, new)])


def paired_p(base: list[int | None], new: list[int | None], metric: str, docs: list[str], seed: int = 0) -> float:
    """p-value hai phía của kiểm định hoán vị ghép cặp cho hiệu trung bình (new - base). Các câu sinh từ cùng một bài
    (`docs`) không độc lập, nên được đảo dấu chung."""
    d = paired_diff(base, new, metric)
    if not len(d):
        return 1.0
    sums = np.bincount(np.unique(docs, return_inverse=True)[1], weights=d)
    signs = np.random.default_rng(seed).choice([-1.0, 1.0], size=(PERM, len(sums)))
    return round(float((1 + (np.abs(signs @ sums) >= abs(sums.sum()) - 1e-12).sum()) / (PERM + 1)), 4)


def paired_ci(base: list[int | None], new: list[int | None], metric: str, seed: int = 0) -> list[float]:
    """Hiệu (new - base) và khoảng tin cậy 95% bootstrap ghép cặp trên cùng câu."""
    d = paired_diff(base, new, metric)
    if not len(d):
        return [0.0, 0.0, 0.0]
    rng = np.random.default_rng(seed)
    boots = np.sort(d[rng.integers(0, len(d), (BOOT, len(d)))].mean(1))
    return [round(float(d.mean()), 4), round(float(boots[int(0.025 * BOOT)]), 4),
            round(float(boots[int(0.975 * BOOT) - 1]), 4)]


def build_queries(assets: bs.Assets, args) -> dict[str, list[dict]]:
    """Câu hỏi dev và test của mọi nhóm, kèm ứng viên đã tính sẵn (mỗi câu chỉ tìm trong kho cùng ngôn ngữ)."""
    out = {"dev": [], "test": []}
    for group in assets.groups:
        docs = assets.chunks(group)
        doc_of = {d["id"]: d.get("doc_id") or d["id"] for d in docs}
        lang_docs = {lang: [d for d in docs if d["lang"] == lang] for lang in bs.LANGS}
        bm25 = {lang: bs.Bm25([(d["id"], d["text"]) for d in ds]) for lang, ds in lang_docs.items()}
        model = f"bge-m3-ft-{group}"
        holder = {}

        def factory(model=model):
            if "e" not in holder:
                bs.log(f"  nạp {model} lên {args.device}")
                holder["e"] = bs.Embedder(assets.embed_path(model), args.device)
            return holder["e"]

        mat, _ = bs.corpus_vectors(assets, model, docs, factory)
        row_of = {d["id"]: i for i, d in enumerate(docs)}
        index = {lang: (mat[[row_of[d["id"]] for d in ds]], [d["id"] for d in ds]) for lang, ds in lang_docs.items()}
        for split, name in (("dev", "queries_dev.jsonl"), ("test", "queries_test.jsonl")):
            rows = [r for r in assets.queries(group, name) if r.get("lang") in bs.LANGS and r.get("pos_ids")]
            if args.quick and len(rows) > 40:
                rows = random.Random(42).sample(rows, 40)
            vecs = factory().embed([r["query"] for r in rows])
            for r, v in zip(rows, vecs):
                m, ids = index[r["lang"]]
                out[split].append({"qid": r["qid"], "group": group, "lang": r["lang"], "pos_ids": r["pos_ids"],
                                   "doc_of": doc_of,
                                   "cands": candidates(m @ v, bm25_scores(bm25[r["lang"]], r["query"]), ids,
                                                       args.pool)})
            bs.log(f"[{group}] {split}: {len(rows)} câu "
                   f"({', '.join(f'{k} {n}' for k, n in Counter(r['lang'] for r in rows).items())})")
        holder.clear()
        bs.free_gpu()
    return out


def tune(dev: list[dict]) -> dict:
    """Chọn tham số theo mrr@10 trên dev, riêng từng ngôn ngữ."""
    chosen = {}
    for lang in bs.LANGS:
        qs = [q for q in dev if q["lang"] == lang]
        base = mrr10(ranks_of(qs, "rrf"))
        grid_w = {(w, k): mrr10(ranks_of(qs, "wrrf", w=w, k=k)) for w in WRRF_W for k in WRRF_K}
        grid_a = {a: mrr10(ranks_of(qs, "convex", alpha=a)) for a in CONVEX_A}
        (w, k), wbest = max(grid_w.items(), key=lambda x: x[1])
        a, abest = max(grid_a.items(), key=lambda x: x[1])
        chosen[lang] = {
            "n_dev": len(qs), "rrf_dev_mrr10": round(base, 4),
            "wrrf": {"w": w, "k": k, "dev_mrr10": round(wbest, 4)},
            "convex": {"alpha": a, "dev_mrr10": round(abest, 4)},
            "best": "wrrf" if wbest >= abest else "convex",
            "grid_convex": {str(a): round(v, 4) for a, v in grid_a.items()},
            "grid_wrrf_top5": [{"w": w_, "k": k_, "dev_mrr10": round(v, 4)}
                               for (w_, k_), v in sorted(grid_w.items(), key=lambda x: -x[1])[:5]],
        }
        bs.log(f"[dev {lang}] n={len(qs)} rrf {base:.4f} | wrrf w={w} k={k} {wbest:.4f} | convex alpha={a} "
               f"{abest:.4f}")
    return chosen


def methods_for(chosen: dict) -> dict[str, dict]:
    """Tên phương pháp -> tham số theo ngôn ngữ."""
    def best(lang, cap=0):
        b = chosen[lang]["best"]
        p = {"alpha": chosen[lang]["convex"]["alpha"]} if b == "convex" else \
            {"w": chosen[lang]["wrrf"]["w"], "k": chosen[lang]["wrrf"]["k"]}
        return {"method": b, "cap": cap, **p}

    m = {
        "bm25": {lang: {"method": "bm25"} for lang in bs.LANGS},
        "dense_ft": {lang: {"method": "dense"} for lang in bs.LANGS},
        "rrf": {lang: {"method": "rrf"} for lang in bs.LANGS},
        "wrrf": {lang: {"method": "wrrf", "w": chosen[lang]["wrrf"]["w"], "k": chosen[lang]["wrrf"]["k"]}
                 for lang in bs.LANGS},
        "convex": {lang: {"method": "convex", "alpha": chosen[lang]["convex"]["alpha"]} for lang in bs.LANGS},
        "best": {lang: best(lang) for lang in bs.LANGS},
    }
    for cap in DOC_CAPS:
        m[f"rrf+cap{cap}"] = {lang: {"method": "rrf", "cap": cap} for lang in bs.LANGS}
        m[f"best+cap{cap}"] = {lang: best(lang, cap) for lang in bs.LANGS}
    return m


def evaluate(test: list[dict], methods: dict[str, dict]) -> dict:
    ranks, top3_docs = {}, {}
    for name, per_lang in methods.items():
        r = [None] * len(test)
        docs = []
        for lang, spec in per_lang.items():
            spec = dict(spec)
            method, cap = spec.pop("method"), spec.pop("cap", 0)
            idx = [i for i, q in enumerate(test) if q["lang"] == lang]
            sub = [test[i] for i in idx]
            for i, rank in zip(idx, ranks_of(sub, method, cap, **spec)):
                r[i] = rank
            docs.append((len(sub), docs_in_top(sub, method, cap, **spec)))
        ranks[name] = r
        top3_docs[name] = round(sum(n * v for n, v in docs) / max(sum(n for n, _ in docs), 1), 3)

    def block(sel):
        return {name: bs.rank_metrics([ranks[name][i] for i in sel]) for name in methods}

    out = {"pooled": {"all": block(range(len(test)))}, "by_group": {}, "macro_avg": {},
           "docs_in_top3": top3_docs, "ci_vs_rrf": {}, "p_vs_rrf": {}}
    docs = [q["doc_of"].get(q["pos_ids"][0]) or q["pos_ids"][0] for q in test]  # bài của đoạn đúng đầu tiên
    for lang in bs.LANGS:
        out["pooled"][lang] = block([i for i, q in enumerate(test) if q["lang"] == lang])
    groups = sorted({q["group"] for q in test})
    for g in groups:
        out["by_group"][g] = {sub: block([i for i, q in enumerate(test) if q["group"] == g
                                          and (sub == "all" or q["lang"] == sub)])
                              for sub in ("all", *bs.LANGS)}
    for name in methods:
        keys = [k for k in out["pooled"]["all"][name] if k != "n"]
        out["macro_avg"][name] = {k: round(sum(out["by_group"][g]["all"][name][k] for g in groups) / len(groups), 4)
                                  for k in keys}
    for name in methods:
        if name == "rrf":
            continue
        out["ci_vs_rrf"][name], out["p_vs_rrf"][name] = {}, {}
        for sub in ("all", *bs.LANGS):
            sel = [i for i, q in enumerate(test) if sub == "all" or q["lang"] == sub]
            base, new = [ranks["rrf"][i] for i in sel], [ranks[name][i] for i in sel]
            out["ci_vs_rrf"][name][sub] = {m: paired_ci(base, new, m) for m in CI_METRICS}
            out["p_vs_rrf"][name][sub] = {m: paired_p(base, new, m, [docs[i] for i in sel]) for m in CI_METRICS}
    out["ranks"] = [{"qid": q["qid"], "group": q["group"], "lang": q["lang"], "doc": docs[i],
                     **{n: ranks[n][i] for n in methods}} for i, q in enumerate(test)]
    return out


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="So sánh cách gộp vector + BM25 của Tool 1, không dùng mô hình reranker")
    ap.add_argument("--group", choices=bs.DISEASE_GROUPS + ["all"], default="all")
    ap.add_argument("--pool", type=int, default=bs.CANDIDATES,
                    help=f"số đoạn đầu mỗi danh sách đưa vào gộp (mặc định {bs.CANDIDATES}, như pipeline)")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--quick", action="store_true", help="tối đa 40 câu mỗi tập mỗi nhóm, để chạy thử")
    ap.add_argument("--embed-token", help="token tài khoản embedding (mặc định EMBED_HF_TOKEN hoặc HF_TOKEN)")
    ap.add_argument("--work-dir", type=Path, default=Path("benchmark_system_work"),
                    help="dùng chung work-dir với benchmark_system.py để không tải lại")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    groups = bs.DISEASE_GROUPS if args.group == "all" else [args.group]
    token = args.embed_token or bs.EMBED_HF_TOKEN or os.getenv("EMBED_HF_TOKEN") or os.getenv("HF_TOKEN") or None
    out_path = args.out or Path(f"benchmark_fusion_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    assets = bs.Assets(args.work_dir.resolve(), token, None, "-", "-", groups=groups, need_orchestrator=False,
                       need_base=False)
    assets.download()
    if args.device == "cuda" and not bs.torch_mod().cuda.is_available():
        raise SystemExit("không thấy GPU CUDA; chạy --device cpu (chậm hơn)")

    t0 = time.perf_counter()
    data = build_queries(assets, args)
    chosen = tune(data["dev"])
    methods = methods_for(chosen)
    result = evaluate(data["test"], methods)
    report = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "config": {"groups": groups, "pool": args.pool, "rrf_k": bs.RRF_K, "quick": args.quick,
                   "tune_split": "queries_dev.jsonl, gộp 5 nhóm, riêng từng ngôn ngữ, theo mrr@10",
                   "test_split": "queries_test.jsonl", "grid": {"wrrf_w": WRRF_W, "wrrf_k": WRRF_K,
                                                                "convex_alpha": CONVEX_A, "doc_caps": list(DOC_CAPS)}},
        "revisions": assets.revisions,
        "n": {"dev": dict(Counter(q["lang"] for q in data["dev"])), "test": dict(Counter(q["lang"] for q in data["test"]))},
        "tuned": chosen,
        "methods": methods,
        **result,
        "minutes": round((time.perf_counter() - t0) / 60, 1),
    }
    bs.write_report(out_path, report)

    keys = ["hit@1", "hit@3", "hit@5", "hit@10", "mrr@10"]
    print(f"\nqueries_test, gộp 5 nhóm (n = {len(data['test'])}); số bài khác nhau trong top 3; hiệu mrr@10 so với rrf")
    print(f"{'phương pháp':<14}" + "".join(f"{k:>9}" for k in keys) + f"{'bài/top3':>10}  Δmrr@10 [KTC 95%]")
    for name in methods:
        m = result["pooled"]["all"][name]
        ci = result["ci_vs_rrf"].get(name, {}).get("all", {}).get("mrr@10")
        pv = result["p_vs_rrf"].get(name, {}).get("all", {}).get("mrr@10")
        print(f"{name:<14}" + "".join(f"{m[k]:>9.3f}" for k in keys) + f"{result['docs_in_top3'][name]:>10.2f}  "
              + (f"{ci[0]:+.3f} [{ci[1]:+.3f}; {ci[2]:+.3f}] p={pv}" if ci else "mốc"))
    for lang in bs.LANGS:  # BM25 giúp khác nhau ở hai ngôn ngữ, nên xem hit@3 riêng từng ngôn ngữ
        print(f"hit@3 {lang}: " + ", ".join(f"{name} {result['pooled'][lang][name]['hit@3']:.3f}" for name in methods))
    for lang in bs.LANGS:
        c = chosen[lang]
        print(f"tham số {lang}: wrrf w={c['wrrf']['w']} k={c['wrrf']['k']}, convex alpha={c['convex']['alpha']}, "
              f"chọn {c['best']}")
    print(f"-> {out_path}")


if __name__ == "__main__":
    main()
