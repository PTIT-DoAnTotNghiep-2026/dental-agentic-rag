"""
Benchmark truy hồi với nhãn liên quan nhiều mức (pooling), tách riêng khỏi benchmark_system.py.

Vì sao cần: mỗi câu trong queries_test.jsonl được sinh từ một đoạn, và chỉ đoạn đó (pos_ids) được tính là đúng. Đoạn
khác trả lời được câu hỏi vẫn bị tính là sai, nên hit@k, MRR của phần `retrieval` thấp hơn thực tế. Benchmark này giữ
nguyên câu hỏi, kho đoạn và nhãn cũ, chỉ thêm một file nhãn mới (qrels.jsonl) cho một mẫu câu test.

Phương pháp được chấm (cùng mẫu câu, cùng câu hỏi đầu vào):
    bm25          BM25 trên kho cùng ngôn ngữ của nhóm
    dense_base    vector bge-m3 gốc, kho cùng ngôn ngữ của nhóm
    dense_ft      vector bge-m3 fine-tune của nhóm
    hybrid_base   RRF(dense_base, bm25)
    hybrid_ft     RRF(dense_ft, bm25)
    system        toàn hệ thống: ROUTE của LLM điều phối (an toàn, phạm vi, nhóm, công cụ, query_vi, query_en) rồi
                  Tool 1 đúng như pipeline (Retriever của benchmark_system.py: kho 5 nhóm, tách ngôn ngữ, 4 danh sách
                  gộp RRF, xen kẽ các nhóm ROUTE chọn). ROUTE không gọi Tool 1 (từ chối an toàn, ngoài phạm vi, chỉ
                  Tool 2) thì danh sách rỗng và câu bị tính là trượt. 3 đoạn đầu là các đoạn Tool 1 đưa vào CHECK.

Thang điểm của một cặp (câu hỏi, đoạn):
    0  không liên quan, hoặc chỉ cùng chủ đề chung
    1  liên quan một phần: có thông tin hữu ích nhưng không đủ để trả lời
    2  trả lời được câu hỏi
"Liên quan" có hai mức: strict (điểm 2) và lenient (điểm >= 1).

Chấm theo lượt (pooling có điểm dừng): mỗi câu luôn chấm đoạn gốc và --base-depth đoạn đầu của mọi phương pháp. Sau đó,
với mỗi phương pháp chưa gặp đoạn điểm 2, chấm thêm --step đoạn kế tiếp, tới tối đa MAX_DEPTH = 30. Khi `next` không
còn cặp nào, mọi đoạn đứng trước đoạn điểm 2 đầu tiên của mọi phương pháp đều đã có nhãn, nên hit@1/3/5/10/20/30 và
MRR@10 (cả strict và lenient) là chính xác, đúng bằng kết quả khi chấm đủ 30 đoạn của mọi phương pháp. nDCG@--base-depth
dùng mốc lý tưởng từ các đoạn đã chấm của câu, nên chỉ là chỉ số phụ. Người chấm không thấy phương pháp nào tìm ra
đoạn, cũng không biết đoạn nào là đoạn gốc.

Các lệnh:
    pool    (máy có GPU + Ollama, vd. molab) lấy mẫu câu test chia đều theo nhóm x ngôn ngữ, chạy 6 phương pháp tới độ
            sâu 30, ghi relevance_pool.json (mẫu, danh sách xếp hạng, nội dung mọi đoạn trong top 30, đầu ra ROUTE).
    next    (máy bất kỳ) ghi judge_batch_<n>.jsonl: các cặp cần chấm ở lượt tiếp theo, nhóm theo câu hỏi. Nhãn chấm
            xong ghi thêm vào qrels.jsonl, mỗi dòng {"qid", "chunk_id", "grade", "judge"}. Chạy lại tới khi hết cặp.
    human   (máy bất kỳ) xuất một mẫu cặp đã chấm ra .csv có cột grade để trống, cho người chấm độc lập.
    score   (máy bất kỳ) tính chỉ số, so với nhãn cũ trên cùng mẫu, khoảng tin cậy 95%, p-value của kiểm định hoán vị
            ghép cặp (đảo dấu theo bài, hiệu chỉnh Holm) và Cohen's kappa (--human).
    extend  (máy có GPU) thêm mô hình nhúng khác vào relevance_pool.json đã có, trên đúng mẫu câu cũ: với mỗi mô hình
            trong EXTRA_MODELS, chạy bản gốc và bản fine-tune (<tài khoản>/<tên>-ft-<nhóm>) tới độ sâu 30, ghi thêm
            các phương pháp <khóa>_base, <khóa>_ft. Nhãn đã chấm giữ nguyên; `next` chỉ đưa ra các cặp mới.

Cách chạy:
    # molab: xem notebooks/eval/benchmark_relevance_molab.ipynb; hoặc tự chạy (cần HF_TOKEN, Ollama có mô hình điều phối)
    python benchmark_relevance.py pool --orchestrator <tk>/qwen3.5-4b-orchestrator-merged \\
        --sft-data <tk>/dental-orchestrator-sft --ollama-model dental-orchestrator --out-dir relevance
    # máy bất kỳ, trong finetune/. Bộ câu và nhãn nằm ở <DATA> = ../data_pipeline/data/data_final/benchmark_retrieval_pooling,
    # kết quả ở <RESULTS> = ../data_pipeline/data/data_final/results_benchmark/retrieval_pooling
    python scripts/benchmark_relevance.py next <DATA>
    # molab: xem notebooks/eval/benchmark_relevance_molab.ipynb (Ô 9-11); token của tài khoản giữ mô hình đặt trong biến môi
    # trường HF_TOKEN_<TÀI KHOẢN viết hoa, ký tự khác chữ và số đổi thành _>
    python benchmark_relevance.py extend relevance --data-repo <tk>/dental-embedding-finetune \\
        --model e5=<tk khác> --model qwen3=<tk khác>
    python scripts/benchmark_relevance.py human <DATA> --n 200
    python scripts/benchmark_relevance.py score <DATA> --out <RESULTS>/relevance_metrics.json \\
        --human <DATA>/human_a.csv <DATA>/human_b.csv

Lệnh `pool` dùng lại phần tải dữ liệu, BM25, mô hình nhúng, ROUTE và Tool 1 của benchmark_system.py (hai file nằm cùng
thư mục). Lệnh `extend` cần torch, transformers, huggingface_hub. Các lệnh còn lại chỉ cần numpy.
"""
import argparse
import csv
import json
import math
import os
import random
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

