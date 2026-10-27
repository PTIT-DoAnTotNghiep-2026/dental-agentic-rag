"""Fine-tune bge-m3 cho từng nhóm bệnh từ triplet của negatives (cần GPU, ví dụ Google Colab: notebooks/finetune_colab.ipynb).

    python -m dental_data.finetune.train pack --group all            # máy local: gói dữ liệu -> data/finetune/train_bundle.zip
    python -m dental_data.finetune.train run  --group sau-rang       # máy có GPU: huấn luyện, đánh giá, mã hóa chunk
    python -m dental_data.finetune.train eval --group sau-rang --model <thư mục mô hình>

Đầu vào: <nhóm>/triplets_train.jsonl, <nhóm>/queries_dev.jsonl (lệnh mine của negatives) và chunk của nhóm.

Huấn luyện (thư viện sentence-transformers, chỉ phần vector dense của bge-m3, là phần lưu trong pgvector):
- mỗi dòng huấn luyện: câu hỏi, một positive, NUM_NEG negative bốc ngẫu nhiên trong 15 negative đã đào; mỗi epoch bốc
  lại, nên dữ liệu gồm EPOCHS bản của tập train với negative khác nhau;
- hàm mất mát CachedMultipleNegativesRankingLoss: negative gồm hard negative của dòng đó và mọi đoạn văn khác trong lô
  (in-batch); kỹ thuật GradCache giữ bộ nhớ GPU cố định theo MINI_BATCH, nên lô lớn (BATCH) vẫn chạy trên GPU 16 GB;
- lô không chứa hai văn bản trùng nhau (BatchSamplers.NO_DUPLICATES): hai câu hỏi cùng positive, hay negative của câu
  này trùng positive của câu khác, không nằm chung lô (tránh negative giả trong in-batch);
- đánh giá trên dev khoảng mỗi epoch để theo dõi (eval_history trong train.json), giữ mô hình ở cuối quá trình.

Đánh giá: hit@1, hit@10, MRR@10 trên dev, cùng định nghĩa với mining.json (kho tìm kiếm = mọi chunk của nhóm), tính cho
mô hình gốc và mô hình fine-tune trên cùng máy, tách theo loại cặp (vi-vi, vi-en).

Đầu ra (<out-dir> mặc định data/finetune/, <model-dir> mặc định <out-dir>/models/):
    <model-dir>/bge-m3-ft-<nhóm>/        mô hình fine-tune (float16, định dạng sentence-transformers)
    emb/bge-m3-ft-<nhóm>/chunks.npy ...  vector chunk của nhóm bằng mô hình fine-tune, cùng định dạng emb/bge-m3/ (nạp vào
                                         pgvector bằng load_db --model bge-m3-ft-<nhóm>)
    <nhóm>/train.json                    tham số, thời gian, độ chính xác trước và sau fine-tune
`run` bỏ qua nhóm đã có train.json (chạy tiếp sau khi Colab ngắt), --force để chạy lại.
"""
import argparse
import json
import random
import time
import zipfile
from pathlib import Path

import numpy as np

from ..storage import read_jsonl, setup_console, write_jsonl
from .negatives import VectorStore, emb_dir, embed_text, rank_metrics, text_hash
from .queries import DISEASE_GROUPS, Paths, _now, corpus_version, load_chunks

BASE_MODEL = "BAAI/bge-m3"
NUM_NEG = 7          # hard negative mỗi dòng (FlagEmbedding: train_group_size 8 = 1 positive + 7 negative)
EPOCHS = 2
BATCH = 32           # số câu hỏi mỗi lô; mỗi câu hỏi có thêm BATCH - 1 positive của câu khác làm negative in-batch
MINI_BATCH = 8       # số văn bản mỗi lần chạy qua GPU (GradCache); giảm nếu hết bộ nhớ GPU
LR = 1e-5
WARMUP = 0.1         # tỉ lệ bước tăng dần learning rate
MAX_LEN = 512        # token; chunk dài nhất khoảng 1600 ký tự, dưới 512 token
SEED = 42
ENCODE_BATCH = 64
BUNDLE = "train_bundle.zip"
TRAIN_FILES = ("triplets_train.jsonl", "queries_dev.jsonl", "mining.json")


def ft_name(group: str) -> str:
    return f"bge-m3-ft-{group}"


# ---------- dữ liệu ----------

