"""Bộ triplet cho Tool 1 tách ngôn ngữ: đoạn tiếng Việt ghép `query_vi`, đoạn tiếng Anh ghép `query_en`.

    python -m dental_data.finetune.embedding_lang_split build --group all   # ghép cặp, lọc trùng, tách train/dev/test theo bài
    python -m dental_data.finetune.embedding_lang_split mine  --group all   # mã hóa câu hỏi mới, đào negative trong cùng ngôn ngữ
    python -m dental_data.finetune.embedding_lang_split status --group all

Đầu vào:
- câu hỏi gốc `<src-dir>/<nhóm>/queries_heading.jsonl`, `queries_llm.jsonl` (lấy `qid` -> `pos_ids`);
- câu hỏi đã viết lại `<requery-dir>/**/*.teacher.jsonl`: `qid`, `safety`, `scope`, `query_vi`, `query_en` (xem
  `data/requery/TEACHER.md`);
- chunk của nhóm (`--data-dir`, như các module khác) để biết ngôn ngữ và bài (`doc_id`) của positive.

build:
1. Ghép cặp: bỏ câu `safety` khác `none` và câu `scope` là `non_dental` / `need_clarify`. Positive tiếng Việt dùng
   `query_vi`, positive tiếng Anh dùng `query_en`. Positive khác ngôn ngữ với positive đầu tiên bị bỏ.
2. Lọc trùng trong cùng ngôn ngữ:
   - câu giống hệt nhau (sau khi chuẩn hóa) được gộp thành một, `pos_ids` là hợp các positive;
   - câu gần trùng cùng tập positive (Jaccard theo từ ≥ NEAR_DUP) chỉ giữ câu đầu tiên.
3. Tách theo bài của positive, cùng quy ước với `finetune/scripts/benchmark_system.py`: hash(doc_id) % 1000 trong
   [0, 100) là dev, [100, 200) là test, còn lại là train. Câu có positive thuộc nhiều phía được xếp vào phía chặt nhất
   (test, rồi dev). `dental_out_of_kb` chỉ vào train (mặc định): khi chạy thật, câu loại này không đi vào Tool 1.

mine (tìm negative chỉ trong các chunk cùng ngôn ngữ với positive, vì Tool 1 tìm `query_vi` trên đoạn Việt và
`query_en` trên đoạn Anh):
- vector chunk dùng lại `<emb-dir>` (mặc định vector bge-m3 đã mã hóa ở `<src-dir>/emb/bge-m3/`); chunk thiếu được mã hóa
  thêm vào đó;
- câu hỏi mới được mã hóa vào `<out-dir>/emb/<mô hình>/queries.*`;
- cách chọn negative giống `negatives.pick_negatives` (margin, top-k, bỏ cùng bài, bỏ trùng văn bản);
- độ chính xác của mô hình gốc được đo trên kho cùng ngôn ngữ, cho từng phía và từng ngôn ngữ.

Đầu ra `<out-dir>/<nhóm>/`:
    queries_train.jsonl, queries_dev.jsonl, queries_test.jsonl   qid, query, lang, pos_ids, scope, method, ...
    build.json                                                   số lượng từng bước lọc
    triplets_train.jsonl                                         định dạng FlagEmbedding + qid, lang, pos_ids, neg_ids
    mining.json                                                  tham số, số lượng, mốc mô hình gốc
Khi huấn luyện, mỗi lô nên chỉ chứa một ngôn ngữ (trường `lang`), để in-batch negative cùng ngôn ngữ với câu hỏi.
"""
import argparse
import json
import re
import unicodedata
from pathlib import Path

import numpy as np

from ..settings import DATA_DIR
from ..storage import read_jsonl, setup_console, write_jsonl
from .negatives import (MARGIN, MODEL, NUM_NEG, OLLAMA_URL, TOP_K, OllamaEmbedder, VectorStore, embed_text,
                        encode_items, pick_negatives, rank_metrics, text_hash)
from .queries import DISEASE_GROUPS, _hash, _now, _slug, corpus_version
from .review import QUERY_FILES

SRC_DIR = DATA_DIR / "data_final" / "finetune"
CHUNK_DIR = DATA_DIR / "data_final" / "chunk_data"
REQUERY_DIR = DATA_DIR / "requery" / "pending"
OUT_DIR = DATA_DIR / "data_final" / "finetune_embedding_lang_split"

