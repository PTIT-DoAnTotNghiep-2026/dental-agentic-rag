# dental_rag được cài vào môi trường: pip install -e system
"""PgRetriever (kho trên PostgreSQL) phải trả đúng cùng danh sách đoạn như Retriever (kho trên bộ nhớ)."""

import numpy as np
import pytest

from conftest import FakeAssets, FakeEmbedder, make_doc
from dental_rag.kb_store import sync_knowledge
from dental_rag.pg_retriever import PgRetriever
from dental_rag.retriever import Retriever

WORDS_VI = "răng lợi sâu viêm chảy máu ê buốt hôi miệng chải kem đánh fluor nha sĩ khám đau sưng cao vôi".split()
WORDS_EN = "tooth gum decay caries bleeding sensitivity breath fluoride brush dentist plaque pain swelling".split()


def corpus() -> dict[str, list[dict]]:
    rng = np.random.default_rng(7)

    def text(words, n):
        return " ".join(rng.choice(words, size=n))

    shared = [make_doc(f"x#{i}", text(WORDS_VI, 12)) for i in range(10)]
    groups = {}
    for g in ("a", "b"):
        docs = [make_doc(f"{g}#{i}", text(WORDS_VI, int(rng.integers(5, 25)))) for i in range(70)]
        docs += [make_doc(f"{g}-en#{i}", text(WORDS_EN, int(rng.integers(5, 25))), lang="en") for i in range(60)]
        # cùng từ, khác dấu câu: BM25 bằng điểm tuyệt đối, vector khác nhau. Hai vector giống hệt nhau (văn bản trùng)
        # thì bản bộ nhớ xếp tùy ý (sắp xếp không ổn định), không tái tạo được; dữ liệu thật không có trường hợp này
        docs += [make_doc(f"{g}-dup#{i}", "răng sâu chải răng" + ".,;!"[i]) for i in range(4)]
        rng.shuffle(docs)
        groups[g] = docs[:60] + shared + docs[60:]
    groups["c"] = [make_doc(f"c#{i}", text(WORDS_VI, 10)) for i in range(40)]  # nhóm chỉ có tiếng Việt
    return groups


QUERIES = [(" ".join(np.random.default_rng(i).choice(WORDS_VI, 4)), " ".join(np.random.default_rng(i).choice(WORDS_EN, 4)))
           for i in range(40)] + [("răng sâu chải răng", "tooth decay")]


@pytest.fixture
def both(pg_conn, tmp_path):
    assets = FakeAssets(tmp_path, corpus())
    mem = Retriever(assets, "cpu", embedder=FakeEmbedder)
    mem.prepare("cpu")
    sync_knowledge(pg_conn, assets, assets.groups, mem.model_for, lambda m: FakeEmbedder())
    pg = PgRetriever(assets, pg_conn, "cpu", embedder=FakeEmbedder)
    pg.prepare("cpu")
    return mem, pg


@pytest.mark.parametrize("groups", [["a"], ["b"], ["a", "b"], ["c"], ["a", "c"]])
def test_same_results_as_memory_retriever(both, groups):
    mem, pg = both
    for qv, qe in QUERIES:
        assert pg.search(groups, qv, qe, 8) == mem.search(groups, qv, qe, 8)


def test_same_results_at_candidate_depth(both):
    mem, pg = both
    for qv, qe in QUERIES:
        assert pg.search(["a"], qv, qe, 30) == mem.search(["a"], qv, qe, 30)


def test_dense_query_does_not_use_hnsw(both, pg_conn):
    _, pg = both
    with pg_conn.transaction():
        pg_conn.execute("SET LOCAL enable_indexscan = off")
        plan = "\n".join(r[0] for r in pg_conn.execute(
            "EXPLAIN " + PgRetriever.DENSE_SQL,
            {"q": "[" + ",".join(["0"] * 1023 + ["1"]) + "]", "group": "a", "lang": "vi", "model": "bge-m3-ft-a",
             "n": 120}).fetchall())
    assert "idx_ce_hnsw" not in plan and "idx_chunk_emb" not in plan


def test_unsynced_group_fails_loudly(pg_conn, tmp_path):
    assets = FakeAssets(tmp_path, {"hoi-mieng": [make_doc("h#1", "hôi miệng")]})
    with pytest.raises(RuntimeError, match="hoi-mieng"):
        PgRetriever(assets, pg_conn, "cpu", embedder=FakeEmbedder).prepare("cpu")


def test_reconnects_after_connection_loss(pg_conn, pg_dsn, tmp_path):
    from dental_rag.qa_store import connect
    assets = FakeAssets(tmp_path, corpus())
    mem = Retriever(assets, "cpu", embedder=FakeEmbedder)
    mem.prepare("cpu")
    sync_knowledge(pg_conn, assets, assets.groups, mem.model_for, lambda m: FakeEmbedder())
    pg = PgRetriever(assets, connect(pg_dsn), "cpu", embedder=FakeEmbedder, reconnect=lambda: connect(pg_dsn))
    pg.prepare("cpu")
    qv, qe = QUERIES[0]
    pg.conn.close()                                           # vd. PostgreSQL khởi động lại
    assert pg.search(["a"], qv, qe, 8) == mem.search(["a"], qv, qe, 8)