def make_rows(triplets: list[dict], num_neg: int = NUM_NEG, epochs: int = EPOCHS, seed: int = SEED) -> list[dict]:
    """Dòng huấn luyện (anchor, positive, negative_1..negative_<num_neg>), epochs bản với positive / negative bốc lại.
    Câu hỏi ít negative hơn num_neg thì bốc lặp (số cột phải bằng nhau ở mọi dòng)."""
    rng = random.Random(seed)
    rows = []
    for _ in range(epochs):
        for t in triplets:
            neg = rng.sample(t["neg"], num_neg) if len(t["neg"]) >= num_neg else rng.choices(t["neg"], k=num_neg)
            rows.append({"anchor": t["query"], "positive": rng.choice(t["pos"])}
                        | {f"negative_{i + 1}": n for i, n in enumerate(neg)})
    return rows


def dev_metrics(encode, chunks: list[dict], dev: list[dict]) -> dict:
    """encode(texts, is_query) -> vector độ dài 1. Hạng của positive tốt nhất như mine; chung và theo loại cặp."""
    row_of = {c["id"]: i for i, c in enumerate(chunks)}
    dev = [q for q in dev if any(p in row_of for p in q["pos_ids"])]
    C = encode([embed_text(c) for c in chunks], False)
    Q = encode([q["query"] for q in dev], True)
    ranks: dict[str, list[int]] = {"all": []}
    for q, scores in zip(dev, Q @ C.T):
        pos_score = max(scores[row_of[p]] for p in q["pos_ids"] if p in row_of)
        r = int((scores > pos_score).sum()) + 1
        ranks["all"].append(r)
        ranks.setdefault(q.get("lang_pair") or "?", []).append(r)
    return {k: rank_metrics(v) for k, v in ranks.items()}


def save_vectors(paths: Paths, model: str, chunks: list[dict], vecs: np.ndarray, meta: dict):
    """Ghi emb/<mô hình>/chunks.npy + chunks.jsonl như encode của negatives (load_db đọc được)."""
    store = VectorStore(emb_dir(paths, model), "chunks")
    for c, v in zip(chunks, vecs):
        store.put(c["id"], text_hash(embed_text(c)), np.asarray(v, np.float32))
    store.save()
    (emb_dir(paths, model) / "meta.json").write_text(json.dumps(
        {"model": model, "backend": "sentence-transformers", "text_field": "embed_text", "normalized": True,
         "updated_at": _now()} | meta, ensure_ascii=False, indent=2), encoding="utf-8")