EMBED_METHODS = ["bm25", "dense_base", "dense_ft", "hybrid_base", "hybrid_ft"]
METHODS = EMBED_METHODS + ["system"]
LANGS = ("vi", "en")
MAX_DEPTH = 30
HIT_KS = (1, 3, 5, 10, 20, 30)
MRR_K = 10
JUDGE_CHARS = 1500  # độ dài đoạn đưa đi chấm, bằng PASSAGE_CHARS của pipeline
SEED = 42
BOOT = 2000
PERM = 10000  # số lần đảo dấu của kiểm định hoán vị
CI_PAIRS = [("dense_ft", "dense_base"), ("hybrid_ft", "hybrid_base"), ("hybrid_ft", "bm25"), ("system", "hybrid_ft")]
POOL_FILE, QRELS_FILE = "relevance_pool.json", "qrels.jsonl"
# mô hình nhúng thêm bằng lệnh `extend`; cách mã hóa giống notebook fine-tune của từng mô hình
EXTRA_MODELS = {
    "e5": {"tag": "multilingual-e5-large", "base": "intfloat/multilingual-e5-large", "pooling": "mean",
           "query": "query: {}", "passage": "passage: {}", "query_max_len": 128},
    "qwen3": {"tag": "qwen3-embedding-0.6b", "base": "Qwen/Qwen3-Embedding-0.6B", "pooling": "last_token",
              "query": "Instruct: Given a dental health question, retrieve relevant passages that answer the "
                       "question\nQuery:{}", "passage": "{}", "query_max_len": 160},
}
PASSAGE_MAX_LEN = 512


def pool_methods(pool: dict) -> list[str]:
    return pool["config"]["methods"]


def log(msg: str):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# ---------------------------------------------------------------- pool (GPU + Ollama)

def sample_queries(rows: list[dict], per_cell: int, seed: int) -> list[dict]:
    out = []
    for lang in LANGS:
        cell = sorted((r for r in rows if r.get("lang") == lang and r.get("pos_ids")), key=lambda r: r["qid"])
        out += random.Random(f"{seed}-{lang}").sample(cell, min(per_cell, len(cell)))
    return out


def embedding_runs(bs, assets, group: str, rows: list[dict], device: str) -> dict[str, list[list[str]]]:
    """5 phương pháp của phần `retrieval` trong benchmark_system.py (eval_retrieval), tới độ sâu MAX_DEPTH."""
    docs = assets.chunks(group)
    lang_docs = {lang: [d for d in docs if d["lang"] == lang] for lang in LANGS}
    bm25 = {lang: bs.Bm25([(d["id"], d["text"]) for d in ds]) for lang, ds in lang_docs.items()}
    lists = {"bm25": [bm25[r["lang"]].search(r["query"], bs.EVAL_DEPTH) for r in rows]}
    row_of = {d["id"]: i for i, d in enumerate(docs)}
    for model in (bs.BASE, f"bge-m3-ft-{group}"):
        holder = {}

        def factory(model=model):
            if "e" not in holder:
                log(f"  nạp {model} lên {device}")
                holder["e"] = bs.Embedder(assets.embed_path(model), device)
            return holder["e"]

        mat, _ = bs.corpus_vectors(assets, model, docs, factory)
        index = {lang: (mat[[row_of[d["id"]] for d in ds]], [d["id"] for d in ds]) for lang, ds in lang_docs.items()}
        qvecs = factory().embed([r["query"] for r in rows])
        key = "base" if model == bs.BASE else "ft"
        lists[f"dense_{key}"] = [bs.dense_search(*index[r["lang"]], v, bs.EVAL_DEPTH) for r, v in zip(rows, qvecs)]
        lists[f"hybrid_{key}"] = [[d for d, _ in bs.rrf([a, b])][:bs.EVAL_DEPTH]
                                  for a, b in zip(lists[f"dense_{key}"], lists["bm25"])]
        holder.clear()
        bs.free_gpu()
    return {m: [rl[:MAX_DEPTH] for rl in lists[m]] for m in EMBED_METHODS}


