# dental_rag được cài vào môi trường: pip install -e system
"""Kho tri thức của Tool 1 trên PostgreSQL: lược đồ mục 2.1, vector pgvector, đồng bộ từng nhóm bệnh."""

import json

import numpy as np

from conftest import INIT_SQL, FakeAssets, FakeEmbedder, make_doc, unit_vector
from dental_rag import qa_store
from dental_rag.kb_store import (ensure_kb_tables, kb_tables_sql, sync_group, sync_knowledge, vector_from_pg,
                                 vector_to_pg)

DOCS_A = [make_doc("a#1", "đoạn một của nhóm a"), make_doc("x#1", "đoạn dùng chung"),
          make_doc("a#2", "second passage of group a", lang="en")]
DOCS_B = [make_doc("b#1", "đoạn của nhóm b"), make_doc("x#1", "đoạn dùng chung")]
VECS_A = np.stack([unit_vector("m-a" + d["id"]) for d in DOCS_A])
VECS_B = np.stack([unit_vector("m-b" + d["id"]) for d in DOCS_B])


def member_ids(conn, group):
    rows = conn.execute("SELECT chunk_id FROM kb_group_chunks WHERE topic = %s ORDER BY position", (group,))
    return [r[0] for r in rows.fetchall()]


def topics_of(conn, cid):
    return conn.execute("SELECT topics FROM dental_clinic_knowledge WHERE chunk_id = %s", (cid,)).fetchone()[0]


def embed_text_of(conn, cid):
    return conn.execute("SELECT embed_text FROM dental_clinic_knowledge WHERE chunk_id = %s", (cid,)).fetchone()[0]


def stored_vector(conn, cid, model):
    s = conn.execute("SELECT embedding::text FROM chunk_embeddings WHERE chunk_id = %s AND model = %s",
                     (cid, model)).fetchone()[0]
    return vector_from_pg(s)


def test_vector_roundtrip_is_bit_exact():
    v = np.random.default_rng(0).standard_normal(1024).astype(np.float32)
    v /= np.linalg.norm(v)
    assert np.array_equal(vector_from_pg(vector_to_pg(v)), v)


def test_vector_roundtrip_through_pgvector_is_bit_exact(pg_conn):
    v = np.random.default_rng(1).standard_normal(1024).astype(np.float32)
    v /= np.linalg.norm(v)
    back = pg_conn.execute("SELECT %s::vector(1024)::text", (vector_to_pg(v),)).fetchone()[0]
    assert np.array_equal(vector_from_pg(back), v)


def test_kb_section_is_between_sections_2_and_3():
    sql = kb_tables_sql(INIT_SQL)
    assert "CREATE TABLE IF NOT EXISTS kb_group_chunks" in sql and "kb_sync_state" in sql
    assert "qa_entries" not in sql and "chunk_embeddings (" not in sql


def test_ensure_kb_tables_on_db_without_them(pg_conn):
    pg_conn.execute("DROP TABLE kb_group_chunks, kb_sync_state")
    ensure_kb_tables(pg_conn, INIT_SQL)
    ensure_kb_tables(pg_conn, INIT_SQL)
    for table in ("kb_group_chunks", "kb_sync_state"):
        assert pg_conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0] is not None


def test_sync_writes_membership_in_file_order(pg_conn):
    assert sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A) is True
    assert member_ids(pg_conn, "a") == [d["id"] for d in DOCS_A]


def test_shared_chunk_has_both_topics_and_one_vector_per_model(pg_conn):
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    sync_group(pg_conn, "b", "m-b", DOCS_B, VECS_B)
    assert sorted(topics_of(pg_conn, "x#1")) == ["a", "b"]
    assert np.array_equal(stored_vector(pg_conn, "x#1", "m-a"), VECS_A[1])
    assert np.array_equal(stored_vector(pg_conn, "x#1", "m-b"), VECS_B[1])


def test_second_sync_is_skipped(pg_conn):
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    assert sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A) is False


def test_resync_removes_dropped_chunk_and_updates_text(pg_conn):
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    new = [dict(DOCS_A[0], text="văn bản mới"), DOCS_A[1]]
    new_vecs = np.stack([unit_vector("new"), VECS_A[1]])
    assert sync_group(pg_conn, "a", "m-a", new, new_vecs) is True
    assert member_ids(pg_conn, "a") == ["a#1", "x#1"]
    assert topics_of(pg_conn, "a#2") == []
    assert embed_text_of(pg_conn, "a#1") == "văn bản mới"
    assert np.array_equal(stored_vector(pg_conn, "a#1", "m-a"), new_vecs[0])