DROP_SCOPES = {"non_dental", "need_clarify"}
NEAR_DUP = 0.8          # Jaccard theo từ từ mức này trở lên (cùng tập positive) coi là gần trùng
DEV_RANGE = (0, 100)    # hash(doc_id) % 1000
TEST_RANGE = (100, 200)
SPLITS = ("train", "dev", "test")
QUERY_FIELD = {"vi": "query_vi", "en": "query_en"}


# ---------- đọc dữ liệu ----------

def group_of_qid(qid: str) -> str | None:
    for g in sorted(DISEASE_GROUPS, key=len, reverse=True):
        if qid.startswith(g + "-"):
            return g
    return None


def load_teacher(requery_dir: Path) -> dict[str, dict]:
    """qid -> nhãn teacher, đọc mọi file *.teacher.jsonl (kể cả lô thử). Một qid có ở hai file là lỗi."""
    out = {}
    for path in sorted(Path(requery_dir).rglob("*.teacher.jsonl")):
        for r in read_jsonl(path):
            if r["qid"] in out:
                raise SystemExit(f"qid {r['qid']} có ở nhiều file teacher (lần nữa ở {path})")
            out[r["qid"]] = r
    return out


def load_chunks(chunk_dir: Path, group: str) -> list[dict]:
    path = Path(chunk_dir) / group / "chunks.jsonl"
    if not path.exists():
        raise SystemExit(f"không thấy chunk của nhóm {group}: {path} (chỉ đường dẫn bằng --data-dir)")
    return read_jsonl(path)


def split_of(doc_id: str) -> str:
    h = _hash(doc_id) % 1000
    if DEV_RANGE[0] <= h < DEV_RANGE[1]:
        return "dev"
    if TEST_RANGE[0] <= h < TEST_RANGE[1]:
        return "test"
    return "train"


# ---------- lọc trùng ----------

def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def jaccard(a: str, b: str) -> float:
    x, y = set(a.split()), set(b.split())
    return len(x & y) / len(x | y) if x | y else 1.0


def dedupe(rows: list[dict], near_dup: float = NEAR_DUP) -> tuple[list[dict], int, int]:
    """Gộp câu giống hệt (cùng ngôn ngữ) và bỏ câu gần trùng cùng tập positive. Trả về (rows, số gộp, số gần trùng)."""
    merged, by_text = [], {}
    for r in rows:
        key = (r["lang"], normalize(r["query"]))
        if key in by_text:
            keep = by_text[key]
            keep["pos_ids"] += [p for p in r["pos_ids"] if p not in keep["pos_ids"]]
            keep["merged_qids"].append(r["qid"])
            continue
        r = r | {"pos_ids": list(r["pos_ids"]), "merged_qids": []}
        by_text[key] = r
        merged.append(r)
    n_exact = len(rows) - len(merged)

    out, kept_by_pos = [], {}
    for r in merged:
        key = (r["lang"], frozenset(r["pos_ids"]))
        norm = normalize(r["query"])
        bucket = kept_by_pos.setdefault(key, [])
        if any(jaccard(norm, k) >= near_dup for k in bucket):
            continue
        bucket.append(norm)
        out.append(r)
    return out, n_exact, len(merged) - len(out)


# ---------- build ----------

