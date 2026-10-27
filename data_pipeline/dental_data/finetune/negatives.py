"""Đào hard negative cho fine-tune embedding bằng bge-m3 gốc (chạy qua Ollama), theo từng nhóm bệnh.

    ollama pull bge-m3
    python -m dental_data.finetune.negatives encode --group all   # vector chunk + câu hỏi -> emb/<mô hình>/
    python -m dental_data.finetune.negatives mine   --group all   # -> <nhóm>/triplets_train.jsonl, <nhóm>/queries_dev.jsonl
    python -m dental_data.finetune.negatives status --group all

Đầu vào: chunk của nhóm (cùng cách tìm đường dẫn với queries: --data-dir, --chunks, FINETUNE_DATA_DIR) và câu hỏi
<nhóm>/queries_heading.jsonl, <nhóm>/queries_llm.jsonl (lệnh heading / merge của queries).

Hai loại negative:
- dense: đoạn văn mà bge-m3 gốc xếp hạng cao cho câu hỏi nhưng không phải đáp án, đào sẵn và ghi vào file;
- in-batch: positive của các câu hỏi khác trong cùng lô huấn luyện, do bộ huấn luyện tự lấy (không cần đào). Lô không
  được chứa hai câu hỏi cùng positive (một chunk có 3-5 câu hỏi), nên mỗi dòng giữ `pos_ids` để bộ huấn luyện kiểm tra.

Lọc negative giả (đoạn cũng trả lời được câu hỏi): bỏ chunk cùng bài (`doc_id`) với positive, chunk trùng văn bản với
positive hay với negative đã chọn, và chunk có điểm > MARGIN × điểm positive; trong số còn lại xét TOP_K chunk cao điểm
nhất. Câu hỏi mà mô hình gốc xếp positive ở hạng thấp vẫn có negative (ngay dưới positive), không bị bỏ. Negative ưu tiên cùng ngôn ngữ với
positive (cặp vi-en lấy chunk tiếng Anh, vi-vi lấy chunk tiếng Việt), thêm tối đa OTHER_LANG chunk ngôn ngữ kia.

Tập dev (theo dõi khi huấn luyện, chọn checkpoint) tách theo bài của positive (hash `doc_id`): mọi câu hỏi của một bài
cùng nằm một phía; cùng dữ liệu thì máy nào cũng ra cùng cách chia, kể cả giữa các nhóm.

Đầu ra (mặc định data/finetune/):
    emb/<mô hình>/chunks.npy  chunks.jsonl     vector chunk (float32, độ dài 1) và (id, hash văn bản) theo cùng thứ tự,
    emb/<mô hình>/queries.npy queries.jsonl    tương tự cho câu hỏi, id = hash nội dung câu hỏi (merge đánh lại qid
                                               mỗi lần chạy); dùng chung mọi nhóm; vector chunk nạp thẳng vào pgvector
    emb/<mô hình>/meta.json                    (bảng chunk_embeddings, cột model = tên mô hình)
    <nhóm>/triplets_train.jsonl   định dạng FlagEmbedding: query, pos, neg, pos_scores, neg_scores (+ id để kiểm tra)
    <nhóm>/queries_dev.jsonl      câu hỏi dev: qid, query, pos_ids (kho tìm kiếm = chunk của nhóm)
    <nhóm>/mining.json            tham số, số lượng, độ chính xác truy hồi của mô hình gốc (mốc so sánh)

`encode` chạy tiếp được: chỉ mã hóa chunk / câu hỏi chưa có hoặc đã đổi văn bản, lưu sau mỗi SAVE_EVERY lô.
"""
import argparse
import hashlib
import json
import os
import time
from pathlib import Path

import numpy as np
import requests

from ..storage import read_jsonl, setup_console, write_jsonl
from .queries import DISEASE_GROUPS, Paths, _hash, _now, _slug, corpus_version, load_chunks
from .review import QUERY_FILES

MODEL = "bge-m3"
OLLAMA_URL = "http://localhost:11434"
TEXT_FIELD = "embed_text"  # cùng văn bản với cột embed_text trong bảng dental_clinic_knowledge
BATCH = 32                 # số văn bản mỗi request
SAVE_EVERY = 20            # lưu vector sau mỗi 20 lô
PRINT_EVERY = 60           # in tiến độ mỗi 60 giây (trên CPU, 20 lô mất 10-15 phút)
TIMEOUT = 300