def system_run(bs, llm, retriever, systems: dict, question: str) -> tuple[list[str], dict]:
    """ROUTE + Tool 1 lượt 1 của Pipeline.run / Pipeline.gather, lấy MAX_DEPTH đoạn thay vì final_k."""
    raw = llm.chat(systems["route"], question, "route")
    label = bs.normalize_route(bs.parse_json(raw), question)
    if label["safety"] == "none" and bs.EMERGENCY_RULES.search(question):
        label.update(safety="emergency", rule_override=True)
    route = {k: label.get(k) for k in ("safety", "scope", "groups", "tools", "query_vi", "query_en", "rule_override",
                                       "parse_error") if label.get(k) is not None}
    route["seconds"] = llm.last.get("seconds")
    if label["safety"] != "none" or label["scope"] in ("non_dental", "need_clarify") or "tool1" not in label["tools"]:
        route["tool1"] = False
        return [], route
    loaded = retriever.groups
    use = [g for g in (label["groups"] or loaded) if g in loaded] or loaded
    route.update(tool1=True, searched_groups=use)
    return [p["id"] for p in retriever.search(use, label["query_vi"], label["query_en"], MAX_DEPTH)], route


def cmd_pool(args):
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # molab bật PYTHONSAFEPATH
    import benchmark_system as bs

    groups = bs.DISEASE_GROUPS if args.group == "all" else [args.group]
    embed_token = args.embed_token or bs.EMBED_HF_TOKEN or os.getenv("EMBED_HF_TOKEN") or os.getenv("HF_TOKEN")
    orch_token = args.orch_token or bs.ORCH_HF_TOKEN or os.getenv("ORCH_HF_TOKEN") or os.getenv("HF_TOKEN")
    assets = bs.Assets(args.work_dir.resolve(), embed_token, orch_token, args.orchestrator, args.sft_data,
                       groups=groups, need_orchestrator=True, need_base=True, tokenizer_only=True)
    assets.download()
    if args.device == "cuda" and not bs.torch_mod().cuda.is_available():
        raise SystemExit("không thấy GPU CUDA")
    t0 = time.perf_counter()

    queries, doc_of = [], {}
    for group in groups:
        rows = sample_queries(assets.queries(group, "queries_test.jsonl"), args.per_cell, args.seed)
        log(f"[{group}] {len(rows)} câu ({', '.join(f'{k} {n}' for k, n in Counter(r['lang'] for r in rows).items())})")
        runs = embedding_runs(bs, assets, group, rows, args.device)
        doc_of.update({d["id"]: {**d, "group": group} for d in assets.chunks(group)})
        for i, r in enumerate(rows):
            queries.append({"qid": r["qid"], "group": group, "lang": r["lang"], "query": r["query"],
                            "original_query": r.get("original_query"), "pos_ids": r["pos_ids"],
                            "method": r.get("method"), "style": r.get("style"),
                            "runs": {m: runs[m][i] for m in EMBED_METHODS}})

    # toàn hệ thống: mọi mô hình nhúng fine-tune giữ trên GPU cùng LLM, như benchmark_system_molab.ipynb (--embed-keep 5)
    retriever = bs.Retriever(assets, args.device, top_k=MAX_DEPTH, keep=len(groups))
    log(f"[system] chuẩn bị chỉ mục nhóm {', '.join(groups)}")
    retriever.prepare(args.device)
    llm = bs.make_llm(args, assets)
    systems = bs.system_prompts(assets)
    for i, q in enumerate(queries, 1):
        question = q["original_query"] if args.system_input == "original" and q["original_query"] else q["query"]
        try:
            q["runs"]["system"], q["route"] = system_run(bs, llm, retriever, systems, question)
        except Exception as e:  # noqa: BLE001  một câu lỗi không dừng cả lượt chạy; tính là trượt
            log(f"  lỗi ở {q['qid']}: {type(e).__name__}: {e}")
            q["runs"]["system"], q["route"] = [], {"error": f"{type(e).__name__}: {e}", "tool1": False}
        q["system_input"] = question
        if i % 20 == 0 or i == len(queries):
            log(f"  system {i}/{len(queries)}")

    passages = {}
    for q in queries:
        for cid in {*q["pos_ids"], *(c for m in METHODS for c in q["runs"][m])}:
            d = doc_of[cid]
            passages[cid] = {"group": d["group"], "lang": d["lang"], "doc_id": d.get("doc_id"),
                             "title": d.get("title"), "source": d.get("source"), "url": d.get("url"),
                             "text": bs.trim(d["text"], JUDGE_CHARS)}

    def route_kind(r: dict) -> str:
        if r.get("error"):
            return "error"
        if r.get("tool1"):
            return "tool1"
        return f"{r.get('safety')}/{r.get('scope')}/{','.join(r.get('tools') or [])}"

    args.out_dir.mkdir(parents=True, exist_ok=True)
    route_stats = Counter(route_kind(q["route"]) for q in queries)
    report = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "config": {"groups": groups, "per_cell": args.per_cell, "seed": args.seed, "max_depth": MAX_DEPTH,
                   "methods": METHODS, "rrf_k": bs.RRF_K, "candidates": bs.CANDIDATES,
                   "test_split": "queries_test.jsonl", "system_input": args.system_input,
                   "orchestrator": f"ollama:{args.ollama_model}", "gguf": f"{args.gguf_repo}/{args.gguf_file}"
                   if args.gguf_repo else None,
                   "embedding_models": {g: retriever.model_for(g) for g in groups},
                   "scale": {"0": "không liên quan", "1": "liên quan một phần", "2": "trả lời được câu hỏi"}},
        "revisions": assets.revisions,
        "n_queries": len(queries), "n_passages": len(passages), "route": dict(route_stats),
        "queries": queries, "passages": passages,
        "minutes": round((time.perf_counter() - t0) / 60, 1),
    }
    path = args.out_dir / POOL_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    log(f"{len(queries)} câu, {len(passages)} đoạn khác nhau trong top {MAX_DEPTH}; ROUTE: {dict(route_stats)} -> {path}")