def pack(paths: Paths, groups: list[str], dest: Path) -> Path:
    """Gói chunk + triplet + dev của các nhóm: chunk_data/<nhóm>/chunks.jsonl, finetune/<nhóm>/<file>."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for g in groups:
            gdir = paths.group_dir(g)
            if not (gdir / "triplets_train.jsonl").exists():
                raise SystemExit(f"pack [{g}]: chưa có {gdir / 'triplets_train.jsonl'} (chạy mine của negatives trước)")
            z.write(paths.chunks_file(g), f"chunk_data/{g}/chunks.jsonl")
            for f in TRAIN_FILES:
                if (gdir / f).exists():
                    z.write(gdir / f, f"finetune/{g}/{f}")
    print(f"pack [{', '.join(groups)}]: {dest} ({dest.stat().st_size / 2 ** 20:.0f} MB)")
    return dest


# ---------- mô hình (cần sentence-transformers, torch) ----------

def load_model(name: str):
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(name)
    model.max_seq_length = MAX_LEN
    return model


def encoder(model, batch: int = ENCODE_BATCH):
    def encode(texts: list[str], is_query: bool) -> np.ndarray:
        return model.encode(texts, batch_size=batch, normalize_embeddings=True, convert_to_numpy=True,
                            show_progress_bar=not is_query).astype(np.float32)
    return encode


def fit(model, triplets: list[dict], chunks: list[dict], dev: list[dict], args, ckpt_dir: Path):
    import torch
    from datasets import Dataset
    from sentence_transformers import SentenceTransformerTrainer, SentenceTransformerTrainingArguments
    from sentence_transformers.evaluation import InformationRetrievalEvaluator
    from sentence_transformers.losses import CachedMultipleNegativesRankingLoss
    from sentence_transformers.training_args import BatchSamplers

    rows = make_rows(triplets, args.num_neg, args.epochs, args.seed)
    data = Dataset.from_list(rows)
    ids = {c["id"] for c in chunks}
    dev = [q for q in dev if any(p in ids for p in q["pos_ids"])]
    evaluator = InformationRetrievalEvaluator(
        queries={q["qid"]: q["query"] for q in dev},
        corpus={c["id"]: embed_text(c) for c in chunks},
        relevant_docs={q["qid"]: {p for p in q["pos_ids"] if p in ids} for q in dev},
        name="dev", accuracy_at_k=[1, 10], precision_recall_at_k=[10], mrr_at_k=[10], ndcg_at_k=[10],
        map_at_k=[10], batch_size=ENCODE_BATCH, show_progress_bar=False)
    # bf16 chỉ nhanh trên GPU từ thế hệ Ampere (A100, L4); T4 dùng fp16
    gpu = torch.cuda.is_available()
    bf16 = gpu and torch.cuda.get_device_capability()[0] >= 8
    targs = SentenceTransformerTrainingArguments(
        output_dir=str(ckpt_dir), num_train_epochs=1,  # dữ liệu đã gồm args.epochs bản (make_rows)
        per_device_train_batch_size=args.batch, learning_rate=args.lr, warmup_ratio=WARMUP,
        fp16=gpu and not bf16, bf16=bf16, batch_sampler=BatchSamplers.NO_DUPLICATES, seed=args.seed,
        # đánh giá dev khoảng mỗi epoch để theo dõi (eval_history trong train.json); mô hình giữ lại là bản cuối
        eval_strategy="steps", eval_steps=1 / args.epochs if args.epochs > 1 else 0.5, save_strategy="no",
        logging_steps=10, report_to="none")
    loss = CachedMultipleNegativesRankingLoss(model, mini_batch_size=args.mini_batch)
    trainer = SentenceTransformerTrainer(model=model, args=targs, train_dataset=data, loss=loss, evaluator=evaluator)
    print(f"  huấn luyện: {len(rows)} dòng ({args.epochs} epoch × {len(triplets)} câu hỏi), lô {args.batch}, "
          f"{args.num_neg} hard negative, khoảng {len(rows) // args.batch} bước", flush=True)
    trainer.train()
    return trainer.state.log_history


def run(paths: Paths, group: str, args):
    import torch
    gdir = paths.group_dir(group)
    report_path = gdir / "train.json"
    name = ft_name(group)
    out_model = Path(args.model_dir or paths.out_dir / "models") / name
    if report_path.exists() and not args.force:
        print(f"run [{group}]: đã có {report_path}, bỏ qua (--force để chạy lại)")
        return json.loads(report_path.read_text(encoding="utf-8"))
    chunks = load_chunks(paths, group)
    triplets = read_jsonl(gdir / "triplets_train.jsonl")
    dev = read_jsonl(gdir / "queries_dev.jsonl")
    if not triplets:
        raise SystemExit(f"run [{group}]: chưa có {gdir / 'triplets_train.jsonl'} (chạy mine của negatives trước)")
    gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    print(f"run [{group}]: {len(chunks)} chunk, train {len(triplets)}, dev {len(dev)}, thiết bị {gpu}", flush=True)

    model = load_model(args.base)
    base = dev_metrics(encoder(model), chunks, dev)
    print(f"  {args.base} gốc trên dev: {base['all']}", flush=True)
    started = time.time()
    history = fit(model, triplets, chunks, dev, args, Path(args.ckpt_dir) / name)
    minutes = round((time.time() - started) / 60, 1)

    if torch.cuda.is_available():
        model.half()  # float16: mô hình nhẹ một nửa (khoảng 1,1 GB), độ chính xác truy hồi gần như không đổi
    model.save(str(out_model))
    enc = encoder(model)
    tuned = dev_metrics(enc, chunks, dev)
    print(f"  {name} trên dev: {tuned['all']}", flush=True)
    save_vectors(paths, name, chunks, enc([embed_text(c) for c in chunks], False),
                 {"base_model": args.base, "model_path": str(out_model)})

    report = {"model": name, "base_model": args.base, "group": group, "corpus_version": corpus_version(chunks),
              "created_at": _now(), "device": gpu, "train_minutes": minutes,
              "params": {k: getattr(args, k) for k in ("epochs", "batch", "mini_batch", "num_neg", "lr", "seed")}
              | {"max_len": MAX_LEN, "warmup_ratio": WARMUP, "loss": "CachedMultipleNegativesRankingLoss"},
              "train": len(triplets), "dev": {"base": base, "finetuned": tuned},
              "eval_history": [h for h in history if any(k.startswith("eval_") for k in h)]}
    gdir.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  -> {out_model}, {emb_dir(paths, name)}, {report_path} ({minutes} phút huấn luyện)")
    return report


def evaluate(paths: Paths, group: str, model_name: str, out: Path | None):
    chunks = load_chunks(paths, group)
    dev = read_jsonl(paths.group_dir(group) / "queries_dev.jsonl")
    m = dev_metrics(encoder(load_model(model_name)), chunks, dev)
    print(f"eval [{group}] {model_name}: " + json.dumps(m, ensure_ascii=False))
    if out:
        write_jsonl(out, [{"group": group, "model": model_name, "created_at": _now()} | m])


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.train")
    p.add_argument("--data-dir", help="thư mục chứa <nhóm>/chunks.jsonl (mặc định: $FINETUNE_DATA_DIR "
                                      "hoặc data/chunk_data/)")
    p.add_argument("--chunks", help="file chunks.jsonl của nhóm, thay cho --data-dir (chỉ với một nhóm)")
    p.add_argument("--out-dir", help="thư mục chứa <nhóm>/triplets_train.jsonl (mặc định: $FINETUNE_OUT_DIR "
                                     "hoặc data/finetune/)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pk = sub.add_parser("pack", help=f"gói dữ liệu huấn luyện thành một file zip (mặc định <out-dir>/{BUNDLE})")
    pk.add_argument("--group", required=True, choices=DISEASE_GROUPS + ["all"])
    pk.add_argument("--dest", help="đường dẫn file zip")
    r = sub.add_parser("run", help="fine-tune, đánh giá trên dev, mã hóa chunk bằng mô hình mới")
    r.add_argument("--group", required=True, choices=DISEASE_GROUPS + ["all"])
    r.add_argument("--base", default=BASE_MODEL, help=f"mô hình gốc (mặc định {BASE_MODEL})")
    r.add_argument("--model-dir", help="thư mục lưu mô hình fine-tune (mặc định <out-dir>/models/)")
    r.add_argument("--ckpt-dir", default="checkpoints", help="thư mục checkpoint tạm khi huấn luyện")
    r.add_argument("--epochs", type=int, default=EPOCHS, help=f"mặc định {EPOCHS}")
    r.add_argument("--batch", type=int, default=BATCH, help=f"số câu hỏi mỗi lô (mặc định {BATCH})")
    r.add_argument("--mini-batch", type=int, default=MINI_BATCH, help=f"số văn bản mỗi lần qua GPU, giảm nếu hết bộ "
                                                                      f"nhớ (mặc định {MINI_BATCH})")
    r.add_argument("--num-neg", type=int, default=NUM_NEG, help=f"hard negative mỗi dòng (mặc định {NUM_NEG})")
    r.add_argument("--lr", type=float, default=LR, help=f"learning rate (mặc định {LR})")
    r.add_argument("--seed", type=int, default=SEED)
    r.add_argument("--force", action="store_true", help="chạy lại nhóm đã có train.json")
    e = sub.add_parser("eval", help="đánh giá một mô hình trên dev của nhóm")
    e.add_argument("--group", required=True, choices=DISEASE_GROUPS)
    e.add_argument("--model", default=BASE_MODEL, help="tên trên Hugging Face hoặc thư mục mô hình")
    e.add_argument("--out", help="ghi kết quả vào file jsonl")

    args = p.parse_args()
    groups = DISEASE_GROUPS if args.group == "all" else [args.group]
    if args.chunks and len(groups) > 1:
        raise SystemExit("--chunks chỉ dùng với một nhóm (--group <nhóm>)")
    paths = Paths.resolve(args.data_dir, args.out_dir, args.chunks)
    if args.cmd == "pack":
        pack(paths, groups, Path(args.dest) if args.dest else paths.out_dir / BUNDLE)
    elif args.cmd == "run":
        for g in groups:
            run(paths, g, args)
    else:
        evaluate(paths, args.group, args.model, Path(args.out) if args.out else None)


if __name__ == "__main__":
    main()