def build_group(group: str, src_dir: Path, chunk_dir: Path, teacher: dict[str, dict], out_dir: Path,
                out_of_kb: str = "train", near_dup: float = NEAR_DUP) -> dict:
    chunks = load_chunks(chunk_dir, group)
    by_id = {c["id"]: c for c in chunks}
    originals = [q for f in QUERY_FILES for q in read_jsonl(Path(src_dir) / group / f)]
    stats = {"original": len(originals), "no_teacher": 0, "safety": 0, "scope_dropped": 0, "missing_positive": 0,
             "mixed_lang_positive": 0}

    rows = []
    for q in originals:
        t = teacher.get(q["qid"])
        if t is None:
            stats["no_teacher"] += 1
            continue
        if t["safety"] != "none":
            stats["safety"] += 1
            continue
        if t["scope"] in DROP_SCOPES:
            stats["scope_dropped"] += 1
            continue
        pos = [p for p in q["pos_ids"] if p in by_id]
        if not pos:
            stats["missing_positive"] += 1
            continue
        lang = by_id[pos[0]]["lang"]
        same = [p for p in pos if by_id[p]["lang"] == lang]
        stats["mixed_lang_positive"] += len(same) < len(pos)
        rows.append({"qid": q["qid"], "query": t[QUERY_FIELD[lang]], "lang": lang, "pos_ids": same,
                     "scope": t["scope"], "method": q.get("method"), "style": q.get("style"),
                     "original_query": q["query"], "group": group})
    stats["paired"] = len(rows)
    stats["paired_by_lang"] = {lang: sum(r["lang"] == lang for r in rows) for lang in QUERY_FIELD}

    # Chia theo doc_id TRƯỚC khi gộp câu trùng để KHÔNG bao giờ gộp pos_ids xuyên qua các tập train/dev/test
    # (sửa lỗi rò rỉ 22/1.671 câu test trước đây do dedupe() chạy trước khi tách doc_id).
    order = {s: i for i, s in enumerate(SPLITS)}
    raw_splits = {s: [] for s in SPLITS}
    stats["mixed_split"] = stats["out_of_kb_dropped"] = 0
    for r in rows:
        pos_by_side: dict[str, list[str]] = {}
        for p in r["pos_ids"]:
            pos_by_side.setdefault(split_of(by_id[p]["doc_id"]), []).append(p)
        side = max(pos_by_side, key=order.get)
        if len(pos_by_side) > 1:
            stats["mixed_split"] += 1
        # Chỉ giữ pos_ids thuộc đúng tập `side` -> 0% chồng lấn doc_id giữa train / dev / test
        r = r | {"pos_ids": pos_by_side[side]}
        if r["scope"] == "dental_out_of_kb" and (out_of_kb == "none" or (out_of_kb == "train" and side != "train")):
            stats["out_of_kb_dropped"] += 1
            continue
        raw_splits[side].append(r)

    # Khử trùng nội bộ trong từng tập, sau đó loại câu trùng văn bản xuyên tập theo ưu tiên test > dev > train
    stats["exact_dup_merged"] = 0
    stats["near_dup_dropped"] = 0
    stats["cross_split_dup_dropped"] = 0
    splits = {s: [] for s in SPLITS}
    seen_cross: set[tuple[str, str]] = set()
    for s in ("test", "dev", "train"):
        deduped, n_exact, n_near = dedupe(raw_splits[s], near_dup)
        stats["exact_dup_merged"] += n_exact
        stats["near_dup_dropped"] += n_near
        kept = []
        for r in deduped:
            key = (r["lang"], normalize(r["query"]))
            if key in seen_cross:
                stats["cross_split_dup_dropped"] += 1
                continue
            seen_cross.add(key)
            kept.append(r)
        splits[s] = kept

    gdir = Path(out_dir) / group
    for s, items in splits.items():
        write_jsonl(gdir / f"queries_{s}.jsonl", items)
    stats["splits"] = {s: {"queries": len(items), **{lang: sum(r["lang"] == lang for r in items) for lang in QUERY_FIELD},
                           "docs": len({by_id[p]["doc_id"] for r in items for p in r["pos_ids"]})}
                       for s, items in splits.items()}
    report = {"group": group, "created_at": _now(), "corpus_version": corpus_version(chunks),
              "params": {"out_of_kb": out_of_kb, "near_dup": near_dup, "dev_range": DEV_RANGE,
                         "test_range": TEST_RANGE}, **stats}
    (gdir / "build.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    sp = report["splits"]
    print(f"build [{group}]: {stats['original']} câu gốc -> ghép {stats['paired']} "
          f"(vi {stats['paired_by_lang']['vi']}, en {stats['paired_by_lang']['en']}), bỏ an toàn {stats['safety']}, "
          f"bỏ phạm vi {stats['scope_dropped']}, gộp trùng {stats['exact_dup_merged']}, gần trùng "
          f"{stats['near_dup_dropped']}, out_of_kb ngoài train {stats['out_of_kb_dropped']}")
    print("  " + ", ".join(f"{s} {v['queries']} (vi {v['vi']}, en {v['en']}, {v['docs']} bài)" for s, v in sp.items()))
    if stats["no_teacher"]:
        print(f"  ! {stats['no_teacher']} câu chưa có nhãn teacher")
    return report


# ---------- mine ----------

def mine_group(group: str, chunk_dir: Path, out_dir: Path, chunk_store: VectorStore, query_store: VectorStore,
               embedder, args) -> dict:
    chunks = load_chunks(chunk_dir, group)
    gdir = Path(out_dir) / group
    split_rows = {s: read_jsonl(gdir / f"queries_{s}.jsonl") for s in SPLITS}
    if not split_rows["train"]:
        raise SystemExit(f"mine [{group}]: chưa có {gdir / 'queries_train.jsonl'} (chạy build trước)")
    texts = [embed_text(c) for c in chunks]

    print(f"mine [{group}]: {len(chunks)} chunk, " + ", ".join(f"{s} {len(r)}" for s, r in split_rows.items()))
    encode_items(chunk_store, [(c["id"], t) for c, t in zip(chunks, texts)], embedder, args.batch, "chunk")
    all_q = dict.fromkeys(r["query"] for rows in split_rows.values() for r in rows)
    encode_items(query_store, [(text_hash(t), t) for t in all_q], embedder, args.batch, "câu hỏi")

    train, no_neg, no_pos = [], 0, 0
    ranks = {s: {lang: [] for lang in QUERY_FIELD} for s in SPLITS}
    for lang in QUERY_FIELD:
        rows_l = [i for i, c in enumerate(chunks) if c["lang"] == lang]
        sub = [chunks[i] for i in rows_l]
        sub_texts = [texts[i] for i in rows_l]
        row_of = {c["id"]: i for i, c in enumerate(sub)}
        if not sub:
            continue
        C = chunk_store.matrix([c["id"] for c in sub])
        for side, rows in split_rows.items():
            items = [(r, [row_of[p] for p in r["pos_ids"] if p in row_of]) for r in rows if r["lang"] == lang]
            no_pos += sum(not pos for _, pos in items)
            items = [(r, pos) for r, pos in items if pos]
            for start in range(0, len(items), 512):
                block = items[start:start + 512]
                S = query_store.matrix([text_hash(r["query"]) for r, _ in block]) @ C.T
                for (r, pos), scores in zip(block, S):
                    pos_score = max(scores[p] for p in pos)
                    ranks[side][lang].append(int((scores > pos_score).sum()) + 1)
                    if side != "train":
                        continue
                    neg = pick_negatives(scores, pos, sub, sub_texts, args.top_k, args.num_neg, args.margin, 0)
                    if not neg:
                        no_neg += 1
                        continue
                    train.append({"query": r["query"], "pos": [sub_texts[p] for p in pos],
                                  "neg": [sub_texts[n] for n in neg],
                                  "pos_scores": [round(float(scores[p]), 4) for p in pos],
                                  "neg_scores": [round(float(scores[n]), 4) for n in neg],
                                  "qid": r["qid"], "lang": lang, "pos_ids": [sub[p]["id"] for p in pos],
                                  "neg_ids": [sub[n]["id"] for n in neg], "scope": r["scope"],
                                  "method": r["method"], "group": group})
    train.sort(key=lambda t: t["qid"])
    write_jsonl(gdir / "triplets_train.jsonl", train)

    base = {s: {lang: rank_metrics(r) for lang, r in by_lang.items() if r}
            | {"all": rank_metrics([x for r in by_lang.values() for x in r])} for s, by_lang in ranks.items()}
    report = {"model": args.model, "corpus_version": corpus_version(chunks), "created_at": _now(),
              "params": {"top_k": args.top_k, "num_neg": args.num_neg, "margin": args.margin,
                         "negatives": "same language only"},
              "chunks": {lang: sum(c["lang"] == lang for c in chunks) for lang in QUERY_FIELD},
              "train": len(train), "train_by_lang": {lang: sum(t["lang"] == lang for t in train) for lang in QUERY_FIELD},
              "dev": len(split_rows["dev"]), "test": len(split_rows["test"]), "dropped_no_negative": no_neg,
              "skipped_missing_positive": no_pos,
              "negatives_per_query": round(sum(len(t["neg"]) for t in train) / len(train), 2) if train else 0,
              "short_negatives": sum(len(t["neg"]) < args.num_neg for t in train),
              "base_model": base}
    (gdir / "mining.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  train {len(train)} (vi {report['train_by_lang']['vi']}, en {report['train_by_lang']['en']}), trung bình "
          f"{report['negatives_per_query']} negative, {report['short_negatives']} câu ít hơn {args.num_neg}")
    for side in SPLITS:
        m = base[side].get("all")
        if m:
            print(f"  {args.model} gốc trên {side} (kho cùng ngôn ngữ): hit@1 {m['hit@1']}, hit@10 {m['hit@10']}, "
                  f"mrr@10 {m['mrr@10']}")
    if no_neg:
        print(f"  ! {no_neg} câu không còn negative nào sau khi lọc (bỏ khỏi train)")
    if no_pos:
        print(f"  ! {no_pos} câu có positive không còn trong chunks.jsonl (bỏ qua)")
    return report


def status_group(group: str, out_dir: Path):
    gdir = Path(out_dir) / group
    counts = {f: len(read_jsonl(gdir / f)) for f in
              ("queries_train.jsonl", "queries_dev.jsonl", "queries_test.jsonl", "triplets_train.jsonl")}
    print(f"[{group}] " + ", ".join(f"{k.removesuffix('.jsonl')} {v}" for k, v in counts.items()))


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.embedding_lang_split")
    p.add_argument("--data-dir", default=str(CHUNK_DIR), help=f"thư mục chứa <nhóm>/chunks.jsonl (mặc định {CHUNK_DIR})")
    p.add_argument("--src-dir", default=str(SRC_DIR), help=f"thư mục câu hỏi gốc <nhóm>/queries_*.jsonl "
                                                           f"(mặc định {SRC_DIR})")
    p.add_argument("--out-dir", default=str(OUT_DIR), help=f"thư mục kết quả (mặc định {OUT_DIR})")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--group", required=True, choices=DISEASE_GROUPS + ["all"], help="nhóm bệnh (all: mọi nhóm)")

    b = sub.add_parser("build", help="ghép cặp theo ngôn ngữ, lọc trùng, tách train/dev/test theo bài")
    common(b)
    b.add_argument("--requery-dir", default=str(REQUERY_DIR), help=f"thư mục file *.teacher.jsonl "
                                                                   f"(mặc định {REQUERY_DIR})")
    b.add_argument("--out-of-kb", choices=["train", "all", "none"], default="train",
                   help="câu dental_out_of_kb: chỉ vào train (mặc định), vào mọi phía, hoặc bỏ")
    b.add_argument("--near-dup", type=float, default=NEAR_DUP, help=f"ngưỡng Jaccard gần trùng (mặc định {NEAR_DUP})")

    m = sub.add_parser("mine", help="mã hóa câu hỏi mới, đào negative cùng ngôn ngữ -> triplets_train.jsonl")
    common(m)
    m.add_argument("--model", default=MODEL, help=f"mô hình embedding trong Ollama (mặc định {MODEL})")
    m.add_argument("--emb-dir", help="thư mục vector chunk (mặc định <src-dir>/emb/<mô hình>)")
    m.add_argument("--base-url", help=f"địa chỉ Ollama (mặc định: $OLLAMA_URL hoặc {OLLAMA_URL})")
    m.add_argument("--batch", type=int, default=32, help="số văn bản mỗi request (mặc định 32)")
    m.add_argument("--top-k", type=int, default=TOP_K, help=f"chỉ xét top K chunk (mặc định {TOP_K})")
    m.add_argument("--num-neg", type=int, default=NUM_NEG, help=f"số negative mỗi câu hỏi (mặc định {NUM_NEG})")
    m.add_argument("--margin", type=float, default=MARGIN, help=f"bỏ chunk có điểm > margin × điểm positive "
                                                                f"(mặc định {MARGIN})")
    common(sub.add_parser("status", help="số câu hỏi từng phía và số triplet"))

    args = p.parse_args()
    groups = DISEASE_GROUPS if args.group == "all" else [args.group]
    out_dir = Path(args.out_dir)
    if args.cmd == "build":
        teacher = load_teacher(Path(args.requery_dir))
        print(f"teacher: {len(teacher)} câu từ {args.requery_dir}")
        for g in groups:
            build_group(g, Path(args.src_dir), Path(args.data_dir), teacher, out_dir, args.out_of_kb, args.near_dup)
    elif args.cmd == "mine":
        emb = Path(args.emb_dir) if args.emb_dir else Path(args.src_dir) / "emb" / _slug(args.model)
        chunk_store = VectorStore(emb, "chunks")
        query_store = VectorStore(out_dir / "emb" / _slug(args.model), "queries")
        embedder = OllamaEmbedder(args.model, args.base_url)
        for g in groups:
            mine_group(g, Path(args.data_dir), out_dir, chunk_store, query_store, embedder, args)
    else:
        for g in groups:
            status_group(g, out_dir)


if __name__ == "__main__":
    main()