# ---------------------------------------------------------------- extend (GPU)

class ExtraEmbedder:
    """Mô hình nhúng trong EXTRA_MODELS (bản gốc hoặc fine-tune), mã hóa như notebook fine-tune: trọng số fp32,
    autocast bf16 trên GPU, vector chuẩn hóa độ dài 1."""

    def __init__(self, spec: dict, path: str, token: str | None, device: str):
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.torch, self.spec, self.device = torch, spec, device
        if spec["pooling"] == "last_token":  # lấy token cuối: phải đệm bên trái
            self.tokenizer = AutoTokenizer.from_pretrained(spec["base"], padding_side="left")
            self.end_id = self.tokenizer.convert_tokens_to_ids("<|endoftext|>")
            self.append_end = self.tokenizer("a")["input_ids"][-1] != self.end_id
            self.model = AutoModel.from_pretrained(path, token=token, attn_implementation="sdpa")
        else:
            self.tokenizer = AutoTokenizer.from_pretrained(spec["base"])
            self.model = AutoModel.from_pretrained(path, token=token, add_pooling_layer=False)
        self.model = self.model.to(device).eval()

    def _tokens(self, texts: list[str], max_len: int):
        if self.spec["pooling"] == "last_token" and self.append_end:
            ids = self.tokenizer(texts, truncation=True, max_length=max_len - 1)["input_ids"]
            return self.tokenizer.pad({"input_ids": [x + [self.end_id] for x in ids]}, padding=True,
                                      return_tensors="pt")
        return self.tokenizer(texts, padding=True, truncation=True, max_length=max_len, return_tensors="pt")

    def embed(self, texts: list[str], max_len: int, batch: int = 64) -> np.ndarray:
        torch = self.torch
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]), reverse=True)
        out = np.zeros((len(texts), self.model.config.hidden_size), dtype=np.float32)
        with torch.no_grad():
            for start in range(0, len(order), batch):
                part = order[start:start + batch]
                tokens = self._tokens([texts[i] for i in part], max_len).to(self.device)
                with torch.autocast("cuda", dtype=torch.bfloat16, enabled=self.device == "cuda"):
                    hidden = self.model(**tokens).last_hidden_state.float()
                if self.spec["pooling"] == "last_token":
                    vec = hidden[:, -1]
                else:
                    mask = tokens["attention_mask"].unsqueeze(-1).float()
                    vec = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
                out[part] = torch.nn.functional.normalize(vec, dim=-1).cpu().numpy()
        return out

    def close(self):
        del self.model
        if self.device == "cuda":
            self.torch.cuda.empty_cache()


def account_token(account: str) -> str | None:
    return os.getenv("HF_TOKEN_" + "".join(c if c.isalnum() else "_" for c in account.upper())) or os.getenv("HF_TOKEN")


