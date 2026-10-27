"""Fine-tune: dòng huấn luyện bốc negative mỗi epoch, đánh giá dev cùng định nghĩa với mine, vector đầu ra nạp được bằng
load_db, gói dữ liệu cho máy có GPU. Không cần GPU / sentence-transformers."""
import zipfile

import numpy as np

from dental_data.finetune import load_db, negatives, queries, train
from dental_data.storage import write_jsonl


def triplet(i, n_neg=15):
    return {"query": f"q{i}", "pos": [f"p{i}a", f"p{i}b"], "neg": [f"n{i}-{k}" for k in range(n_neg)]}


def test_make_rows_resamples_negatives_each_epoch():
    rows = train.make_rows([triplet(0), triplet(1, n_neg=3)], num_neg=7, epochs=2, seed=1)
    assert len(rows) == 4
    assert all(list(r) == ["anchor", "positive"] + [f"negative_{k}" for k in range(1, 8)] for r in rows)
    first, again = rows[0], rows[2]
    assert first["anchor"] == again["anchor"] == "q0" and first["positive"] in ("p0a", "p0b")
    neg = lambda r: [r[f"negative_{k}"] for k in range(1, 8)]
    assert len(set(neg(first))) == 7 and neg(first) != neg(again)
    assert set(neg(rows[1])) <= {"n1-0", "n1-1", "n1-2"}  # ít negative hơn num_neg: bốc lặp
    assert train.make_rows([triplet(0)], epochs=1, seed=1) == train.make_rows([triplet(0)], epochs=1, seed=1)


def test_dev_metrics_overall_and_by_lang_pair():
    chunks = [{"id": f"c{i}", "embed_text": f"t{i}"} for i in range(3)]
    vec = {"t0": [1, 0, 0], "t1": [0, 1, 0], "t2": [0, 0, 1], "a": [1, 0.1, 0], "b": [0.1, 1, 0.5], "c": [0, 1, 0.9]}

    def encode(texts, is_query):
        return negatives.normalize([vec[t] for t in texts])

    dev = [{"query": "a", "pos_ids": ["c0"], "lang_pair": "vi-vi"},   # hạng 1
           {"query": "b", "pos_ids": ["c2"], "lang_pair": "vi-en"},   # c1 cao hơn: hạng 2
           {"query": "c", "pos_ids": ["c1", "c2"], "lang_pair": "vi-en"},  # positive tốt nhất: hạng 1
           {"query": "a", "pos_ids": ["gone"], "lang_pair": "vi-vi"}]  # positive không còn: bỏ
    m = train.dev_metrics(encode, chunks, dev)
    assert m["all"] == negatives.rank_metrics([1, 2, 1])
    assert m["vi-vi"]["n"] == 1 and m["vi-en"] == negatives.rank_metrics([2, 1])


def test_save_vectors_loadable_by_load_db(tmp_path):
    def chunk(id, text):
        return {"id": id, "doc_id": id, "source": "x", "text": text, "embed_text": text, "lang": "vi"}
    chunks = [chunk("a#0", "một"), chunk("b#0", "hai")]
    write_jsonl(tmp_path / "data" / "sau-rang" / "chunks.jsonl", chunks)
    p = queries.Paths.resolve(str(tmp_path / "data"), str(tmp_path / "out"))
    train.save_vectors(p, train.ft_name("sau-rang"), chunks, np.eye(2, 4), {"base_model": "BAAI/bge-m3"})
    store = negatives.VectorStore(negatives.emb_dir(p, "bge-m3-ft-sau-rang"), "chunks")
    ok, missing, stale = load_db.embedding_rows(load_db.chunk_rows(p, ["sau-rang"]), store)
    assert [cid for cid, _ in ok] == ["a#0", "b#0"] and not missing and not stale
    assert store.vecs[0].dtype == np.float32


def test_pack(tmp_path):
    write_jsonl(tmp_path / "data" / "e-buot" / "chunks.jsonl", [{"id": "a#0"}])
    p = queries.Paths.resolve(str(tmp_path / "data"), str(tmp_path / "out"))
    write_jsonl(p.group_dir("e-buot") / "triplets_train.jsonl", [triplet(0)])
    write_jsonl(p.group_dir("e-buot") / "queries_dev.jsonl", [])
    z = zipfile.ZipFile(train.pack(p, ["e-buot"], tmp_path / "b.zip"))
    assert sorted(z.namelist()) == ["chunk_data/e-buot/chunks.jsonl", "finetune/e-buot/queries_dev.jsonl",
                                    "finetune/e-buot/triplets_train.jsonl"]
