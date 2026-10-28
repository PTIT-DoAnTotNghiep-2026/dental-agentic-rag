"""Đào hard negative: lưu vector chạy tiếp được, lọc negative giả (cùng bài, trùng văn bản, điểm sát positive), ưu tiên
cùng ngôn ngữ, tách dev theo bài. Chạy offline, Ollama được thay bằng embedder giả."""
from types import SimpleNamespace

import numpy as np
import pytest

from dental_data.finetune import negatives, queries
from dental_data.storage import read_jsonl, write_jsonl


def chunk(id, lang="vi", doc=None, text=None):
    return {"id": id, "doc_id": doc or id.split("#")[0], "lang": lang, "embed_text": text or f"văn bản {id}"}


class FakeEmbedder:
    """Vector cố định theo văn bản (hash), ghi lại số văn bản đã mã hóa."""

    def __init__(self, vectors=None):
        self.vectors, self.calls = vectors or {}, 0

    def embed(self, texts):
        self.calls += len(texts)
        return negatives.normalize([self.vectors.get(t, self._vec(t)) for t in texts])

    @staticmethod
    def _vec(t):
        """Câu hỏi "hỏi <id>?" nằm gần đoạn "văn bản <id>" (positive), như mô hình thật."""
        if t.startswith("hỏi "):
            return FakeEmbedder._vec(f"văn bản {t[4:-1]}") + 0.3 * FakeEmbedder._vec(t[4:])
        return np.random.default_rng(queries._hash(t)).normal(size=8)


def test_vector_store_resumes_and_reencodes_changed_text(tmp_path):
    store = negatives.VectorStore(tmp_path, "chunks")
    emb = FakeEmbedder()
    assert negatives.encode_items(store, [("a", "x"), ("b", "y")], emb, 1, "chunk") == 2

    store = negatives.VectorStore(tmp_path, "chunks")  # đọc lại từ đĩa
    assert negatives.encode_items(store, [("a", "x"), ("b", "y"), ("c", "z")], emb, 2, "chunk") == 1
    assert negatives.encode_items(store, [("a", "x đã sửa")], emb, 2, "chunk") == 1
    store = negatives.VectorStore(tmp_path, "chunks")
    assert store.ids == ["a", "b", "c"]
    np.testing.assert_allclose(store.matrix(["a"])[0], emb.embed(["x đã sửa"])[0], rtol=1e-6)
    assert emb.calls == 5


def test_vector_store_drops_rows_written_after_index(tmp_path):
    """Bị ngắt giữa lúc ghi .npy và .jsonl: .npy dài hơn, phần thừa bị bỏ và được mã hóa lại."""
    store = negatives.VectorStore(tmp_path, "q")
    negatives.encode_items(store, [("a", "x")], FakeEmbedder(), 4, "q")
    np.save(tmp_path / "q.npy", np.zeros((2, 8), np.float32))
    store = negatives.VectorStore(tmp_path, "q")
    assert len(store.vecs) == 1


def test_pick_negatives_filters_false_negatives_and_prefers_same_language():
    chunks = [chunk("pos#0", "en"), chunk("pos#1", "en"),          # 0 positive, 1 cùng bài
              chunk("dup#0", "en", text="văn bản pos#0"),           # 2 trùng văn bản positive
              chunk("near#0", "en"),                                # 3 điểm sát positive
              chunk("en1#0", "en"), chunk("en2#0", "en"),           # 4, 5
              chunk("vi1#0", "vi"), chunk("vi2#0", "vi")]           # 6, 7
    texts = [c["embed_text"] for c in chunks]
    scores = np.array([0.80, 0.79, 0.78, 0.77, 0.60, 0.50, 0.70, 0.65])
    neg = negatives.pick_negatives(scores, [0], chunks, texts, top_k=8, num_neg=3, margin=0.95, other_lang=1)
    assert neg == [6, 4, 5]  # 1 tiếng Việt (khác ngôn ngữ), còn lại tiếng Anh; xếp theo điểm
    neg = negatives.pick_negatives(scores, [0], chunks, texts, top_k=8, num_neg=4, margin=0.95, other_lang=0)
    assert neg == [6, 7, 4, 5]  # hết chunk cùng ngôn ngữ thì bù bằng ngôn ngữ kia
    # dup, near (trùng / sát positive) không được tính vào top_k: top 2 sau lọc điểm là vi1, vi2
    assert negatives.pick_negatives(scores, [0], chunks, texts, top_k=2, num_neg=4, other_lang=0) == [6, 7]