def cmd_extend(args):
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # molab bật PYTHONSAFEPATH
    import benchmark_system as bs
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import RepositoryNotFoundError

    models = dict(m.split("=", 1) for m in args.model)
    unknown = sorted(set(models) - set(EXTRA_MODELS))
    if unknown:
        raise SystemExit(f"không biết mô hình {unknown}; chọn trong {sorted(EXTRA_MODELS)}")
    pool = load_pool(args.dir)
    methods = pool_methods(pool)
    t0 = time.perf_counter()
    for group in sorted({q["group"] for q in pool["queries"]}):
        rows = [q for q in pool["queries"] if q["group"] == group]
        docs = bs.read_jsonl(Path(hf_hub_download(args.data_repo, f"{group}/chunks.jsonl", repo_type="dataset",
                                                  token=os.getenv("HF_TOKEN"))))
        ids = {lang: [d["id"] for d in docs if d["lang"] == lang] for lang in LANGS}
        cols = {lang: [i for i, d in enumerate(docs) if d["lang"] == lang] for lang in LANGS}
        known = {lang: set(v) for lang, v in ids.items()}
        lost = [p for q in rows for p in q["pos_ids"] if p not in known[q["lang"]]]
        if lost:
            raise SystemExit(f"[{group}] {args.data_repo} không khớp kho đã dùng khi gom: thiếu {lost[:3]}")
        for key, account in models.items():
            spec = EXTRA_MODELS[key]
            for kind, path in (("base", spec["base"]), ("ft", f"{account}/{spec['tag']}-ft-{group}")):
                name = f"{key}_{kind}"
                token = account_token(account) if kind == "ft" else None
                log(f"[{group}] {name}: {path}, {len(docs)} đoạn, {len(rows)} câu")
                try:
                    emb = ExtraEmbedder(spec, path, token, args.device)
                except (RepositoryNotFoundError, OSError) as e:
                    if kind == "base" or args.missing_ft != "base":
                        raise SystemExit(f"không tải được {path} ({type(e).__name__}): kiểm tra tên tài khoản và token "
                                         f"HF_TOKEN_<TÀI KHOẢN>; nhóm không có bản fine-tune thì thêm "
                                         f"--missing-ft base") from e
                    log(f"  không có {path}: dùng kết quả của bản gốc")
                    for q in rows:
                        q["runs"][name] = q["runs"][f"{key}_base"]
                else:
                    mat = emb.embed([spec["passage"].format(d["text"]) for d in docs], PASSAGE_MAX_LEN)
                    qvecs = emb.embed([spec["query"].format(q["query"]) for q in rows], spec["query_max_len"])
                    emb.close()
                    for q, v in zip(rows, qvecs):
                        scores = mat[cols[q["lang"]]] @ v
                        q["runs"][name] = [ids[q["lang"]][i] for i in np.argsort(-scores)[:MAX_DEPTH]]
                if name not in methods:
                    methods.append(name)
        doc_of = {d["id"]: d for d in docs}
        for q in rows:
            for cid in {c for run in q["runs"].values() for c in run} - set(pool["passages"]):
                d = doc_of[cid]
                pool["passages"][cid] = {"group": group, "lang": d["lang"], "doc_id": d.get("doc_id"),
                                         "title": d.get("title"), "source": d.get("source"), "url": d.get("url"),
                                         "text": bs.trim(d["text"], JUDGE_CHARS)}
    pool["n_passages"] = len(pool["passages"])
    pool["config"].setdefault("extra_models", {}).update(
        {k: {"account": a, **EXTRA_MODELS[k], "data_repo": args.data_repo} for k, a in models.items()})
    pool["extended_at"] = datetime.now().isoformat(timespec="seconds")
    path = args.dir / POOL_FILE
    backup = args.dir / "relevance_pool.before_extend.json"
    if not backup.exists():
        backup.write_bytes(path.read_bytes())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(pool, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    log(f"các phương pháp: {methods}; {pool['n_passages']} đoạn; {(time.perf_counter() - t0) / 60:.1f} phút -> {path}")


# ---------------------------------------------------------------- nhãn

def load_pool(folder: Path) -> dict:
    return json.loads((folder / POOL_FILE).read_text(encoding="utf-8"))


def read_labels(path: Path) -> dict[tuple[str, str], int]:
    """(qid, chunk_id) -> điểm, từ .jsonl hoặc .csv (cột qid, chunk_id, grade); bỏ dòng chưa chấm. Một cặp có nhiều
    dòng thì lấy dòng cuối."""
    if not path.exists():
        return {}
    if path.suffix == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    else:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    out = {}
    for r in rows:
        g = str(r.get("grade", "")).strip()
        if g == "":
            continue
        if g not in ("0", "1", "2"):
            raise SystemExit(f"{path}: điểm không hợp lệ {g!r} ở {r.get('qid')} / {r.get('chunk_id')}")
        out[(r["qid"], r["chunk_id"])] = int(g)
    return out


def needed(q: dict, labels: dict, base_depth: int, step: int | None) -> list[str]:
    """Đoạn chưa có nhãn mà câu q cần: đoạn gốc, base_depth đoạn đầu của mọi phương pháp, và với mỗi phương pháp các
    đoạn đứng trước đoạn điểm 2 đầu tiên đã biết (tối đa `step` đoạn mỗi phương pháp mỗi lượt; None = không giới hạn)."""
    want = dict.fromkeys(c for c in q["pos_ids"] if (q["qid"], c) not in labels)
    for ranked in q["runs"].values():
        want.update(dict.fromkeys(c for c in ranked[:base_depth] if (q["qid"], c) not in labels))
        extra = 0
        for c in ranked[:MAX_DEPTH]:
            g = labels.get((q["qid"], c))
            if g == 2:
                break
            if g is None:
                if step is not None and extra >= step:
                    break
                want[c] = None
                extra += 1
    return list(want)


def cmd_next(args):
    pool = load_pool(args.dir)
    labels = read_labels(args.dir / QRELS_FILE)
    batch, total = [], 0
    for q in pool["queries"]:
        todo = needed(q, labels, args.base_depth, args.step)
        if not todo:
            continue
        random.Random(f"{SEED}-{q['qid']}-{len(labels)}").shuffle(todo)
        batch.append({"qid": q["qid"], "lang": q["lang"], "query": q["query"],
                      "passages": [{"chunk_id": c, "title": pool["passages"][c]["title"],
                                    "text": pool["passages"][c]["text"]} for c in todo]})
        total += len(todo)
    remaining = sum(len(needed(q, labels, args.base_depth, None)) for q in pool["queries"])
    if not batch:
        print(f"đủ nhãn: {len(labels)} cặp đã chấm, không còn cặp nào cần chấm. Chạy `score`.")
        return
    n = len(list(args.dir.glob("judge_batch_*.jsonl"))) + 1
    path = args.dir / f"judge_batch_{n:02d}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for b in batch:
            f.write(json.dumps(b, ensure_ascii=False) + "\n")
    print(f"lượt {n}: {total} cặp của {len(batch)} câu -> {path}\n"
          f"đã chấm {len(labels)} cặp; nếu mọi đoạn trong lượt này đều không đạt điểm 2 thì tối đa còn {remaining} cặp")


def cmd_human(args):
    pool = load_pool(args.dir)
    labels = read_labels(args.dir / QRELS_FILE)
    lang_of = {q["qid"]: q for q in pool["queries"]}
    pairs = sorted(k for k in labels if k[0] in lang_of)
    rng = random.Random(args.seed)
    picked = []
    for lang in LANGS:
        cell = [k for k in pairs if lang_of[k[0]]["lang"] == lang]
        picked += rng.sample(cell, min(args.n // len(LANGS), len(cell)))
    rng.shuffle(picked)
    out = args.out or args.dir / "human_template.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["qid", "lang", "query", "chunk_id", "title", "text", "grade"])
        w.writeheader()
        for qid, cid in picked:
            q, p = lang_of[qid], pool["passages"][cid]
            w.writerow({"qid": qid, "lang": q["lang"], "query": q["query"], "chunk_id": cid, "title": p["title"],
                        "text": p["text"], "grade": ""})
    print(f"{len(picked)} cặp -> {out}. Mỗi người chấm điền cột grade trên một bản sao riêng, không xem qrels.jsonl.")


# ---------------------------------------------------------------- chỉ số

def query_metrics(ranked: list[str], grades: dict[str, int], min_grade: int, ndcg_k: int) -> dict:
    rel = [grades.get(c, 0) >= min_grade for c in ranked[:MAX_DEPTH]]
    first = next((i for i, x in enumerate(rel, 1) if x), None)
    out = {f"hit@{k}": float(first is not None and first <= k) for k in HIT_KS}
    out[f"mrr@{MRR_K}"] = 1 / first if first and first <= MRR_K else 0.0
    gains = [grades.get(c, 0) for c in ranked[:ndcg_k]]
    ideal = sorted(grades.values(), reverse=True)[:ndcg_k]
    idcg = sum(g / math.log2(i + 1) for i, g in enumerate(ideal, 1))
    out[f"ndcg@{ndcg_k}"] = sum(g / math.log2(i + 1) for i, g in enumerate(gains, 1)) / idcg if idcg else 0.0
    return out


def average(items: list[dict]) -> dict:
    return {"n": len(items), **{k: round(sum(x[k] for x in items) / len(items), 4) for k in items[0]}} if items \
        else {"n": 0}


def paired_ci(a: list[float], b: list[float], docs: list[str], seed: int = 0) -> list[float]:
    """Hiệu trung bình (a - b) và khoảng tin cậy 95% bằng bootstrap ghép cặp theo bài: mỗi lần lấy mẫu có hoàn lại các
    bài (`docs`), mỗi bài mang theo mọi câu sinh từ nó, giống đơn vị đảo dấu của paired_p."""
    d = np.array(a) - np.array(b)
    if not len(d):
        return [0.0, 0.0, 0.0]
    inv = np.unique(docs, return_inverse=True)[1]
    sums, counts = np.bincount(inv, weights=d), np.bincount(inv).astype(float)
    picks = np.random.default_rng(seed).integers(0, len(sums), (BOOT, len(sums)))
    boots = np.sort(sums[picks].sum(1) / counts[picks].sum(1))
    return [round(float(d.mean()), 4), round(float(boots[int(0.025 * BOOT)]), 4),
            round(float(boots[int(0.975 * BOOT) - 1]), 4)]


def paired_p(a: list[float], b: list[float], docs: list[str], seed: int = 0) -> float:
    """p-value hai phía của kiểm định hoán vị ghép cặp cho hiệu trung bình (a - b). Giả thuyết không: hai phương pháp
    ngang nhau, nên dấu của hiệu số là ngẫu nhiên. Các câu sinh từ cùng một bài (`docs`) không độc lập, nên được đảo
    dấu chung."""
    d = np.array(a) - np.array(b)
    if not len(d):
        return 1.0
    sums = np.bincount(np.unique(docs, return_inverse=True)[1], weights=d)  # tổng hiệu số của từng bài
    signs = np.random.default_rng(seed).choice([-1.0, 1.0], size=(PERM, len(sums)))
    extreme = np.abs(signs @ sums) >= abs(sums.sum()) - 1e-12
    return round(float((1 + extreme.sum()) / (PERM + 1)), 4)


def holm(pvalues: list[float]) -> list[float]:
    """Hiệu chỉnh Holm cho một họ phép so sánh: p nhỏ thứ i (từ 0) nhân với (m - i), giữ thứ tự không giảm."""
    order = sorted(range(len(pvalues)), key=lambda i: pvalues[i])
    out, running = [0.0] * len(pvalues), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(pvalues) - rank) * pvalues[i]))
        out[i] = round(running, 4)
    return out