TOP_K = 50          # xét 50 chunk giống câu hỏi nhất trong số chunk có điểm ≤ MARGIN × điểm positive
NUM_NEG = 15        # số negative lưu cho mỗi câu hỏi; bộ huấn luyện bốc ngẫu nhiên 7 trong số này mỗi lượt
MARGIN = 0.95       # bỏ chunk có điểm > 95% điểm positive (dễ là đáp án thật)
OTHER_LANG = 3      # số negative tối đa khác ngôn ngữ với positive
DEV_RATIO = 0.1     # tỉ lệ bài (doc_id) dành cho tập dev


class EmbedError(Exception):
    pass


def embed_text(c: dict) -> str:
    return c.get(TEXT_FIELD) or c.get("passage") or c["text"]


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def normalize(vecs: np.ndarray) -> np.ndarray:
    vecs = np.asarray(vecs, dtype=np.float32)
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs / np.where(norms == 0, 1, norms)


class OllamaEmbedder:
    """Gọi /api/embed của Ollama, thử lại khi lỗi mạng (chờ 2, 4, 8 giây)."""

    def __init__(self, model: str = MODEL, base_url: str | None = None, retries: int = 3):
        self.model, self.retries = model, retries
        self.base_url = (base_url or os.getenv("OLLAMA_URL") or OLLAMA_URL).rstrip("/")

    def embed(self, texts: list[str]) -> np.ndarray:
        last = None
        for attempt in range(self.retries + 1):
            try:
                r = requests.post(f"{self.base_url}/api/embed", timeout=TIMEOUT,
                                  json={"model": self.model, "input": texts, "truncate": True})
                if r.status_code >= 400:
                    raise EmbedError(f"HTTP {r.status_code}: {r.text[:300]}")
                vecs = r.json()["embeddings"]
                if len(vecs) != len(texts):
                    raise EmbedError(f"gửi {len(texts)} văn bản, nhận {len(vecs)} vector")
                return normalize(vecs)
            except (requests.RequestException, EmbedError, KeyError) as e:
                last = e
                if "not found" in str(e):  # chưa pull mô hình: thử lại vô ích
                    break
            if attempt < self.retries:
                time.sleep(2 ** (attempt + 1))
        raise EmbedError(f"{self.model} @ {self.base_url}: {last}")


class VectorStore:
    """Vector theo id: <tên>.npy (float32, độ dài 1) và <tên>.jsonl (id, hash văn bản), dòng thứ i ứng với hàng thứ i.
    Văn bản đổi (hash khác) thì mã hóa lại, ghi đè đúng hàng cũ. File .npy ghi trước .jsonl, nên khi bị ngắt giữa hai
    lần ghi, .npy chỉ có thể dài hơn: phần thừa được bỏ khi đọc."""

    def __init__(self, folder: Path, name: str):
        self.npy, self.index = folder / f"{name}.npy", folder / f"{name}.jsonl"
        rows = read_jsonl(self.index)
        vecs = np.load(self.npy) if self.npy.exists() else np.zeros((0, 0), np.float32)
        if len(vecs) < len(rows):
            raise SystemExit(f"{self.npy} có {len(vecs)} vector nhưng {self.index} có {len(rows)} dòng: xóa cả hai "
                             f"file rồi chạy lại encode")
        self.ids = [r["id"] for r in rows]
        self.hashes = [r["hash"] for r in rows]
        self.vecs = list(vecs[:len(rows)])
        self.pos = {k: i for i, k in enumerate(self.ids)}

    def has(self, key: str, h: str) -> bool:
        i = self.pos.get(key)
        return i is not None and self.hashes[i] == h

    def put(self, key: str, h: str, vec: np.ndarray):
        i = self.pos.get(key)
        if i is None:
            self.pos[key] = len(self.ids)
            self.ids.append(key)
            self.hashes.append(h)
            self.vecs.append(vec)
        else:
            self.hashes[i], self.vecs[i] = h, vec

    def matrix(self, keys: list[str]) -> np.ndarray:
        return np.stack([self.vecs[self.pos[k]] for k in keys])

    def save(self):
        self.npy.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.npy.with_suffix(".tmp")
        with tmp.open("wb") as f:
            np.save(f, np.stack(self.vecs) if self.vecs else np.zeros((0, 0), np.float32))
        os.replace(tmp, self.npy)
        write_jsonl(self.index.with_suffix(".tmp"), [{"id": k, "hash": h} for k, h in zip(self.ids, self.hashes)])
        os.replace(self.index.with_suffix(".tmp"), self.index)