def test_pick_negatives_keeps_queries_with_low_ranked_positive():
    """Mô hình gốc xếp positive ở hạng 31: 30 chunk đứng đầu đều điểm cao hơn positive (có thể cũng là đáp án), nên
    negative được lấy ngay dưới positive thay vì không có."""
    chunks = [chunk("pos#0", "en")] + [chunk(f"top{i}#0", "en") for i in range(30)] + \
             [chunk(f"low{i}#0", "en") for i in range(10)]
    texts = [c["embed_text"] for c in chunks]
    scores = np.array([0.50] + [0.70 - i * 0.005 for i in range(30)] + [0.45 - i * 0.01 for i in range(10)])
    neg = negatives.pick_negatives(scores, [0], chunks, texts, top_k=20, num_neg=3, margin=0.95)
    assert neg == [31, 32, 33]


def test_rank_metrics():
    assert negatives.rank_metrics([1, 2, 11, 1]) == {"n": 4, "hit@1": 0.5, "hit@10": 0.75, "mrr@10": 0.625}


@pytest.fixture
def paths(tmp_path):
    chunks = [chunk(f"d{i}#0") for i in range(30)] + [chunk(f"e{i}#0", "en") for i in range(10)]
    write_jsonl(tmp_path / "data" / "sau-rang" / "chunks.jsonl", chunks)
    p = queries.Paths.resolve(str(tmp_path / "data"), str(tmp_path / "out"))
    qs = [{"qid": f"sau-rang-l{i:05d}", "query": f"hỏi {c['id']}?", "pos_ids": [c["id"]], "pos_id": c["id"],
           "lang_pair": f"vi-{c['lang']}", "method": "llm", "style": "patient"} for i, c in enumerate(chunks)]
    write_jsonl(p.group_dir("sau-rang") / "queries_llm.jsonl", qs)
    return p


def mine_args(**kw):
    base = dict(model="bge-m3", top_k=10, num_neg=4, margin=0.95, other_lang=1, dev_ratio=0.2)
    return SimpleNamespace(**base | kw)


def test_mine_requires_encode_first(paths):
    with pytest.raises(SystemExit, match="chạy `encode"):
        negatives.mine(paths, "sau-rang", negatives.open_stores(paths, "bge-m3"), mine_args())


def test_encode_then_mine_writes_train_and_dev(paths):
    stores = negatives.open_stores(paths, "bge-m3")
    negatives.encode(paths, "sau-rang", stores, FakeEmbedder())
    report = negatives.mine(paths, "sau-rang", stores, mine_args())

    gdir = paths.group_dir("sau-rang")
    train, dev = read_jsonl(gdir / "triplets_train.jsonl"), read_jsonl(gdir / "queries_dev.jsonl")
    assert len(train) + len(dev) == 40 and train and dev
    dev_docs = {q["pos_ids"][0].split("#")[0] for q in dev}
    assert all(negatives.is_dev(d, 0.2) for d in dev_docs)
    assert not dev_docs & {t["pos_ids"][0].split("#")[0] for t in train}
    for t in train:
        assert t["pos_ids"][0] not in t["neg_ids"] and 0 < len(t["neg"]) <= 4
        assert t["neg_scores"] == sorted(t["neg_scores"], reverse=True)
        assert max(t["neg_scores"]) <= 0.95 * t["pos_scores"][0] + 1e-4
    assert report["train"] == len(train) and report["base_model"]["dev"]["n"] == len(dev)

    # dữ liệu không đổi thì mine lại ra cùng kết quả, encode lại không gọi mô hình
    emb = FakeEmbedder()
    negatives.encode(paths, "sau-rang", negatives.open_stores(paths, "bge-m3"), emb)
    assert emb.calls == 0
    negatives.mine(paths, "sau-rang", negatives.open_stores(paths, "bge-m3"), mine_args())
    assert read_jsonl(gdir / "triplets_train.jsonl") == train