def kappa(x: list[int], y: list[int], weighted: bool = False) -> float | None:
    """Cohen's kappa trên thang 0..2; weighted: trọng số tuyến tính (lệch 1 mức bị phạt một nửa)."""
    if not x:
        return None
    cats = (0, 1, 2)
    w = [[abs(i - j) / 2 if weighted else float(i != j) for j in cats] for i in cats]
    obs = sum(w[a][b] for a, b in zip(x, y)) / len(x)
    px, py = Counter(x), Counter(y)
    exp = sum(w[i][j] * px[i] * py[j] for i in cats for j in cats) / len(x) ** 2
    return round(1 - obs / exp, 4) if exp else None


def agreement(a: dict, b: dict) -> dict:
    keys = sorted(set(a) & set(b))
    x, y = [a[k] for k in keys], [b[k] for k in keys]
    binary = lambda v, t: [2 * int(g >= t) for g in v]  # noqa: E731
    return {"n": len(keys), "exact": round(sum(i == j for i, j in zip(x, y)) / len(keys), 4) if keys else None,
            "kappa": kappa(x, y), "kappa_linear": kappa(x, y, weighted=True),
            "kappa_strict": kappa(binary(x, 2), binary(y, 2)), "kappa_lenient": kappa(binary(x, 1), binary(y, 1))}


