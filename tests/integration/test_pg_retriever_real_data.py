# dental_rag được cài vào môi trường: pip install -e system
"""PgRetriever cho đúng cùng danh sách đoạn như Retriever trên kho thật của 5 nhóm bệnh.

Cần PostgreSQL (docker compose up -d postgres) và thư mục làm việc đã tải dữ liệu (mặc định benchmark_laptop_work, đổi
bằng KB_TEST_WORK_DIR). Không cần mô hình nhúng: vector câu hỏi = vector đoạn đúng (pos_ids) của câu cộng nhiễu Gauss
(sigma 0.02, seed 0), chuẩn hóa lại, nên điểm có phân bố gần thực tế.
"""

import json
import os
from pathlib import Path

import numpy as np
import pytest

from conftest import ROOT, FakeEmbedder
from dental_rag.assets import Assets
from dental_rag.config import CANDIDATES, DISEASE_GROUPS
from dental_rag.kb_store import sync_knowledge
from dental_rag.pg_retriever import PgRetriever
from dental_rag.retriever import Retriever

WORK = Path(os.getenv("KB_TEST_WORK_DIR") or ROOT / "benchmark_laptop_work")
SIGMA, SEED = 0.02, 0


def query_pairs(assets: Assets, group: str, model: str) -> tuple[list[tuple[str, str]], dict]:
    """(query_vi, query_en) ghép câu tiếng Việt thứ i với câu tiếng Anh thứ i (lặp vòng), và bảng văn bản -> vector."""
    rows = assets.queries(group, "queries_test.jsonl")
    folder = assets.downloaded_vectors(model)
    ids = [json.loads(line)["id"] for line in open(folder / "chunks.jsonl", encoding="utf-8")]
    mat, pos = np.load(folder / "chunks.npy"), {cid: i for i, cid in enumerate(ids)}
    rng, table = np.random.default_rng(SEED), {}
    for r in rows:
        v = mat[pos[r["pos_ids"][0]]] + rng.normal(0, SIGMA, mat.shape[1]).astype(np.float32)
        table.setdefault(r["query"], (v / np.linalg.norm(v)).astype(np.float32))
    vi = [r["query"] for r in rows if r["lang"] == "vi"]
    en = [r["query"] for r in rows if r["lang"] == "en"]
    return [(vi[i % len(vi)], en[i % len(en)]) for i in range(max(len(vi), len(en)))], table


@pytest.mark.skipif(not (WORK / "data" / "embedding").is_dir(), reason=f"chưa có dữ liệu ở {WORK}")
@pytest.mark.parametrize("group", DISEASE_GROUPS)
def test_real_group_identical(pg_conn, group):
    assets = Assets(WORK, None, None, "", "", groups=[group], need_orchestrator=False, need_base=False)
    mem = Retriever(assets, "cpu", embedder=FakeEmbedder)
    model = mem.model_for(group)
    assert model == f"bge-m3-ft-{group}"
    pairs, table = query_pairs(assets, group, model)
    FakeEmbedder.table = table
    try:
        mem.prepare("cpu")
        assert sync_knowledge(pg_conn, assets, [group], mem.model_for, lambda m: FakeEmbedder()) == {group: True}
        pg = PgRetriever(assets, pg_conn, "cpu", embedder=FakeEmbedder)
        pg.prepare("cpu")
        mismatches = [(qv, qe) for qv, qe in pairs
                      if pg.search([group], qv, qe, CANDIDATES) != mem.search([group], qv, qe, CANDIDATES)]
    finally:
        FakeEmbedder.table = {}
    assert len(pairs) > 100
    assert mismatches == []