def test_overwrites_rows_loaded_by_notebook(pg_conn, tmp_path):
    path = tmp_path / "chunks.jsonl"
    path.write_text("\n".join(json.dumps({"id": d["id"], "source": "test", "lang": d["lang"], "text": "gốc",
                                          "embed_text": "gốc", "topics": ["khac"]}) for d in DOCS_A),
                    encoding="utf-8")
    qa_store.load_chunks(pg_conn, [path])
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    assert topics_of(pg_conn, "a#1") == ["a"]
    assert embed_text_of(pg_conn, "a#1") == DOCS_A[0]["text"]


def test_sync_knowledge_encodes_only_when_needed(pg_conn, tmp_path):
    assets = FakeAssets(tmp_path, {"a": DOCS_A})
    calls = []

    def factory(model):
        calls.append(model)
        return FakeEmbedder()

    assert sync_knowledge(pg_conn, assets, ["a"], lambda g: "m-a", factory) == {"a": True}
    assert sync_knowledge(pg_conn, assets, ["a"], lambda g: "m-a", factory) == {"a": False}
    assert calls == ["m-a"]
    assert member_ids(pg_conn, "a") == [d["id"] for d in DOCS_A]


def test_qa_store_can_link_tool1_answers_after_sync(pg_conn):
    """Bước (7) của sơ đồ: câu trả lời dùng Tool 1 chỉ lưu được khi đoạn nguồn có trong dental_clinic_knowledge."""
    store = qa_store.QAStore(pg_conn, embed_fn=lambda text, topics: (unit_vector(text), "bge-m3"), pipeline_version="t")
    route = {"safety": "none", "scope": "in_kb", "groups": ["a"], "tools": ["tool1"], "query_vi": "q", "query_en": "q"}
    used = [{"tool": "tool1", "id": "a#1", "text": DOCS_A[0]["text"]}]

    def save(question):
        return store.save(question, route, "Câu trả lời.", used, "sufficient", {"rule": True})

    assert save("răng sâu thì phải làm sao") == {"saved": False, "reason": "chunk_not_linkable"}
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    assert save("răng sâu thì phải làm sao")["saved"] is True


def _saved_entry(conn, cid, question):
    store = qa_store.QAStore(conn, embed_fn=lambda text, topics: (unit_vector(text), "bge-m3"), pipeline_version="t")
    route = {"safety": "none", "scope": "in_kb", "groups": ["a"], "tools": ["tool1"], "query_vi": "q", "query_en": "q"}
    res = store.save(question, route, "Câu trả lời.", [{"tool": "tool1", "id": cid, "text": "x"}], "sufficient",
                     {"rule": True})
    assert res["saved"] is True
    return res["entry_id"]


def entry_status(conn, entry_id):
    return conn.execute("SELECT status FROM qa_entries WHERE id = %s", (entry_id,)).fetchone()[0]


def test_changed_chunk_text_marks_saved_answers_stale(pg_conn):
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    entry = _saved_entry(pg_conn, "a#1", "răng sâu thì phải làm sao")
    sync_group(pg_conn, "a", "m-a", [dict(DOCS_A[0], text="văn bản mới")] + DOCS_A[1:], VECS_A)
    assert entry_status(pg_conn, entry) == "stale"


def test_chunk_dropped_from_every_group_is_retired(pg_conn):
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    entry = _saved_entry(pg_conn, "a#2", "tooth decay what to do")
    sync_group(pg_conn, "a", "m-a", DOCS_A[:2], VECS_A[:2])
    assert pg_conn.execute("SELECT status FROM dental_clinic_knowledge WHERE chunk_id = 'a#2'").fetchone()[0] == "retired"
    assert entry_status(pg_conn, entry) == "stale"
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)          # đoạn quay lại nhóm: hiệu lực lại
    assert pg_conn.execute("SELECT status FROM dental_clinic_knowledge WHERE chunk_id = 'a#2'").fetchone()[0] == "active"


def test_unchanged_chunks_keep_saved_answers_active(pg_conn):
    sync_group(pg_conn, "a", "m-a", DOCS_A, VECS_A)
    entry = _saved_entry(pg_conn, "a#1", "răng sâu thì phải làm sao")
    extra = make_doc("a#9", "đoạn mới thêm")
    sync_group(pg_conn, "a", "m-a", DOCS_A + [extra], np.vstack([VECS_A, unit_vector("a#9")]))
    assert entry_status(pg_conn, entry) == "active"