def cmd_score(args):
    pool = load_pool(args.dir)
    labels = read_labels(args.dir / QRELS_FILE)
    queries = pool["queries"]
    METHODS = pool_methods(pool)  # noqa: N806  gồm cả phương pháp thêm bằng `extend`
    extra = [k for k in EXTRA_MODELS if f"{k}_ft" in METHODS]
    ci_pairs = CI_PAIRS + [(f"{k}_ft", f"{k}_base") for k in extra] + [(f"{k}_ft", "dense_ft") for k in extra]
    missing = sum(len(needed(q, labels, args.base_depth, None)) for q in queries)
    if missing and not args.partial:
        raise SystemExit(f"còn {missing} cặp cần chấm: chạy `next` cho tới khi hết (hoặc --partial để xem tạm, đoạn "
                         f"chưa chấm tính là không liên quan)")
    grades = {q["qid"]: {c: g for (qid, c), g in labels.items() if qid == q["qid"]} for q in queries}
    nk = args.base_depth

    def per(m, q, level):
        return query_metrics(q["runs"].get(m, []), grades[q["qid"]], level, nk)

    def table(sel, level):
        return {m: average([per(m, q, level) for q in sel]) for m in METHODS}

    def single(sel):  # nhãn cũ: chỉ pos_ids, điểm 2
        return {m: {k: v for k, v in average([query_metrics(q["runs"].get(m, []), {p: 2 for p in q["pos_ids"]}, 2, nk)
                                              for q in sel]).items() if not k.startswith("ndcg")} for m in METHODS}

    subsets = {"all": queries} | {lang: [q for q in queries if q["lang"] == lang] for lang in LANGS}
    result = {"n_queries": len(queries), "n_labels": len(labels), "complete": not missing, "unjudged_needed": missing,
              "base_depth": nk, "max_depth": MAX_DEPTH, "strict": {}, "lenient": {}, "single_label": {}}
    for name, sel in subsets.items():
        result["strict"][name] = table(sel, 2)
        result["lenient"][name] = table(sel, 1)
        result["single_label"][name] = single(sel)
    groups = sorted({q["group"] for q in queries})
    result["by_group_strict"] = {g: table([q for q in queries if q["group"] == g], 2) for g in groups}
    # hit@3 ứng với số đoạn Tool 1 đưa vào CHECK (FINAL_K = 3); hit@20, hit@30 là trần của danh sách ứng viên
    ci_keys = ("hit@1", "hit@3", "hit@5", "hit@10", "hit@20", "hit@30", f"mrr@{MRR_K}")
    # đơn vị lấy mẫu của bootstrap và của kiểm định hoán vị: bài = phần trước "#" trong id của đoạn gốc
    docs = [q["pos_ids"][0].split("#")[0] for q in queries]
    result["ci_strict"] = {}
    for a, b in ci_pairs:
        result["ci_strict"][f"{a} - {b}"] = {
            k: paired_ci([per(a, q, 2)[k] for q in queries], [per(b, q, 2)[k] for q in queries], docs)
            for k in ci_keys}
    # p-value của cùng các cặp, cùng các chỉ số
    result["p_strict"] = {f"{a} - {b}": {k: paired_p([per(a, q, 2)[k] for q in queries],
                                                     [per(b, q, 2)[k] for q in queries], docs) for k in ci_keys}
                          for a, b in ci_pairs}
    result["p_strict_holm"] = {pair: {} for pair in result["p_strict"]}
    for k in ci_keys:  # họ phép so sánh: mọi cặp phương pháp của cùng một chỉ số
        for pair, p in zip(result["p_strict"], holm([v[k] for v in result["p_strict"].values()])):
            result["p_strict_holm"][pair][k] = p
    result["p_note"] = {"test": "kiểm định hoán vị ghép cặp, hai phía, đảo dấu theo bài", "permutations": PERM,
                        "documents": len(set(docs)), "holm_family": "các cặp phương pháp của cùng một chỉ số"}

    pool_ids = {q["qid"]: {*q["pos_ids"], *(c for m in METHODS for c in q["runs"].get(m, []))} for q in queries}
    n_strict = [sum(g == 2 for c, g in grades[q["qid"]].items() if c in pool_ids[q["qid"]]) for q in queries]
    gold = [grades[q["qid"]].get(p) for q in queries for p in q["pos_ids"]]
    result["labels"] = {
        "grade_counts": {str(g): Counter(labels.values())[g] for g in (0, 1, 2)},
        "strict_relevant_per_query": {"mean": round(sum(n_strict) / max(len(n_strict), 1), 2),
                                      "min": min(n_strict, default=0), "max": max(n_strict, default=0)},
        "gold_grade_counts": {str(g): Counter(gold)[g] for g in (0, 1, 2, None)},
        "queries_without_strict_relevant": sum(n == 0 for n in n_strict),
        "judges": dict(Counter(r.get("judge") for r in map(json.loads, open(args.dir / QRELS_FILE, encoding="utf-8"))
                               if r.get("judge"))) if (args.dir / QRELS_FILE).exists() else {},
    }
    result["route"] = pool.get("route")
    if args.human:
        humans = {p.stem: read_labels(p) for p in args.human}
        result["agreement"] = {f"{n} vs qrels": agreement(h, labels) for n, h in humans.items()}
        names = list(humans)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                result["agreement"][f"{a} vs {b}"] = agreement(humans[a], humans[b])

    out = args.out or args.dir / "relevance_metrics.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    keys = [f"hit@{k}" for k in HIT_KS] + [f"mrr@{MRR_K}", f"ndcg@{nk}"]
    head = f"{'phương pháp':<12}" + "".join(f"{k:>9}" for k in keys)

    def show(title, tab):
        print(f"\n{title}\n{head}")
        for m in METHODS:
            r = tab[m]
            print(f"{m:<12}" + "".join(f"{r[k]:>9.3f}" if k in r else f"{'-':>9}" for k in keys))

    note = "" if not missing else f"  (TẠM: còn {missing} cặp chưa chấm)"
    show(f"Nhãn mới, strict (điểm 2), n = {len(queries)} câu{note}", result["strict"]["all"])
    show("Nhãn mới, lenient (điểm >= 1)", result["lenient"]["all"])
    show("Nhãn cũ (chỉ đoạn gốc), cùng mẫu", result["single_label"]["all"])
    for lang in LANGS:
        show(f"Nhãn mới, strict, {lang} (n = {len(subsets[lang])})", result["strict"][lang])
    print(f"\nHiệu strict [KTC 95%, bootstrap ghép cặp theo bài, {BOOT} lần]")
    for pair, v in result["ci_strict"].items():
        print(f"  {pair}")
        print("    " + "  ".join(f"{k} {d:+.3f} [{lo:+.3f}; {hi:+.3f}]" for k, (d, lo, hi) in v.items()))
    print(f"\np-value strict: kiểm định hoán vị ghép cặp theo bài ({result['p_note']['documents']} bài, {PERM} lần); "
          f"trong ngoặc là p sau hiệu chỉnh Holm")
    for pair, v in result["p_strict"].items():
        print(f"  {pair}")
        print("    " + "  ".join(f"{k} {p:.4f} ({result['p_strict_holm'][pair][k]:.4f})" for k, p in v.items()))
    lab = result["labels"]
    print(f"\nĐiểm: {lab['grade_counts']}; đoạn gốc: {lab['gold_grade_counts']}; đoạn điểm 2 mỗi câu: "
          f"{lab['strict_relevant_per_query']}; ROUTE: {result['route']}")
    for name, a in result.get("agreement", {}).items():
        print(f"Đồng thuận {name}: n={a['n']}, khớp {a['exact']}, kappa {a['kappa']}, tuyến tính {a['kappa_linear']}, "
              f"strict {a['kappa_strict']}, lenient {a['kappa_lenient']}")
    print(f"-> {out}")


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Benchmark truy hồi với nhãn liên quan nhiều mức (pooling)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("pool", help="chạy 6 phương pháp trên mẫu câu test, ghi relevance_pool.json (GPU + Ollama)")
    p.add_argument("--group", default="all", help="all hoặc một nhóm bệnh")
    p.add_argument("--per-cell", type=int, default=10, help="số câu mỗi nhóm mỗi ngôn ngữ (mặc định 10: 100 câu)")
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--system-input", choices=["query", "original"], default="query",
                   help="câu đưa vào ROUTE: query (giống đầu vào của mô hình nhúng, mặc định) hoặc original_query")
    p.add_argument("--orchestrator", required=True, help="repo mô hình điều phối (chỉ lấy tokenizer)")
    p.add_argument("--sft-data", required=True, help="dataset dental-orchestrator-sft (lấy system prompt ROUTE)")
    p.add_argument("--ollama-model", default="dental-orchestrator")
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    p.add_argument("--gguf-repo")
    p.add_argument("--gguf-file")
    p.add_argument("--num-ctx", type=int, default=4096)
    p.add_argument("--no-format", action="store_true")
    p.add_argument("--device", default="cuda")
    p.add_argument("--embed-token")
    p.add_argument("--orch-token")
    p.add_argument("--work-dir", type=Path, default=Path("benchmark_system_work"),
                   help="dùng chung work-dir với benchmark_system.py để không tải lại")
    p.add_argument("--out-dir", type=Path, default=Path("relevance"))
    p.set_defaults(func=cmd_pool, llm_backend="ollama", quant="none")

    p = sub.add_parser("extend", help="thêm mô hình nhúng khác vào relevance_pool.json đã có (GPU)")
    p.add_argument("dir", type=Path, help="thư mục chứa relevance_pool.json")
    p.add_argument("--model", action="append", required=True, metavar="KHÓA=TÀI_KHOẢN",
                   help=f"mô hình và tài khoản Hugging Face giữ bản fine-tune; khóa: {', '.join(EXTRA_MODELS)}")
    p.add_argument("--data-repo", required=True, help="dataset dental-embedding-finetune chứa <nhóm>/chunks.jsonl")
    p.add_argument("--missing-ft", choices=["error", "base"], default="error",
                   help="nhóm không có repo fine-tune: dừng (mặc định) hoặc dùng kết quả của bản gốc")
    p.add_argument("--device", default="cuda")
    p.set_defaults(func=cmd_extend)

    for name, func, text in (("next", cmd_next, "ghi lượt cặp cần chấm tiếp theo"),
                             ("score", cmd_score, "tính chỉ số từ qrels.jsonl"),
                             ("human", cmd_human, "xuất mẫu cặp cho người chấm")):
        p = sub.add_parser(name, help=text)
        p.add_argument("dir", type=Path, help="thư mục chứa relevance_pool.json và qrels.jsonl")
        p.add_argument("--base-depth", type=int, default=5, help="số đoạn đầu mỗi phương pháp luôn được chấm")
        p.set_defaults(func=func)
        if name == "next":
            p.add_argument("--step", type=int, default=5, help="số đoạn chấm thêm mỗi phương pháp mỗi lượt")
        if name == "score":
            p.add_argument("--human", type=Path, nargs="*", default=[])
            p.add_argument("--partial", action="store_true", help="tính tạm khi chưa chấm đủ")
            p.add_argument("--out", type=Path, help="file kết quả (mặc định <dir>/relevance_metrics.json)")
        if name == "human":
            p.add_argument("--n", type=int, default=200)
            p.add_argument("--seed", type=int, default=SEED)
            p.add_argument("--out", type=Path)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