def has_query(store: VectorStore, q: dict) -> bool:
    """Câu hỏi lưu theo hash nội dung (id = hash), không theo qid."""
    h = text_hash(q["query"])
    return store.has(h, h)


def emb_dir(paths: Paths, model: str) -> Path:
    return paths.out_dir / "emb" / _slug(model)


def load_queries(paths: Paths, group: str) -> list[dict]:
    return [q for f in QUERY_FILES for q in read_jsonl(paths.group_dir(group) / f)]


# ---------- mã hóa ----------

def encode_items(store: VectorStore, items: list[tuple[str, str]], embedder, batch: int, label: str) -> int:
    """items: (id, văn bản). Mã hóa phần chưa có / đã đổi văn bản; trả về số mục mới mã hóa."""
    todo = [(k, t, text_hash(t)) for k, t in items if not store.has(k, text_hash(t))]
    print(f"  {label}: {len(items) - len(todo)} đã có, {len(todo)} cần mã hóa")
    started = last_print = time.time()
    try:
        for n in range(0, len(todo), batch):
            part = todo[n:n + batch]
            for (k, _, h), v in zip(part, embedder.embed([t for _, t, _ in part])):
                store.put(k, h, v)
            done = n + len(part)
            saved = (n // batch + 1) % SAVE_EVERY == 0 or done == len(todo)
            if saved:
                store.save()
            if saved or time.time() - last_print >= PRINT_EVERY:
                last_print = time.time()
                elapsed = last_print - started
                left = elapsed / done * (len(todo) - done)
                print(f"    {done}/{len(todo)} ({elapsed / 60:.0f} phút, còn khoảng {left / 60:.0f} phút)"
                      + (" - đã lưu" if saved else ""), flush=True)
    except EmbedError as e:
        store.save()
        raise SystemExit(f"lỗi khi mã hóa ({e}); phần đã xong vẫn được lưu, chạy lại để làm tiếp")
    except KeyboardInterrupt:
        store.save()
        raise SystemExit("dừng; phần đã xong vẫn được lưu, chạy lại để làm tiếp")
    return len(todo)


def encode(paths: Paths, group: str, stores: dict[str, VectorStore], embedder, batch: int = BATCH):
    chunks = load_chunks(paths, group)
    queries = load_queries(paths, group)
    print(f"encode [{group}]: {len(chunks)} chunk, {len(queries)} câu hỏi")
    if not queries:
        print("  ! chưa có câu hỏi (chạy heading / merge của queries trước)")
    encode_items(stores["chunks"], [(c["id"], embed_text(c)) for c in chunks], embedder, batch, "chunk")
    texts = dict.fromkeys(q["query"] for q in queries)  # câu hỏi trùng nhau chỉ mã hóa một lần
    encode_items(stores["queries"], [(text_hash(t), t) for t in texts], embedder, batch, "câu hỏi")


def open_stores(paths: Paths, model: str) -> dict[str, VectorStore]:
    d = emb_dir(paths, model)
    return {name: VectorStore(d, name) for name in ("chunks", "queries")}


def write_meta(paths: Paths, model: str, base_url: str):
    d = emb_dir(paths, model)
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps(
        {"model": model, "backend": "ollama", "base_url": base_url, "text_field": TEXT_FIELD, "normalized": True,
         "updated_at": _now()}, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- đào negative ----------

def is_dev(doc_id: str, ratio: float) -> bool:
    return _hash(doc_id) % 1000 < ratio * 1000


def pick_negatives(scores: np.ndarray, pos_rows: list[int], chunks: list[dict], texts: list[str],
                   top_k: int = TOP_K, num_neg: int = NUM_NEG, margin: float = MARGIN,
                   other_lang: int = OTHER_LANG) -> list[int]:
    """Hàng chunk làm negative cho một câu hỏi, xếp theo điểm giảm dần. `scores`: cosine giữa câu hỏi và mọi chunk.

    Chỉ xét top_k chunk cao điểm nhất trong số chunk có điểm ≤ margin × điểm positive. Câu hỏi mà mô hình gốc xếp
    positive ở hạng thấp (mọi chunk đứng đầu đều điểm cao hơn positive, có thể cũng là đáp án) vẫn có negative, lấy
    ngay dưới positive, thay vì bị bỏ khỏi tập train."""
    pos_score = max(scores[r] for r in pos_rows)
    pos_docs = {chunks[r]["doc_id"] for r in pos_rows}
    pos_lang = chunks[pos_rows[0]]["lang"]
    seen = {texts[r] for r in pos_rows}
    eligible = np.flatnonzero(scores <= margin * pos_score)
    k = min(top_k, len(eligible))
    if not k:
        return []
    top = eligible[np.argpartition(-scores[eligible], k - 1)[:k]]
    same, other = [], []
    for r in top[np.argsort(-scores[top], kind="stable")]:
        c = chunks[r]
        if r in pos_rows or c["doc_id"] in pos_docs or texts[r] in seen:
            continue
        seen.add(texts[r])
        (same if c["lang"] == pos_lang else other).append(int(r))
    take = other[:other_lang]
    take += same[:num_neg - len(take)]
    take += other[other_lang:][:num_neg - len(take)]  # thiếu chunk cùng ngôn ngữ thì bù bằng ngôn ngữ kia
    return sorted(take, key=lambda r: -scores[r])


def rank_metrics(ranks: list[int]) -> dict:
    """Độ chính xác truy hồi theo hạng (từ 1) của positive tốt nhất: hit@1, hit@10, MRR@10."""
    if not ranks:
        return {}
    n = len(ranks)
    return {"n": n, "hit@1": round(sum(r == 1 for r in ranks) / n, 4),
            "hit@10": round(sum(r <= 10 for r in ranks) / n, 4),
            "mrr@10": round(sum(1 / r for r in ranks if r <= 10) / n, 4)}


def mine(paths: Paths, group: str, stores: dict[str, VectorStore], args) -> dict:
    chunks = load_chunks(paths, group)
    queries = load_queries(paths, group)
    row_of = {c["id"]: i for i, c in enumerate(chunks)}
    texts = [embed_text(c) for c in chunks]
    missing_c = sum(not stores["chunks"].has(c["id"], text_hash(t)) for c, t in zip(chunks, texts))
    missing_q = sum(not has_query(stores["queries"], q) for q in queries)
    if missing_c or missing_q:
        raise SystemExit(f"mine [{group}]: thiếu vector của {missing_c} chunk, {missing_q} câu hỏi (hoặc văn bản đã "
                         f"đổi): chạy `encode --group {group} --model {args.model}` trước")
    C = stores["chunks"].matrix([c["id"] for c in chunks])

    kept, no_pos = [], 0
    for q in queries:
        rows = [row_of[p] for p in q["pos_ids"] if p in row_of]
        if rows:
            kept.append((q, rows))
        else:
            no_pos += 1
    train, dev, no_neg = [], [], 0
    ranks = {"train": [], "dev": []}
    for start in range(0, len(kept), 512):  # nhân ma trận theo khối để không tốn bộ nhớ
        block = kept[start:start + 512]
        S = stores["queries"].matrix([text_hash(q["query"]) for q, _ in block]) @ C.T
        for (q, rows), scores in zip(block, S):
            pos_score = max(scores[r] for r in rows)
            side = "dev" if is_dev(chunks[rows[0]]["doc_id"], args.dev_ratio) else "train"
            ranks[side].append(int((scores > pos_score).sum()) + 1)
            info = {k: q.get(k) for k in ("qid", "query", "pos_ids", "lang_pair", "method", "style")} | {"group": group}
            if side == "dev":
                dev.append(info)
                continue
            neg = pick_negatives(scores, rows, chunks, texts, args.top_k, args.num_neg, args.margin, args.other_lang)
            if not neg:
                no_neg += 1
                continue
            train.append({"query": q["query"], "pos": [texts[r] for r in rows], "neg": [texts[r] for r in neg],
                          "pos_scores": [round(float(scores[r]), 4) for r in rows],
                          "neg_scores": [round(float(scores[r]), 4) for r in neg],
                          "neg_ids": [chunks[r]["id"] for r in neg]} | info)

    gdir = paths.group_dir(group)
    write_jsonl(gdir / "triplets_train.jsonl", train)
    write_jsonl(gdir / "queries_dev.jsonl", dev)
    report = {"model": args.model, "corpus_version": corpus_version(chunks), "created_at": _now(),
              "params": {k: getattr(args, k) for k in ("top_k", "num_neg", "margin", "other_lang", "dev_ratio")},
              "chunks": len(chunks), "train": len(train), "dev": len(dev), "dropped_no_negative": no_neg,
              "skipped_missing_positive": no_pos,
              "negatives_per_query": round(sum(len(t["neg"]) for t in train) / len(train), 2) if train else 0,
              "short_negatives": sum(len(t["neg"]) < args.num_neg for t in train),
              "base_model": {side: rank_metrics(r) for side, r in ranks.items()}}
    (gdir / "mining.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"mine [{group}]: train {len(train)} câu hỏi (trung bình {report['negatives_per_query']} negative, "
          f"{report['short_negatives']} câu ít hơn {args.num_neg}), dev {len(dev)} -> {gdir}")
    for side in ("train", "dev"):
        if report["base_model"][side]:
            m = report["base_model"][side]
            print(f"  {args.model} gốc trên {side}: hit@1 {m['hit@1']}, hit@10 {m['hit@10']}, mrr@10 {m['mrr@10']}")
    if no_neg:
        print(f"  ! {no_neg} câu hỏi không còn negative nào sau khi lọc (bỏ khỏi train)")
    if no_pos:
        print(f"  ! {no_pos} câu hỏi có positive không còn trong chunks.jsonl (bỏ qua)")
    return report


def status(paths: Paths, group: str, stores: dict[str, VectorStore]):
    chunks = load_chunks(paths, group)
    queries = load_queries(paths, group)
    nc = sum(stores["chunks"].has(c["id"], text_hash(embed_text(c))) for c in chunks)
    nq = sum(has_query(stores["queries"], q) for q in queries)
    gdir = paths.group_dir(group)
    train, dev = (len(read_jsonl(gdir / f)) for f in ("triplets_train.jsonl", "queries_dev.jsonl"))
    print(f"[{group}] vector: chunk {nc}/{len(chunks)}, câu hỏi {nq}/{len(queries)}; triplet train {train}, dev {dev}")


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.negatives")
    p.add_argument("--data-dir", help="thư mục chứa <nhóm>/chunks.jsonl (mặc định: $FINETUNE_DATA_DIR "
                                      "hoặc data/chunk_data/)")
    p.add_argument("--chunks", help="file chunks.jsonl của nhóm đang chạy, thay cho --data-dir (chỉ với một nhóm)")
    p.add_argument("--out-dir", help="thư mục kết quả (mặc định: $FINETUNE_OUT_DIR hoặc data/finetune/)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--group", required=True, choices=DISEASE_GROUPS + ["all"], help="nhóm bệnh (all: mọi nhóm)")
        sp.add_argument("--model", default=MODEL, help=f"tên mô hình embedding trong Ollama (mặc định {MODEL})")

    e = sub.add_parser("encode", help="mã hóa chunk và câu hỏi của nhóm bằng Ollama")
    common(e)
    e.add_argument("--base-url", help=f"địa chỉ Ollama (mặc định: $OLLAMA_URL hoặc {OLLAMA_URL})")
    e.add_argument("--batch", type=int, default=BATCH, help=f"số văn bản mỗi request (mặc định {BATCH})")
    m = sub.add_parser("mine", help="đào negative -> <nhóm>/triplets_train.jsonl, <nhóm>/queries_dev.jsonl")
    common(m)
    m.add_argument("--top-k", type=int, default=TOP_K, help=f"chỉ xét top K chunk (mặc định {TOP_K})")
    m.add_argument("--num-neg", type=int, default=NUM_NEG, help=f"số negative mỗi câu hỏi (mặc định {NUM_NEG})")
    m.add_argument("--margin", type=float, default=MARGIN, help=f"bỏ chunk có điểm > margin × điểm positive "
                                                                f"(mặc định {MARGIN})")
    m.add_argument("--other-lang", type=int, default=OTHER_LANG, help=f"số negative tối đa khác ngôn ngữ positive "
                                                                      f"(mặc định {OTHER_LANG})")
    m.add_argument("--dev-ratio", type=float, default=DEV_RATIO, help=f"tỉ lệ bài dành cho dev (mặc định {DEV_RATIO})")
    common(sub.add_parser("status", help="số vector đã có, số triplet / câu hỏi dev"))

    args = p.parse_args()
    groups = DISEASE_GROUPS if args.group == "all" else [args.group]
    if args.chunks and len(groups) > 1:
        raise SystemExit("--chunks chỉ dùng với một nhóm (--group <nhóm>)")
    paths = Paths.resolve(args.data_dir, args.out_dir, args.chunks)
    stores = open_stores(paths, args.model)
    if args.cmd == "encode":
        embedder = OllamaEmbedder(args.model, args.base_url)
        write_meta(paths, args.model, embedder.base_url)
    for group in groups:
        if args.cmd == "encode":
            encode(paths, group, stores, embedder, args.batch)
        elif args.cmd == "mine":
            mine(paths, group, stores, args)
        else:
            status(paths, group, stores)


if __name__ == "__main__":
    main()
