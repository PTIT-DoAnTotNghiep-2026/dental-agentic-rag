"""Kiểm thử nâng cấp Tool 1 v2: weighted RRF ngôn ngữ, trọng số uy tín nguồn, và PgRetriever status/invalidation."""

import numpy as np

from dental_rag.config import LANG_RRF_WEIGHTS, SOURCE_PRIORITY_WEIGHTS
from dental_rag.pg_retriever import PgRetriever
from dental_rag.retriever import Retriever
from dental_rag.search import rrf


class _FakeAssets:
    def __init__(self, docs_by_group):
        self.groups = list(docs_by_group)
        self._docs = docs_by_group

    def chunks(self, group):
        return self._docs[group]

    def embed_path(self, model):
        from pathlib import Path
        return Path(".")


class _DummyEmbedder:
    def __init__(self, path, device):
        self.path, self.device = path, device

    def embed(self, texts):
        out = []
        for _ in texts:
            v = np.zeros(4, dtype=np.float32)
            v[0] = 1.0
            out.append(v)
        return np.stack(out)


def test_rrf_backward_compatible_without_weights():
    fused = rrf([["a", "b"], ["b", "c"]])
    assert [doc_id for doc_id, _ in fused] == ["b", "a", "c"]


def test_rrf_applies_language_weights_and_source_boosts():
    # "vi-doc" xếp hạng 1 ở danh sách VI (weight 1.15), "en-doc" xếp hạng 1 ở danh sách EN (weight 1.0)
    fused = rrf([["vi-doc"], ["en-doc"]], weights=[LANG_RRF_WEIGHTS["vi"], LANG_RRF_WEIGHTS["en"]])
    assert fused[0][0] == "vi-doc"

    # Cùng hạng, nguồn chuẩn (qd3108 = 1.12) vượt báo phổ thông (suckhoedoisong = 0.95)
    boosted = rrf(
        [["blog-1"], ["moh-1"]],
        weights=[1.0, 1.0],
        source_boosts={"blog-1": SOURCE_PRIORITY_WEIGHTS["suckhoedoisong"], "moh-1": SOURCE_PRIORITY_WEIGHTS["qd3108"]},
    )
    assert boosted[0][0] == "moh-1"


def test_retriever_v2_scoring_prefers_authoritative_vi_and_supports_v1_opt_out():
    docs = [
        {"id": "en-blog", "doc_id": "d1", "title": "Caries", "lang": "en", "source": "europepmc", "url": None,
         "text": "tooth caries fluoride paste"},
        {"id": "vi-blog", "doc_id": "d2", "title": "Sâu răng", "lang": "vi", "source": "suckhoedoisong", "url": None,
         "text": "sâu răng dùng kem fluoride"},
        {"id": "vi-moh", "doc_id": "d3", "title": "QĐ 3108 Sâu răng", "lang": "vi", "source": "qd3108", "url": None,
         "text": "sâu răng dùng kem fluoride"},
    ]
    mat = np.array([[1, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]], dtype=np.float32)

    assets = _FakeAssets({"sau-rang": docs})
    ret_v2 = Retriever(assets, device="cpu", top_k=3, use_ft=False, embedder=_DummyEmbedder, use_v2_scoring=True)
    ret_v2._groups["sau-rang"] = {"docs": {d["id"]: d for d in docs}, "langs": {}, "model": "bge-m3"}
    from dental_rag.retriever import build_langs
    ret_v2._groups["sau-rang"]["langs"] = build_langs(docs, mat)

    hits_v2 = ret_v2.search(["sau-rang"], "sâu răng dùng kem fluoride", "tooth caries fluoride paste", k=3)
    assert hits_v2[0]["id"] == "vi-moh"

    ret_v1 = Retriever(assets, device="cpu", top_k=3, use_ft=False, embedder=_DummyEmbedder, use_v2_scoring=False)
    ret_v1._groups["sau-rang"] = {"docs": {d["id"]: d for d in docs}, "langs": build_langs(docs, mat), "model": "bge-m3"}
    hits_v1 = ret_v1.search(["sau-rang"], "sâu răng dùng kem fluoride", "tooth caries fluoride paste", k=3)
    assert len(hits_v1) == 3


def test_pg_retriever_filters_active_status_and_invalidates_group_cache():
    assert "k.status = 'active'" in PgRetriever.DOCS_SQL
    assert "k.status = 'active'" in PgRetriever.DENSE_SQL

    assets = _FakeAssets({"sau-rang": [], "viem-loi": []})
    ret = PgRetriever(assets, conn=None, device="cpu", use_ft=False, embedder=_DummyEmbedder)
    ret._groups["sau-rang"] = {"docs": {}, "langs": {}, "model": "bge-m3"}
    ret._groups["viem-loi"] = {"docs": {}, "langs": {}, "model": "bge-m3"}

    ret.invalidate_group("sau-rang")
    assert "sau-rang" not in ret._groups and "viem-loi" in ret._groups

    ret.invalidate_group()
    assert ret._groups == {}
