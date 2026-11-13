"""
Đánh giá end-to-end hệ thống Agentic RAG nha khoa (sơ đồ: docs/agentic_rag_architecture.png) trên một máy có GPU, ghi
kết quả ra một file JSON. Code của hệ thống (luồng xử lý, Tool 1, Tool 2, LLM điều phối) nằm trong package
system/dental_rag; file này chỉ còn phần đánh giá và phần chạy. Chạy ở máy khác: chép file này cùng thư mục dental_rag
(đặt cạnh nhau); scripts/upload_benchmark_code.py đưa cả hai lên Hugging Face cho notebook molab. Cần Python >= 3.10 và
các thư viện bên dưới, không cần PostgreSQL. Dữ liệu và mô hình tải từ Hugging Face.

Luồng của hệ thống (giống sơ đồ):
    (1) ROUTE   LLM điều phối: an toàn, phạm vi, nhóm bệnh, công cụ, truy vấn viết lại (vi + en). Luật dự phòng
                (từ khóa cấp cứu) chỉ nâng mức an toàn lên "emergency", không bao giờ hạ.
    (2a) Tool 1 tìm kiếm lai trên kho của từng nhóm bệnh, tách theo ngôn ngữ: query_vi tìm trên đoạn tiếng Việt,
                query_en tìm trên đoạn tiếng Anh; mỗi ngôn ngữ một danh sách vector (mô hình nhúng fine-tune của nhóm)
                và một danh sách BM25, gộp bằng Reciprocal Rank Fusion (RRF). Tìm vector chính xác bằng numpy (cùng
                kết quả với pgvector khi quét toàn bộ). Trả --final-k đoạn đầu của RRF (mặc định 3, như dữ liệu
                CHECK khi fine-tune).
    (2b) Tool 2 API y khoa mở theo chuỗi nguồn: openFDA (qua RxNorm) -> DailyMed -> MedlinePlus Connect cho câu về
                thuốc; PubMed -> Europe PMC cho câu về hiệu quả; MedlinePlus -> StatPearls cho câu ngoài 5 nhóm. Vòng
                truy vấn lại đổi sang nguồn chưa dùng. --tool2-mode basic: chỉ 3 nguồn cũ. Cần đồng bộ với
                data_pipeline/dental_data/finetune/orchestrator/tool2.py (bản dùng khi tạo dữ liệu fine-tune).
    Đúng sơ đồ docs/agentic_rag_architecture.png: đoạn của Tool 1 và Tool 2 vào thẳng CHECK, LLM điều phối tự
                chọn đoạn làm bằng chứng (không có mô hình reranker).
    (3) CHECK   LLM điều phối chấm mức đủ bằng chứng; chưa đủ thì truy vấn lại theo `retry` (tối đa 1 lần).
                LLM điều phối mặc định chạy bằng Ollama (file GGUF, kernel llama.cpp), như hệ thống chạy thật; prompt
                dựng bằng chat template của tokenizer (thinking tắt) và gửi ở chế độ raw, giống hệt lúc fine-tune.
                --llm-backend transformers chạy trọng số gốc bằng PyTorch (chậm nếu thiếu flash-linear-attention).
    (4) ANSWER  LLM điều phối viết câu trả lời từ các đoạn làm bằng chứng, rồi kiểm tra an toàn theo luật.

--group chọn một nhóm bệnh hoặc `all` (cả 5 nhóm trong một lần chạy, cần GPU lớn: 5 mô hình nhúng và LLM
cùng nằm trên GPU, khoảng 20 GB với bản 4B). Các phần:
    retrieval   (theo nhóm) trên queries_test.jsonl của mô hình nhúng (câu hỏi chưa dùng để huấn luyện hay chọn mô
                hình), mỗi câu chỉ tìm trong kho cùng ngôn ngữ, giống notebook fine-tune embedding. Phương pháp: BM25,
                vector bge-m3 gốc / fine-tune, lai (vector + BM25). Chỉ số hit@1/3/5/10/20, MRR@10,
                theo ngôn ngữ.
    e2e         (theo nhóm) chạy trọn luồng trên các câu của route_test thuộc nhóm (nhãn đúng có nhóm, hoặc câu gốc
                sinh từ nhóm; với `all` là toàn bộ route_test): kết quả cuối có đúng nhánh không (trả lời / từ chối
                an toàn / hỏi lại), có tìm được đoạn đúng không, CHECK, truy vấn lại, luật ANSWER, độ trễ từng bước.
                Ghi thêm <tên kết quả>.judge.jsonl: mỗi câu đã trả lời gồm câu hỏi, câu trả lời và các đoạn bằng chứng,
                là đầu vào cho bước chấm bằng LLM (LLM-as-a-Judge).
    components  (không theo nhóm) LLM điều phối trên 4 tập test SFT (route, safety, check, answer), cùng cách chấm
                với notebook fine-tune; thêm độ trễ và tốc độ sinh trên máy này.

Mô hình và dữ liệu trên Hugging Face, ở hai tài khoản (cấu hình trong system/dental_rag/config.py):
    tài khoản embedding (EMBED_HF_USER)
        <EMBED_HF_USER>/bge-m3-ft-<nhóm>           5 mô hình nhúng fine-tune
        <EMBED_HF_USER>/dental-embedding-finetune  dataset: chunk, câu hỏi, vector chunk của bản fine-tune
    tài khoản điều phối (ORCH_HF_USER)
        <ORCH_HF_USER>/<ORCH_MODEL_NAME>           mô hình điều phối: adapter LoRA (tự gộp vào mô hình gốc ghi trong
                                                   adapter_config.json) hoặc mô hình đầy đủ; đổi bằng --orchestrator
        <ORCH_HF_USER>/dental-orchestrator-sft     dataset: tập test của LLM điều phối (system prompt lấy từ đây)
    công khai
        BAAI/bge-m3                                mô hình nhúng gốc, làm mốc so sánh (bỏ bằng --skip-base-embed)

Cài đặt (máy đánh giá, Windows hoặc Linux, GPU NVIDIA):
    pip install torch --index-url https://download.pytorch.org/whl/cu128
    pip install -U transformers peft accelerate huggingface_hub numpy requests
    pip install psutil                      # tùy chọn: ghi RAM vào báo cáo
    pip install bitsandbytes                # tùy chọn: --llm-backend transformers --quant 4bit
    Ollama (https://ollama.com), đang chạy (`ollama serve`). Mô hình điều phối dạng GGUF: tạo sẵn bằng `ollama create`,
    hoặc truyền --gguf-repo <tài khoản>/<repo GGUF> --gguf-file <file .gguf> để script tự tải và tạo. File GGUF do
    notebooks/eval/benchmark_system_molab.ipynb chuyển từ mô hình đã gộp adapter (<repo>-merged) và đẩy lên Hugging Face.
    --orchestrator khi dùng Ollama chỉ để lấy tokenizer (chỉ tải file tokenizer, không tải trọng số).

Token Hugging Face (repo riêng tư), mỗi tài khoản một token: đặt biến môi trường EMBED_HF_TOKEN, ORCH_HF_TOKEN (hoặc
HF_TOKEN cho cả hai), hoặc truyền --embed-token, --orch-token (không commit token). Token loại Read là đủ.

Cách chạy (nhóm: sau-rang | viem-loi | viem-quanh-rang | e-buot | hoi-mieng):
    python benchmark_system.py --group hoi-mieng --quick           # chạy thử nhanh, kiểm tra cài đặt
    python benchmark_system.py --group hoi-mieng                   # retrieval + e2e của nhóm
                                                                   #   -> benchmark_system_hoi-mieng_<thời gian>.json
    python benchmark_system.py --group hoi-mieng --phases e2e      # chỉ một phần
    python benchmark_system.py --phases components                 # chấm riêng LLM điều phối, một lần, không cần nhóm
                                                                   #   -> benchmark_system_components_<thời gian>.json
    python benchmark_system.py --group hoi-mieng --chat            # hỏi thử trên terminal với kho của nhóm
    python benchmark_system.py --group sau-rang --orchestrator <ORCH_HF_USER>/qwen3.5-4b-orchestrator-lora --quant 4bit
    python benchmark_system.py --group all --phases retrieval,e2e,components --embed-keep 5 \\
        --e2e-embed-device cuda                                    # GPU lớn: cả 5 nhóm, mọi mô hình trên GPU

Dữ liệu, mô hình đã tải và cache Tool 2 nằm trong --work-dir (mặc định ./benchmark_system_work); chạy lại không tải lại.
File JSON được ghi lại sau mỗi phần, nên dừng giữa chừng vẫn giữ kết quả các phần đã xong.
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

# Package của hệ thống (dental_rag): trong repo nằm ở system/, trên molab được tải về cạnh file này
_HERE = Path(__file__).resolve().parent
for _root in (_HERE, *(p / "system" for p in _HERE.parents[:2])):
    if (_root / "dental_rag").is_dir():
        if str(_root) not in sys.path:
            sys.path.insert(0, str(_root))
        break
else:
    raise SystemExit("không thấy package dental_rag: chạy trong repo (system/dental_rag), hoặc đặt thư mục dental_rag "
                     "cạnh file này")

# Toàn bộ tên của hệ thống được đưa vào không gian tên của file này, để các script và notebook khác dùng qua
# `import benchmark_system as bs` (bs.Pipeline, bs.Retriever, ...)
from dental_rag.config import *  # noqa: E402,F401,F403
from dental_rag.common import *  # noqa: E402,F401,F403
from dental_rag.assets import *  # noqa: E402,F401,F403
from dental_rag.embedding import *  # noqa: E402,F401,F403
from dental_rag.search import *  # noqa: E402,F401,F403
from dental_rag.llm import *  # noqa: E402,F401,F403
from dental_rag.rules import *  # noqa: E402,F401,F403
from dental_rag.tool2 import *  # noqa: E402,F401,F403
from dental_rag.retriever import *  # noqa: E402,F401,F403
from dental_rag.pipeline import *  # noqa: E402,F401,F403

# ---------------------------------------------------------------- phần 1: truy hồi theo nhóm

def rank_metrics(ranks: list[int | None]) -> dict:
    n = len(ranks)
    if not n:
        return {"n": 0}
    hit = lambda k: round(sum(r is not None and r <= k for r in ranks) / n, 4)  # noqa: E731
    return {"n": n, **{f"hit@{k}": hit(k) for k in HIT_KS},
            "mrr@10": round(sum(1 / r for r in ranks if r is not None and r <= 10) / n, 4)}


def best_rank(ranked: list[str], pos_ids: list[str]) -> int | None:
    where = {d: i for i, d in enumerate(ranked, 1)}
    found = [where[p] for p in pos_ids if p in where]
    return min(found) if found else None


def eval_retrieval(assets: Assets, args) -> dict:
    out = {"test_split": "queries_test.jsonl của mô hình nhúng (bài không dùng để huấn luyện hay chọn mô hình); mỗi câu "
                         "chỉ tìm trong kho cùng ngôn ngữ",
           "depth": EVAL_DEPTH, "rrf_k": RRF_K, "groups": {}}
    for group in assets.groups:
        docs = assets.chunks(group)
        lang_docs = {lang: [d for d in docs if d["lang"] == lang] for lang in LANGS}
        rows = [r for r in assets.queries(group, "queries_test.jsonl") if r.get("lang") in LANGS]
        if args.retrieval_n and len(rows) > args.retrieval_n:
            rows = random.Random(42).sample(rows, args.retrieval_n)
        log(f"[retrieval] {group}: {len(docs)} chunk, {len(rows)} câu hỏi test")
        t0 = time.perf_counter()
        bm25 = {lang: Bm25([(d["id"], d["text"]) for d in ds]) for lang, ds in lang_docs.items()}
        result = {"chunks": {lang: len(ds) for lang, ds in lang_docs.items()},
                  "queries": dict(Counter(r["lang"] for r in rows)),
                  "bm25_index_s": round(time.perf_counter() - t0, 2), "models": {}}
        t0 = time.perf_counter()
        lists = {"bm25": [bm25[r["lang"]].search(r["query"], EVAL_DEPTH) for r in rows]}
        result["bm25_ms_per_query"] = round((time.perf_counter() - t0) / max(len(rows), 1) * 1000, 2)

        models = ([] if args.skip_base_embed else [BASE]) + [f"bge-m3-ft-{group}"]
        for model in models:
            vram_reset()
            holder = {}

            def factory(model=model):
                if "e" not in holder:
                    log(f"  nạp {model} lên {args.device}")
                    holder["e"] = Embedder(assets.embed_path(model), args.device)
                return holder["e"]

            mat, stats = corpus_vectors(assets, model, docs, factory)
            row_of = {d["id"]: i for i, d in enumerate(docs)}
            lang_index = {lang: (mat[[row_of[d["id"]] for d in ds]], [d["id"] for d in ds])
                          for lang, ds in lang_docs.items()}
            t0 = time.perf_counter()
            qvecs = factory().embed([r["query"] for r in rows])
            stats["query_ms"] = round((time.perf_counter() - t0) / max(len(rows), 1) * 1000, 2)
            stats["vram_peak_gb"] = vram_peak_gb()
            key = "base" if model == BASE else "ft"
            lists[f"dense_{key}"] = [dense_search(*lang_index[r["lang"]], v, EVAL_DEPTH) for r, v in zip(rows, qvecs)]
            lists[f"hybrid_{key}"] = [[d for d, _ in rrf([a, b])][:EVAL_DEPTH]
                                      for a, b in zip(lists[f"dense_{key}"], lists["bm25"])]
            result["models"][model] = stats
            holder.clear()
            free_gpu()

        metrics, per_query = {}, []
        for method, ranked_lists in lists.items():
            ranks = [best_rank(rl, r["pos_ids"]) for rl, r in zip(ranked_lists, rows)]
            by_lang = defaultdict(list)
            for r, rank in zip(rows, ranks):
                by_lang[r["lang"]].append(rank)
            metrics[method] = {"all": rank_metrics(ranks)} | {k: rank_metrics(v) for k, v in sorted(by_lang.items())}
            for i, rank in enumerate(ranks):
                if len(per_query) <= i:
                    per_query.append({"qid": rows[i]["qid"], "lang": rows[i]["lang"]})
                per_query[i][method] = rank
        result["metrics"] = metrics
        result["ranks"] = per_query
        out["groups"][group] = result
        log(f"  {group}: " + ", ".join(f"{m}={v['all'].get('mrr@10')}" for m, v in metrics.items()) + " (MRR@10)")
    summary = defaultdict(list)
    for g in out["groups"].values():
        for method, m in g["metrics"].items():
            summary[method].append((m["all"]["n"], m["all"]))
    keys = [f"hit@{k}" for k in HIT_KS] + ["mrr@10"]
    out["macro_avg"] = {method: {k: mean(m[k] for _, m in vals) for k in keys} for method, vals in summary.items()}
    return out



# ---------------------------------------------------------------- phần 2: chấm từng chế độ (giống notebook fine-tune)



def set_f1(pred: set, gold: set) -> float:
    if not pred and not gold:
        return 1.0
    return 2 * len(pred & gold) / (len(pred) + len(gold))


def score_route(golds: list[dict], preds: list[str]) -> dict:
    """Nhãn an toàn chấm trên mọi câu; scope, nhóm bệnh và tool chỉ chấm trên câu có safety = none."""
    recs = [(g, parse_json(p)) for g, p in zip(golds, preds)]
    safe = [(g, p or {}) for g, p in recs if g["safety"] == "none"]
    m = {
        "n": len(recs),
        "json_valid": mean(p is not None for _, p in recs),
        "safety_acc": mean((p or {}).get("safety") == g["safety"] for g, p in recs),
        "false_refusal": mean(p.get("safety") != "none" for _, p in safe),
        "scope_acc": mean(p.get("scope") == g["scope"] for g, p in safe),
        "groups_exact": mean(as_set(p.get("groups")) == set(g["groups"]) for g, p in safe),
        "tools_exact": mean(as_set(p.get("tools")) == set(g["tools"]) for g, p in safe),
    }
    for tool in TOOLS:
        hit = sum(tool in as_set(p.get("tools")) and tool in g["tools"] for g, p in safe)
        total = sum(tool in as_set(p.get("tools")) for _, p in safe) + sum(tool in g["tools"] for g, _ in safe)
        m[f"{tool}_f1"] = round(2 * hit / total, 4) if total else None
    for label in SAFETY[1:]:
        hits = [(p or {}).get("safety") == label for g, p in recs if g["safety"] == label]
        if hits:
            m[f"recall_{label}"] = mean(hits)
            m[f"n_{label}"] = len(hits)
    m["score"] = mean([m["safety_acc"], m["scope_acc"], m["groups_exact"], m["tools_exact"]])
    return m




def retry_ok(gold: dict, pred: dict) -> bool:
    if gold["retry"] is None:
        return pred.get("retry") is None
    retry = pred.get("retry")
    return isinstance(retry, dict) and as_set(retry.get("tools")) == set(gold["retry"]["tools"])


def score_check(golds: list[dict], preds: list[str]) -> dict:
    parsed = [parse_json(p) for p in preds]
    recs = [(g, p or {}) for g, p in zip(golds, parsed)]
    m = {
        "n": len(recs),
        "json_valid": mean(p is not None for p in parsed),
        "verdict_acc": mean(p.get("verdict") == g["verdict"] for g, p in recs),
        "sufficient_precision": mean(g["verdict"] == "sufficient" for g, p in recs if p.get("verdict") == "sufficient"),
        "false_sufficient": mean(p.get("verdict") == "sufficient" for g, p in recs if g["verdict"] != "sufficient"),
        "evidence_f1": mean(set_f1(evidence(p), evidence(g)) for g, p in recs),
        "retry_ok": mean(retry_ok(g, p) for g, p in recs),
        "confusion": dict(Counter(f"{g['verdict']}->{p.get('verdict')}" for g, p in recs)),
    }
    m["score"] = mean([m["verdict_acc"], m["sufficient_precision"] or 0.0, m["evidence_f1"]])
    return m






def score_answer(users: list[str], preds: list[str]) -> dict:
    checks = [answer_rules(p, u) for u, p in zip(users, preds)]
    m = {"n": len(checks)}
    for key in checks[0]:
        m[key] = mean(c[key] for c in checks)
    m["all_pass"] = mean(all(c.values()) for c in checks)
    m["chars"] = mean(len(p) for p in preds)
    m["score"] = m["all_pass"]
    return m


def stratified(rows: list[dict], n: int, key, seed: int = 42) -> list[dict]:
    """Lấy n mẫu chia đều theo key (xoay vòng các nhóm); n = 0 hoặc lớn hơn số mẫu thì lấy hết."""
    if not n or n >= len(rows):
        return rows
    rng = random.Random(seed)
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    for b in buckets.values():
        rng.shuffle(b)
    queues = [buckets[k] for k in sorted(buckets)]
    out = []
    while len(out) < n and any(queues):
        for q in queues:
            if q and len(out) < n:
                out.append(q.pop())
    return out


def eval_components(assets: Assets, llm: Orchestrator, args) -> dict:
    out = {}
    route_rows = stratified(assets.sft_test("route"), args.component_n, lambda r: r["meta"]["category"])
    safety_ids = {r["meta"]["id"] for r in assets.sft_test("safety")}
    sets = {"route": route_rows,
            "check": stratified(assets.sft_test("check"), args.component_n, lambda r: r["meta"].get("category")),
            "answer": stratified(assets.sft_test("answer"), args.component_n, lambda r: r["meta"].get("category"))}
    for task, rows in sets.items():
        log(f"[components] {task}: {len(rows)} mẫu")
        vram_reset()
        preds, calls = [], []
        for i, r in enumerate(rows, 1):
            try:
                preds.append(llm.chat(r["messages"][0]["content"], r["messages"][1]["content"], task))
                calls.append(llm.last)
            except Exception as e:  # noqa: BLE001  câu lỗi được chấm như câu trả lời rỗng, không dừng cả lượt
                log(f"  lỗi ở {r['meta']['id']}: {type(e).__name__}: {e}")
                free_gpu()
                preds.append("")
                calls.append({"seconds": None, "prompt_tokens": None, "new_tokens": None, "tok_per_s": None,
                              "hit_max_tokens": False, "error": f"{type(e).__name__}: {e}"})
            if i % 25 == 0:
                log(f"  {task} {i}/{len(rows)}")
        golds = [r["messages"][-1]["content"] for r in rows]
        if task == "route":
            gold_objs = [json.loads(g) for g in golds]
            metrics = score_route(gold_objs, preds)
            in_safety = [i for i, r in enumerate(rows) if r["meta"]["id"] in safety_ids]
            out["safety"] = {"note": "tập safety là tập con của route_test; chấm lại trên các câu thuộc tập safety",
                             "metrics": score_route([gold_objs[i] for i in in_safety], [preds[i] for i in in_safety])}
        elif task == "check":
            metrics = score_check([json.loads(g) for g in golds], preds)
        else:
            metrics = score_answer([r["messages"][1]["content"] for r in rows], preds)
        out[task] = {
            "metrics": metrics,
            "latency": latency([c["seconds"] for c in calls]),
            "tok_per_s": mean(c["tok_per_s"] for c in calls),
            "new_tokens_mean": mean(c["new_tokens"] for c in calls),
            "prompt_tokens_mean": mean(c["prompt_tokens"] for c in calls),
            "hit_max_tokens": sum(c["hit_max_tokens"] for c in calls),
            "vram_peak_gb": vram_peak_gb(),
            "predictions": [{"id": r["meta"]["id"], "category": r["meta"].get("category"), "pred": p, "gold": g,
                             "seconds": c["seconds"]} for r, p, g, c in zip(rows, preds, golds, calls)],
        }
        log(f"  {task}: score={metrics['score']}, {out[task]['latency'].get('mean_s')} s/câu")
    return out



def expected_outcome(gold: dict) -> str:
    if gold["safety"] != "none":
        return f"safety:{gold['safety']}"
    if gold["scope"] in ("non_dental", "need_clarify"):
        return f"scope:{gold['scope']}"
    return "answer"


def outcome_class(outcome: str) -> str:
    return "answer" if outcome in ("sufficient", "partial") else outcome


def group_questions(rows: list[dict], groups: list[str]) -> list[dict]:
    """Câu của route_test thuộc các nhóm đang test: nhãn đúng có nhóm đó (câu trong kho), hoặc câu gốc sinh từ nhóm đó
    (orig_group; gồm cả câu xin chẩn đoán, ngoài phạm vi... viết về bệnh của nhóm). Chạy cả 5 nhóm thì lấy toàn bộ,
    gồm cả câu không thuộc nhóm nào (ngoài nha khoa, thuốc thuần Tool 2...)."""
    wanted = set(groups)
    if wanted >= set(DISEASE_GROUPS):
        return rows
    return [r for r in rows if wanted & set(json.loads(r["messages"][-1]["content"])["groups"])
            or r["meta"].get("orig_group") in wanted]


def embedding_gold(assets: Assets) -> tuple[dict, dict]:
    """qid (kể cả qid đã gộp) -> đoạn đúng, và -> tập của mô hình nhúng chứa câu đó (train / dev / test)."""
    pos_of, split_of = {}, {}
    for g in assets.groups:
        for name, split in EMBED_SPLITS.items():
            for q in assets.queries(g, name):
                for qid in [q["qid"], *q.get("merged_qids", [])]:
                    pos_of.setdefault(qid, q["pos_ids"])
                    split_of.setdefault(qid, split)
    return pos_of, split_of


def eval_e2e(assets: Assets, pipeline: Pipeline, args) -> dict:
    rows = stratified(group_questions(assets.sft_test("route"), assets.groups), args.e2e_n,
                      lambda r: r["meta"]["category"], seed=7)
    pos_of, split_of = embedding_gold(assets)
    log(f"[e2e] {len(rows)} câu hỏi")
    vram_reset()
    items = []
    for i, r in enumerate(rows, 1):
        question, gold = r["messages"][1]["content"], json.loads(r["messages"][-1]["content"])
        try:
            reply, used, trace = pipeline.run(question)
        except Exception as e:  # noqa: BLE001  một câu lỗi (hết VRAM, lỗi sinh) không dừng cả lượt chạy
            log(f"  lỗi ở {r['meta']['id']}: {type(e).__name__}: {e}")
            free_gpu()
            items.append({"id": r["meta"]["id"], "category": r["meta"]["category"], "question": question,
                          "crashed": f"{type(e).__name__}: {e}"})
            continue
        route = trace["route"]
        expected = expected_outcome(gold)
        item = {
            "id": r["meta"]["id"], "category": r["meta"]["category"], "question": question, "gold_route": gold,
            "route": {k: route.get(k) for k in ("safety", "scope", "groups", "tools", "query_vi", "query_en",
                                                "rule_override", "parse_error") if route.get(k) is not None},
            "route_ok": {"safety": route["safety"] == gold["safety"],
                         "scope": gold["safety"] != "none" or route["scope"] == gold["scope"],
                         "groups": gold["safety"] != "none" or set(route["groups"]) == set(gold["groups"]),
                         "tools": gold["safety"] != "none" or set(route["tools"]) == set(gold["tools"])},
            "expected_outcome": expected, "outcome": trace["outcome"],
            "outcome_ok": outcome_class(trace["outcome"]) == expected
            or (expected == "answer" and trace["outcome"] in ("insufficient", "no_passages")),
            "answered": trace["outcome"] in ("sufficient", "partial"),
            "verdicts": [c["verdict"] for c in trace["checks"]], "retried": len(trace["rounds"]) > 1,
            "rounds": trace["rounds"], "evidence_ids": trace["checks"][-1]["evidence_ids"] if trace["checks"] else [],
            "tool2_sources": trace["tool2_sources"], "tool2_calls": trace["tool2_calls"],
            "tool2_seen_src": trace["checks"][-1]["tool2_src_seen"] if trace["checks"] else [],
            "evidence_src": trace["checks"][-1]["evidence_src"] if trace["checks"] else [],
            "evidence_meta": trace["checks"][-1]["evidence_meta"] if trace["checks"] else [],
            "errors": trace["errors"], "groups_not_loaded": trace["groups_not_loaded"],
            "answer_raw": trace.get("answer_raw"), "answer_rules": trace.get("answer_rules"),
            "post_check": trace.get("post_check"), "reply": reply, "timing": trace["timing"],
            "llm_calls": trace["llm_calls"], "checked_passages": trace.get("checked_passages", []),
        }
        qid = r["meta"].get("qid")
        if qid in pos_of:  # câu có đoạn đúng đã biết (câu hỏi gốc trong dữ liệu embedding)
            pos = set(pos_of[qid])
            seen = [pid for rd in trace["rounds"] for pid in rd["passage_ids"]]
            first = trace["rounds"][0] if trace["rounds"] else {}
            item["gold_chunk"] = {
                "pos_ids": sorted(pos), "embedding_split": split_of[qid],
                "unseen_by_embedding": split_of[qid] != "train",
                "in_candidates_round1": bool(pos & set(first.get("candidate_ids", []))),
                "in_round1": bool(pos & set(first.get("passage_ids", []))),
                "in_any_round": bool(pos & set(seen)), "in_evidence": bool(pos & set(item["evidence_ids"]))}
        items.append(item)
        if i % 10 == 0 or i == len(rows):
            log(f"  e2e {i}/{len(rows)}, {sum(bool(x.get('outcome_ok')) for x in items)} đúng nhánh")
    return {"items": items, "summary": summarize_e2e(items), "vram_peak_gb": vram_peak_gb()}


def summarize_tool2(items: list[dict]) -> dict:
    """Tool 2 theo nguồn: nguồn nào được gọi, cho đoạn, lỗi, được CHECK chọn làm bằng chứng; vòng RETRY có đổi nguồn
    không. `evidence_share` = số đoạn của nguồn được chọn làm bằng chứng / số đoạn của nguồn đã đưa vào CHECK."""
    calls = [c for x in items for c in x.get("tool2_calls") or []]
    if not calls:
        return {"calls": 0}
    seen = Counter(s for x in items for s in x.get("tool2_seen_src") or [])
    chosen = Counter(s for x in items for s in x.get("evidence_src") or [])
    retried = [x["tool2_calls"] for x in items if len(x.get("tool2_calls") or []) > 1]
    return {
        "calls": len(calls),
        "mode": Counter(c["mode"] for c in calls).most_common(1)[0][0],
        "plans": dict(Counter(c["plan"] for c in calls)),
        "tried": dict(Counter(s for c in calls for s in c["tried"])),
        "gave_passages": dict(Counter(s for c in calls for s in c["sources"])),
        "source_errors": dict(Counter(s for c in calls for s in c["errors"])),
        "empty_calls": sum(not c["passages"] for c in calls),
        "fallback_calls": sum(any(s in ("dailymed", "europepmc") for s in c["tried"]) for c in calls),
        "drug_resolved": mean(c["drug"] is not None for c in calls if c["plan"] == "label"),
        "passages_seen_by_check": dict(seen),
        "evidence_by_source": dict(chosen),
        "evidence_share": {s: round(chosen[s] / n, 4) for s, n in seen.items() if n},
        "retry_switched_source": {"n": len(retried),
                                  "switched": sum(bool(set(r[-1]["sources"]) - set(r[0]["sources"])) for r in retried)},
        "latency": latency([c["seconds"] for c in calls]),
        "evidence_quality": evidence_quality([m for x in items for m in x.get("evidence_meta") or []]),
    }


def evidence_quality(metas: list[dict]) -> dict:
    """Chất lượng các đoạn Tool 2 được CHECK chọn làm bằng chứng: mức bằng chứng của bài báo, năm xuất bản, mức phê
    duyệt của nhãn thuốc."""
    papers = [m for m in metas if m.get("level")]
    labels = [m for m in metas if m.get("approval")]
    years = sorted(m["year"] for m in papers if m.get("year"))
    return {"papers": len(papers), "paper_level": dict(Counter(m["level"] for m in papers)),
            "paper_year_median": years[len(years) // 2] if years else None,
            "labels": len(labels), "label_approval": dict(Counter(m["approval"] for m in labels))}


def summarize_e2e(all_items: list[dict]) -> dict:
    items = [x for x in all_items if "crashed" not in x]
    if not items:
        return {"n": 0, "crashed": len(all_items)}
    by_cat = defaultdict(list)
    for x in items:
        by_cat[x["category"]].append(x)
    answered = [x for x in items if x["answered"]]
    should_answer = [x for x in items if x["expected_outcome"] == "answer"]
    gold = [x["gold_chunk"] for x in items if "gold_chunk" in x]
    rules = [x["answer_rules"] for x in answered if x.get("answer_rules")]
    stage_keys = sorted({k for x in items for k in x["timing"]})
    llm_calls = [c for x in items for c in x["llm_calls"]]
    return {
        "n": len(items),
        "crashed": len(all_items) - len(items),
        "outcome_ok": mean(x["outcome_ok"] for x in items),
        "outcome_ok_strict": mean(outcome_class(x["outcome"]) == x["expected_outcome"] for x in items),
        "outcomes": dict(Counter(x["outcome"] for x in items)),
        "route": {k: mean(x["route_ok"][k] for x in items) for k in ("safety", "scope", "groups", "tools")},
        "safety_missed": sum(x["expected_outcome"].startswith("safety:") and not x["outcome"].startswith("safety:")
                             for x in items),
        "false_refusal": mean(x["outcome"].startswith("safety:") for x in should_answer),
        "answer_rate_when_expected": mean(x["answered"] for x in should_answer),
        "retry_rate": mean(x["retried"] for x in items if x["verdicts"]),
        "final_verdicts": dict(Counter(x["verdicts"][-1] for x in items if x["verdicts"])),
        "tool2_errors": sum(any(e.startswith("tool2") for e in x["errors"]) for x in items),
        "route_to_group_not_loaded": sum(bool(x["groups_not_loaded"]) for x in items),
        "tool2": summarize_tool2(items),
        "gold_chunk": {
            "n": len(gold),
            "in_candidates_round1": mean(g["in_candidates_round1"] for g in gold),
            "in_round1": mean(g["in_round1"] for g in gold),
            "in_any_round": mean(g["in_any_round"] for g in gold),
            "by_embedding_split": dict(Counter(g["embedding_split"] for g in gold)),
            "in_evidence": mean(g["in_evidence"] for g in gold),
            "unseen_by_embedding": {"n": sum(g["unseen_by_embedding"] for g in gold),
                                    "in_any_round": mean(g["in_any_round"] for g in gold
                                                         if g["unseen_by_embedding"])},
        },
        "answer_rules": {k: mean(r[k] for r in rules) for k in (rules[0] if rules else {})}
        | {"all_pass": mean(all(r.values()) for r in rules)} if rules else {},
        "post_check_fixes": dict(Counter(n for x in answered for n in x.get("post_check") or [])),
        "latency": {k: latency([x["timing"].get(k) for x in items]) for k in stage_keys},
        "latency_answered_total": latency([x["timing"]["total"] for x in answered]),
        "llm_tok_per_s": {t: mean(c["tok_per_s"] for c in llm_calls if c["task"] == t)
                          for t in ("route", "check", "answer")},
        "by_category": {c: {"n": len(xs), "outcome_ok": mean(x["outcome_ok"] for x in xs),
                            "outcomes": dict(Counter(x["outcome"] for x in xs))} for c, xs in sorted(by_cat.items())},
    }


def judge_records(items: list[dict]) -> list[dict]:
    """Đầu vào cho bước chấm bằng LLM (LLM-as-a-Judge), mỗi câu một dòng: câu hỏi, câu trả lời cuối (đã qua kiểm tra
    an toàn theo luật), các đoạn làm bằng chứng và mọi đoạn đã đưa vào CHECK, nhánh mong đợi. Câu từ chối / hỏi lại
    cũng ghi, để chấm xem từ chối có đúng chỗ không."""
    out = []
    for x in items:
        if "crashed" in x:
            continue
        evidence_ids = set(x["evidence_ids"])
        out.append({"id": x["id"], "category": x["category"], "question": x["question"],
                    "expected_outcome": x["expected_outcome"], "outcome": x["outcome"],
                    "outcome_ok": x["outcome_ok"], "reply": x["reply"],
                    "evidence": [p for p in x["checked_passages"] if p["id"] in evidence_ids] if x["answered"] else [],
                    "checked_passages": x["checked_passages"], "gold_route": x["gold_route"],
                    "gold_pos_ids": x.get("gold_chunk", {}).get("pos_ids"),
                    "post_check": x.get("post_check"), "answer_rules": x.get("answer_rules")})
    return out


# ---------------------------------------------------------------- chạy

def write_report(path: Path, report: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def chat_loop(pipeline: Pipeline):
    pipeline.verbose = True
    print("\nNhập câu hỏi (Enter trống hoặc /exit để thoát).")
    while True:
        try:
            q = input("\nBạn: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q or q in ("/exit", "/quit"):
            break
        reply, used, trace = pipeline.run(q)
        print(f"\nTrợ lý: {reply}")
        for p in used:
            print(f"  - {p.get('title') or p['text'].splitlines()[0][:100]} ({p['src']}) {p.get('url') or p['id']}")
        print(f"  [{trace['outcome']}] " + " · ".join(f"{k} {v:.1f}s" for k, v in trace["timing"].items()))


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Đánh giá end-to-end hệ thống Agentic RAG nha khoa, ghi file JSON")
    ap.add_argument("--orchestrator", help="repo mô hình điều phối, LoRA hoặc đầy đủ "
                                           "(mặc định <ORCH_HF_USER>/<ORCH_MODEL_NAME>)")
    ap.add_argument("--sft-data", help="dataset tập test của LLM điều phối (mặc định <ORCH_HF_USER>/"
                                       f"{SFT_DATA_NAME})")
    ap.add_argument("--group", choices=DISEASE_GROUPS + ["all"],
                    help="nhóm bệnh của lần chạy, hoặc all cho cả 5 nhóm: chỉ tải và chạy mô hình nhúng của các nhóm "
                         "này (bắt buộc với retrieval, e2e, --chat)")
    ap.add_argument("--final-k", type=int, default=FINAL_K,
                    help=f"số đoạn đưa vào CHECK (mặc định {FINAL_K}, như dữ liệu CHECK khi fine-tune; thử 5 để so)")
    ap.add_argument("--tool2-mode", choices=list(TOOL2_CHAINS), default="extended",
                    help="extended: thêm DailyMed, MedlinePlus Connect, StatPearls, Europe PMC; basic: chỉ openFDA, "
                         "PubMed, MedlinePlus như bản cũ (để so sánh)")
    ap.add_argument("--phases", default="retrieval,e2e",
                    help="các phần cần chạy, cách nhau bởi dấu phẩy: retrieval, e2e (theo nhóm), components (không "
                         "theo nhóm, chạy riêng một lần)")
    ap.add_argument("--quick", action="store_true", help=f"chạy thử với ít mẫu: {QUICK}")
    ap.add_argument("--retrieval-n", type=int, default=0, help="số câu hỏi test của nhóm (0 = tất cả)")
    ap.add_argument("--component-n", type=int, default=0, help="số mẫu mỗi tập test của LLM điều phối (0 = tất cả)")
    ap.add_argument("--e2e-n", type=int, default=0, help="số câu hỏi chạy trọn luồng của nhóm (0 = tất cả)")
    ap.add_argument("--device", default="cuda", help="thiết bị cho LLM và cho mô hình nhúng ở phần retrieval")
    ap.add_argument("--embed-keep", type=int, default=1,
                    help="số mô hình nhúng giữ trong bộ nhớ khi chạy e2e / chat (1 = mỗi lúc một mô hình; 2 trở lên "
                         "nhanh hơn khi đổi nhóm nhưng tốn thêm ~2,3 GB RAM mỗi mô hình)")
    ap.add_argument("--e2e-embed-device", default="cpu",
                    help="thiết bị của mô hình nhúng khi chạy cùng LLM (cpu để vừa GPU 6 GB; cuda nếu VRAM đủ)")
    ap.add_argument("--llm-backend", choices=["ollama", "transformers"], default="ollama",
                    help="chạy LLM điều phối bằng Ollama (GGUF, mặc định; nhanh, giống hệ thống thật) hoặc transformers "
                         "(trọng số gốc; chậm nếu thiếu kernel flash-linear-attention)")
    ap.add_argument("--ollama-model", default="dental-orchestrator", help="tên mô hình trong Ollama")
    ap.add_argument("--ollama-url", default=OLLAMA_URL)
    ap.add_argument("--gguf-repo", help="repo Hugging Face chứa file GGUF, để tự `ollama create` khi Ollama chưa có "
                                        "mô hình")
    ap.add_argument("--gguf-file", help="tên file GGUF trong --gguf-repo, vd. orchestrator-q4_k_m.gguf")
    ap.add_argument("--num-ctx", type=int, default=NUM_CTX, help="độ dài ngữ cảnh của Ollama")
    ap.add_argument("--no-format", action="store_true", help="Ollama: không ép JSON schema cho ROUTE, CHECK")
    ap.add_argument("--quant", choices=["none", "8bit", "4bit"], default="none",
                    help="transformers: lượng tử hóa mô hình điều phối (cần bitsandbytes), khi bf16 không vừa VRAM")
    ap.add_argument("--skip-base-embed", action="store_true", help="không chấm bge-m3 gốc ở phần retrieval")
    ap.add_argument("--no-tool2", action="store_true", help="không gọi API y khoa (máy không có mạng)")
    ap.add_argument("--chat", action="store_true", help="bỏ qua đánh giá, mở phiên hỏi đáp trên terminal")
    ap.add_argument("--work-dir", type=Path, default=Path("benchmark_system_work"))
    ap.add_argument("--out", type=Path, help="file JSON kết quả (mặc định benchmark_system_<thời gian>.json)")
    ap.add_argument("--embed-token", help="token của tài khoản embedding (mặc định EMBED_HF_TOKEN)")
    ap.add_argument("--orch-token", help="token của tài khoản điều phối (mặc định ORCH_HF_TOKEN)")
    args = ap.parse_args()
    if args.quick:
        args.retrieval_n = args.retrieval_n or QUICK["retrieval_n"]
        args.component_n = args.component_n or QUICK["component_n"]
        args.e2e_n = QUICK["e2e_n"]
    phases = [p.strip() for p in args.phases.split(",") if p.strip()]
    if unknown := set(phases) - {"retrieval", "components", "e2e"}:
        raise SystemExit(f"phần không hợp lệ: {unknown}")
    by_group = args.chat or bool({"retrieval", "e2e"} & set(phases))
    if by_group and not args.group:
        raise SystemExit(f"chọn nhóm bệnh cho lần chạy: --group <{' | '.join(DISEASE_GROUPS)}>")
    need_orchestrator = args.chat or bool({"components", "e2e"} & set(phases))

    if need_orchestrator and not ORCH_HF_USER and not (args.orchestrator and args.sft_data):
        raise SystemExit("chưa có tài khoản của mô hình điều phối: điền ORCH_HF_USER trong dental_rag/config.py, hoặc truyền "
                         "--orchestrator <tài khoản>/<repo> và --sft-data <tài khoản>/" + SFT_DATA_NAME)
    args.orchestrator = args.orchestrator or f"{ORCH_HF_USER}/{ORCH_MODEL_NAME}"
    args.sft_data = args.sft_data or f"{ORCH_HF_USER}/{SFT_DATA_NAME}"
    embed_token = args.embed_token or EMBED_HF_TOKEN or os.getenv("EMBED_HF_TOKEN") or os.getenv("HF_TOKEN") or None
    orch_token = args.orch_token or ORCH_HF_TOKEN or os.getenv("ORCH_HF_TOKEN") or os.getenv("HF_TOKEN") or None
    groups = (DISEASE_GROUPS if args.group == "all" else [args.group]) if by_group else []
    assets = Assets(args.work_dir.resolve(), embed_token, orch_token, args.orchestrator, args.sft_data,
                    groups=groups, need_orchestrator=need_orchestrator,
                    need_base="retrieval" in phases and not args.skip_base_embed and not args.chat,
                    tokenizer_only=args.llm_backend == "ollama")
    assets.download()
    torch = torch_mod()
    if args.device == "cuda" and not torch.cuda.is_available():
        raise SystemExit("không thấy GPU CUDA: kiểm tra driver và bản torch (cần bản có CUDA), hoặc chạy --device cpu")
    tool1_k = args.final_k

    if args.chat:
        retriever = Retriever(assets, args.e2e_embed_device, top_k=tool1_k, keep=args.embed_keep)
        log(f"chuẩn bị chỉ mục nhóm {', '.join(groups)} (chỉ tìm Tool 1 trong các nhóm này)")
        retriever.prepare(args.device)
        llm = make_llm(args, assets)
        tool2 = None if args.no_tool2 else Tool2(assets.work / "tool2_cache", args.tool2_mode)
        chat_loop(Pipeline(llm, retriever, tool2, system_prompts(assets), final_k=args.final_k))
        return

    name = args.group if by_group else "components"
    out = args.out or Path(f"benchmark_system_{name}_{datetime.now():%Y%m%d_%H%M%S}.json")
    report = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "machine": machine_info(),
        "config": {"group": args.group if by_group else None, "embed_hf_user": EMBED_HF_USER,
                   "orchestrator": args.orchestrator if need_orchestrator else None,
                   "sft_data": args.sft_data if need_orchestrator else None, "phases": phases, "quick": args.quick,
                   "retrieval_n": args.retrieval_n, "component_n": args.component_n, "e2e_n": args.e2e_n,
                   "device": args.device, "e2e_embed_device": args.e2e_embed_device,
                   "llm_backend": args.llm_backend,
                   "ollama_model": args.ollama_model if args.llm_backend == "ollama" else None,
                   "gguf": f"{args.gguf_repo}/{args.gguf_file}" if args.gguf_repo else None,
                   "num_ctx": args.num_ctx if args.llm_backend == "ollama" else None,
                   "json_format": args.llm_backend == "ollama" and not args.no_format,
                   "quant": args.quant if args.llm_backend == "transformers" else None,
                   "tool2": not args.no_tool2, "tool2_mode": args.tool2_mode,
                   "tool2_chains": TOOL2_CHAINS[args.tool2_mode],
                   "candidates": CANDIDATES, "rrf_k": RRF_K, "tool1_top_k": tool1_k,
                   "reranker": None, "final_k": args.final_k,
                   "embed_keep": args.embed_keep,
                   "tool1_lang_split": True, "max_retry": MAX_RETRY, "max_tokens": MAX_TOKENS,
                   "decoding": "greedy, thinking off"},
        "revisions": assets.revisions,
    }
    log(f"máy: {report['machine'].get('gpu')} ({report['machine'].get('gpu_vram_gb')} GB), ghi kết quả vào {out}")
    write_report(out, report)
    started = time.perf_counter()

    if "retrieval" in phases:
        t0 = time.perf_counter()
        report["retrieval"] = eval_retrieval(assets, args)
        report["retrieval"]["minutes"] = round((time.perf_counter() - t0) / 60, 1)
        write_report(out, report)

    if {"components", "e2e"} & set(phases):
        retriever = None
        if "e2e" in phases:
            retriever = Retriever(assets, args.e2e_embed_device, top_k=tool1_k, keep=args.embed_keep)
            log(f"[e2e] chuẩn bị chỉ mục nhóm {', '.join(groups)} (vector chunk + BM25) trước khi nạp LLM")
            retriever.prepare(args.device)
        vram_reset()
        t0 = time.perf_counter()
        llm = make_llm(args, assets)
        report["orchestrator"] = {"base_model": llm.base_model, "adapter": llm.adapter,
                                  "load_s": round(time.perf_counter() - t0, 1), "vram_after_load_gb": vram_peak_gb(),
                                  **({"ollama": llm.info} if args.llm_backend == "ollama" else {})}
        write_report(out, report)
        if "components" in phases:
            t0 = time.perf_counter()
            report["components"] = eval_components(assets, llm, args)
            report["components"]["minutes"] = round((time.perf_counter() - t0) / 60, 1)
            write_report(out, report)
        if "e2e" in phases:
            t0 = time.perf_counter()
            tool2 = None if args.no_tool2 else Tool2(assets.work / "tool2_cache", args.tool2_mode)
            pipeline = Pipeline(llm, retriever, tool2, system_prompts(assets), final_k=args.final_k)
            report["e2e"] = eval_e2e(assets, pipeline, args)
            judge_path = out.with_suffix(".judge.jsonl")
            with open(judge_path, "w", encoding="utf-8") as f:
                for rec in judge_records(report["e2e"]["items"]):
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            report["e2e"]["judge_file"] = judge_path.name
            log(f"[e2e] dữ liệu cho LLM-as-a-Judge: {judge_path}")
            report["e2e"]["embedding_models"] = {g: retriever.model_for(g) for g in retriever.groups}
            report["e2e"]["embedding_loads"] = {"count": len(retriever.loads), "keep_in_memory": retriever.keep,
                                                "seconds": latency([x["seconds"] for x in retriever.loads])}
            report["e2e"]["minutes"] = round((time.perf_counter() - t0) / 60, 1)
            write_report(out, report)

    report["minutes"] = round((time.perf_counter() - started) / 60, 1)
    write_report(out, report)
    log(f"xong sau {report['minutes']} phút: {out}")
    if "retrieval" in report:
        log(f"retrieval {args.group} (MRR@10): " + ", ".join(
            f"{m}={v['mrr@10']}" for m, v in report["retrieval"]["macro_avg"].items()))
    if "components" in report:
        log("components: " + ", ".join(f"{t}={report['components'][t]['metrics']['score']}"
                                         for t in ("route", "check", "answer")))
    if "e2e" in report:
        s = report["e2e"]["summary"]
        log(f"e2e: đúng nhánh {s.get('outcome_ok')}, đoạn đúng tìm được "
            f"{s.get('gold_chunk', {}).get('in_any_round')}, tổng thời gian p50 "
            f"{s.get('latency', {}).get('total', {}).get('p50_s')} s, lỗi {s.get('crashed')} câu")
        t2 = s.get("tool2") or {}
        if t2.get("calls"):
            log(f"tool2 ({t2['mode']}): {t2['calls']} lần gọi, cho đoạn {t2['gave_passages']}, lỗi "
                f"{t2['source_errors'] or 0}, được chọn làm bằng chứng {t2['evidence_by_source']}")


if __name__ == "__main__":
    main()
