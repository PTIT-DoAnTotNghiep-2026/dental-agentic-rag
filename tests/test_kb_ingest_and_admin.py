"""Kiểm thử nạp đoạn Tool 2 vào trạng thái quarantined (KBIngestor) và các API quản trị KB / QA Cache."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dental_rag.kb_ingest import KBIngestor, build_ingested_record  # noqa: E402
from dental_rag.kb_store import backfill_missing_embeddings  # noqa: E402


class _FakeResult:
    def __init__(self, rows=None, rowcount=0):
        self._rows = rows or []
        self.rowcount = rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakeConn:
    def __init__(self):
        self.rows = {}
        self.hashes = set()
        self.queries = []

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        if "SELECT 1 FROM dental_clinic_knowledge WHERE chunk_id" in sql:
            cid, chash = params
            if cid in self.rows or chash in self.hashes:
                return _FakeResult([(1,)])
            return _FakeResult([])
        if "INSERT INTO dental_clinic_knowledge" in sql:
            cid = params[0]
            if cid in self.rows:
                return _FakeResult(rowcount=0)
            self.rows[cid] = params
            self.hashes.add(params[11])  # content_hash
            return _FakeResult(rowcount=1)
        return _FakeResult([])


def test_build_ingested_record_satisfies_provenance_and_hash_suffix():
    p = {
        "id": "medlineplus-https://medlineplus.gov/drysocket.html",
        "tool": "tool2",
        "src": "medlineplus",
        "title": "Dry Socket",
        "url": "https://medlineplus.gov/drysocket.html",
        "text": "Dry Socket\n" + ("Dry socket is a painful dental condition after tooth extraction. " * 4),
        "meta": {},
    }
    route = {"safety": "none", "scope": "dental_out_of_kb", "groups": ["sau-rang"], "query_en": "dry socket care"}
    rec = build_ingested_record(p, route, "sufficient")
    assert rec is not None
    assert len(rec["chunk_id"]) <= 255
    assert rec["chunk_id"].endswith("#" + rec["content_hash"][:8])
    assert rec["origin"] == "api_ingested"
    assert rec["status"] == "quarantined"
    assert rec["ext_id_type"] == "medlineplus_url" and rec["ext_id"]
    assert "license" in rec["metadata"]
    assert rec["topics"] == ["sau-rang"]
    assert rec["ingest_meta"]["api"] == "medlineplus"


def test_kb_ingestor_filters_non_tool2_non_sufficient_and_deduplicates():
    conn = _FakeConn()
    ing = KBIngestor(conn)
    route = {"safety": "none", "scope": "in_kb", "groups": ["viem-loi"], "query_en": "amoxicillin side effects"}
    passages = [
        {"id": "qd3108-01#001", "tool": "tool1", "src": "qd3108", "text": "Tool 1 passage " * 10},
        {"id": "openfda-abc#adverse_reactions", "tool": "tool2", "src": "openfda",
         "title": "AMOXICILLIN — Adverse reactions",
         "text": "AMOXICILLIN — Adverse reactions\n" + ("Diarrhea and skin rash are reported adverse reactions. " * 4),
         "meta": {"approval": "approved"}},
        {"id": "pubmed-short", "tool": "tool2", "src": "pubmed", "text": "Too short"},
    ]

    # verdict != sufficient -> không nạp
    r_part = ing.ingest_passages(passages, route, "partial")
    assert r_part["inserted"] == 0

    r1 = ing.ingest_passages(passages, route, "sufficient")
    assert r1["inserted"] == 1 and len(r1["chunk_ids"]) == 1

    # Chạy lại cùng đoạn -> bị khử trùng theo content_hash / chunk_id
    r2 = ing.ingest_passages(passages, route, "sufficient")
    assert r2["inserted"] == 0 and r2["skipped"] >= 1


def test_admin_kb_review_accepts_slash_and_hash_in_json_body_and_enforces_auth(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from web_app.backend.api import admin as admin_api
    from web_app.backend.core import auth as auth_core

    app = FastAPI()
    app.include_router(admin_api.router)

    # Chưa đăng nhập -> 401
    client = TestClient(app)
    assert client.get("/api/admin/kb/queue").status_code == 401

    # Người dùng thường -> 403
    monkeypatch.setattr(auth_core.repository, "session_user", lambda tok: {"id": 2, "username": "u", "role": "user"})
    client.cookies.set("session", "tok-user")
    assert client.get("/api/admin/kb/queue").status_code == 403

    # Admin -> 200
    monkeypatch.setattr(auth_core.repository, "session_user", lambda tok: {"id": 1, "username": "admin", "role": "admin"})
    client.cookies.set("session", "tok-admin")

    reviewed = []

    def fake_review(chunk_id, action, topics, retriever=None):
        reviewed.append((chunk_id, action, topics))
        return {"chunk_id": chunk_id, "status": "active" if action == "approve" else "retired",
                "topics": topics or ["sau-rang"], "embedded": False}

    monkeypatch.setattr(admin_api.repository, "admin_kb_review", fake_review)

    complex_id = "medlineplus-https://medlineplus.gov/drysocket.html#a1b2c3d4"
    res = client.post("/api/admin/kb/review", json={
        "chunk_id": complex_id,
        "action": "approve",
        "topics": ["sau-rang"],
    })
    assert res.status_code == 200, res.text
    assert res.json()["chunk_id"] == complex_id
    assert reviewed == [(complex_id, "approve", ["sau-rang"])]

    # Chủ đề không hợp lệ -> 422
    bad = client.post("/api/admin/kb/review", json={
        "chunk_id": complex_id,
        "action": "approve",
        "topics": ["nhom-khong-ton-tai"],
    })
    assert bad.status_code == 422


def test_admin_qa_cache_endpoints_and_reembed_mock_guard(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from web_app.backend.api import admin as admin_api
    from web_app.backend.core import auth as auth_core

    app = FastAPI()
    app.include_router(admin_api.router)
    monkeypatch.setattr(auth_core.repository, "session_user", lambda tok: {"id": 1, "username": "admin", "role": "admin"})
    client = TestClient(app)
    client.cookies.set("session", "tok-admin")

    monkeypatch.setattr(admin_api.repository, "admin_qa_cache_stats", lambda **kw: {
        "available": True,
        "entries_by_status": {"active": 3, "stale": 1, "retired": 0},
        "decisions": {"hit_exact": 5, "miss": 10},
        "feedback_counts": {"correct": 2, "wrong_match": 0, "unlabeled": 13},
        "logs": [],
        "total_logs": 0,
        "entries": [],
    })
    monkeypatch.setattr(admin_api.repository, "admin_qa_log_feedback", lambda log_id, fb: {"id": log_id, "feedback": fb})
    monkeypatch.setattr(admin_api.repository, "admin_qa_entry_status", lambda eid, st: {"id": eid, "status": st})
    monkeypatch.setattr(admin_api.repository, "expire_qa_entries", lambda: 2)
    monkeypatch.setattr(admin_api.pipeline_manager, "retriever", None)

    assert client.get("/api/admin/qa-cache/stats").json()["entries_by_status"]["active"] == 3
    assert client.post("/api/admin/qa-cache/logs/7/feedback", json={"feedback": "correct"}).json() == {
        "id": 7, "feedback": "correct",
    }
    assert client.post("/api/admin/qa-cache/entries/4/status", json={"status": "stale"}).json() == {
        "id": 4, "status": "stale",
    }
    assert client.post("/api/admin/qa-cache/expire").json() == {"expired": 2}
    # Không có retriever thật (mock mode) -> 503 khi bấm nhúng lại
    assert client.post("/api/admin/kb/reembed").status_code == 503


def test_backfill_missing_embeddings_encodes_and_links_group_chunks():
    import numpy as np

    class _Tx:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    class _BackfillConn:
        def __init__(self):
            self.upserted_emb = []
            self.linked_group = []

        def transaction(self):
            return _Tx()

        def execute(self, sql, params=None):
            if "FROM v_chunks_missing_embedding" in sql:
                return _FakeResult([
                    ("api-1#abcd1234", "bge-m3-ft-sau-rang", "sau-rang", "Dry socket text"),
                ])
            if "INSERT INTO chunk_embeddings" in sql:
                self.upserted_emb.append((params[0], params[1]))
                return _FakeResult(rowcount=1)
            if "INSERT INTO kb_group_chunks" in sql:
                self.linked_group.append((params[0], params[1]))
                return _FakeResult(rowcount=1)
            return _FakeResult([])

    class _Emb:
        def embed(self, texts):
            return np.ones((len(texts), 4), dtype=np.float32)

    conn = _BackfillConn()
    res = backfill_missing_embeddings(conn, lambda model: _Emb())
    assert res == {"embedded": 1, "topics": ["sau-rang"]}
    assert conn.upserted_emb == [("api-1#abcd1234", "bge-m3-ft-sau-rang")]
    assert conn.linked_group == [("sau-rang", "api-1#abcd1234")]


def test_backfill_missing_embeddings_handles_dict_row_connections():
    import numpy as np

    class _Tx:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    class _DictRowConn:
        def __init__(self):
            self.upserted_emb = []
            self.linked_group = []

        def transaction(self):
            return _Tx()

        def execute(self, sql, params=None):
            if "FROM v_chunks_missing_embedding" in sql:
                return _FakeResult([{
                    "chunk_id": "api-dict#11223344",
                    "model": "bge-m3-ft-viem-loi",
                    "topic": "viem-loi",
                    "embed_text": "Dict row chunk text",
                }])
            if "INSERT INTO chunk_embeddings" in sql:
                self.upserted_emb.append((params[0], params[1]))
                return _FakeResult(rowcount=1)
            if "INSERT INTO kb_group_chunks" in sql:
                self.linked_group.append((params[0], params[1]))
                return _FakeResult(rowcount=1)
            return _FakeResult([])

    seen_models = []

    class _Emb:
        def embed(self, texts):
            return np.ones((len(texts), 4), dtype=np.float32)

    conn = _DictRowConn()
    res = backfill_missing_embeddings(conn, lambda model: (seen_models.append(model), _Emb())[1])
    assert seen_models == ["bge-m3-ft-viem-loi"]
    assert res == {"embedded": 1, "topics": ["viem-loi"]}
    assert conn.upserted_emb == [("api-dict#11223344", "bge-m3-ft-viem-loi")]
    assert conn.linked_group == [("viem-loi", "api-dict#11223344")]


def test_admin_kb_review_and_reembed_serialize_on_pipeline_worker(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from web_app.backend.api import admin as admin_api
    from web_app.backend.core import auth as auth_core, jobs

    app = FastAPI()
    app.include_router(admin_api.router)
    monkeypatch.setattr(auth_core.repository, "session_user", lambda tok: {"id": 1, "username": "admin", "role": "admin"})
    client = TestClient(app)
    client.cookies.set("session", "tok-admin")

    worker_calls = []

    def fake_run_on_worker(fn, *args, **kwargs):
        worker_calls.append(fn.__name__)
        return fn(*args, **kwargs)

    monkeypatch.setattr(jobs, "run_on_worker", fake_run_on_worker)
    monkeypatch.setattr(admin_api.repository, "admin_kb_review",
                        lambda cid, act, topics, retriever=None: {"chunk_id": cid, "status": "active", "topics": topics, "embedded": True})

    class _FakeRetriever:
        def __init__(self):
            self.used_models = []

        def _embedder(self, model):
            self.used_models.append(model)
            return object()

    fake_ret = _FakeRetriever()
    monkeypatch.setattr(admin_api.pipeline_manager, "retriever", fake_ret)
    monkeypatch.setattr(admin_api.pipeline_manager, "assets", object())
    monkeypatch.setattr(admin_api.repository, "admin_kb_reembed",
                        lambda ret, factory: (factory("bge-m3-ft-sau-rang"), {"embedded": 1, "topics": ["sau-rang"]})[1])

    r1 = client.post("/api/admin/kb/review", json={"chunk_id": "a#1", "action": "approve", "topics": ["sau-rang"]})
    r2 = client.post("/api/admin/kb/reembed")
    assert r1.status_code == 200 and r2.status_code == 200
    assert len(worker_calls) == 2
    assert fake_ret.used_models == ["bge-m3-ft-sau-rang"]


def test_sync_group_preserves_approved_api_ingested_chunks():
    import inspect
    from dental_rag import kb_store

    src = inspect.getsource(kb_store.sync_group)
    # Không xóa hàng loạt api_ingested khỏi kb_group_chunks khi đồng bộ lại kho curated
    assert "origin = 'curated'" in src and "DELETE FROM kb_group_chunks" in src
    assert "DELETE FROM kb_group_chunks WHERE topic = %s RETURNING chunk_id" not in src

