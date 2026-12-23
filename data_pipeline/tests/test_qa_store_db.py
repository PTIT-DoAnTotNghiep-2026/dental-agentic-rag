"""
Integration tests for PostgreSQL pgvector Q&A store against live DB (dental_postgres on port 5433).
Verifies all 8 required edge cases and clinical safety guarantees:
1. bypass (dosage, PII) - neither lookup nor save
2. parse_error -> not_applicable
3. empty topics -> exact match only
4. unaccented text -> exact match only
5. mismatched pipeline_version or tools -> miss
6. expired entry -> miss, then allow re-saving
7. chunk not in DB -> rejected with chunk_not_linkable
8. trap pairs -> blocked by guards or intent (rejected_guard, rejected_intent)
"""
from __future__ import annotations

import os
import sys
import pytest
import psycopg
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
SYSTEM_DIR = ROOT_DIR / "system"
INIT_SQL = ROOT_DIR / "init.sql"
if str(SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(SYSTEM_DIR))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT_DIR / ".env")
except ImportError:
    pass

from dental_rag.qa_store import QAStore, ATTR_VERSION, ensure_schema, normalize_question


def _qa_test_dsn() -> str | None:
    """Dùng DB test cô lập (<POSTGRES_DB>_qa_test) hoặc TEST_QA_DATABASE_URL để không bao giờ TRUNCATE DB thật."""
    if os.getenv("TEST_QA_DATABASE_URL"):
        return os.environ["TEST_QA_DATABASE_URL"]
    user, pw = os.getenv("POSTGRES_USER", "postgres"), os.getenv("POSTGRES_PASSWORD", "postgres123")
    host, port = os.getenv("POSTGRES_HOST", "127.0.0.1"), os.getenv("POSTGRES_PORT", "5433")
    db = os.getenv("POSTGRES_DB", "dental_rag") + "_qa_test"
    try:
        with psycopg.connect(f"postgresql://{user}:{pw}@{host}:{port}/postgres", autocommit=True,
                             connect_timeout=5) as admin:
            if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,)).fetchone():
                admin.execute(f'CREATE DATABASE "{db}"')
    except Exception:
        return None
    return f"postgresql://{user}:{pw}@{host}:{port}/{db}"


@pytest.fixture(scope="module")
def db_conn():
    dsn = _qa_test_dsn()
    if dsn is None:
        pytest.skip("PostgreSQL test server not reachable (docker compose up -d postgres or TEST_QA_DATABASE_URL)")
    try:
        conn = psycopg.connect(dsn, autocommit=True, connect_timeout=5)
    except Exception as e:
        pytest.skip(f"PostgreSQL test DB not reachable at {dsn}: {e}")

    ensure_schema(conn, INIT_SQL)

    # Seed mock chunk for link tests
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO dental_clinic_knowledge (chunk_id, source, lang, title, text, embed_text, topics, status)
            VALUES ('dck-seed-1', 'curated', 'vi', 'Ê buốt', 'Cách xử lý ê buốt răng tại nhà', 'Cách xử lý ê buốt răng tại nhà', '{e-buot}', 'active'),
                   ('dck-seed-2', 'curated', 'vi', 'Sâu răng', 'Chăm sóc răng sâu', 'Chăm sóc răng sâu', '{sau-rang}', 'active'),
                   ('dck-seed-3', 'curated', 'vi', 'Viêm lợi', 'Viêm lợi và cách phòng ngừa', 'Viêm lợi và cách phòng ngừa', '{viem-loi}', 'active')
            ON CONFLICT (chunk_id) DO NOTHING;
            """
        )
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def clean_store(db_conn):
    """Clean qa_* tables before each test to guarantee complete isolation."""
    with db_conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE qa_entry_chunks, qa_questions, qa_entries, qa_lookup_log CASCADE;")
    yield


def dummy_embed_fn(text: str, topics: list[str]):
    # Deterministic 1024-d unit vector based on text length for testing
    import numpy as np
    vec = np.zeros(1024, dtype=np.float32)
    idx = hash(text) % 1024
    vec[idx] = 1.0
    return vec, "bge-m3"


def test_1_bypass_dosage_and_pii(db_conn):
    store = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1")
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}

    # Case A: Strict dosage inquiry
    q_dose = "uống amoxicillin 500mg 2 viên một ngày được không"
    hit_dose = store.lookup(q_dose, route)
    assert hit_dose["decision"] == "bypass"
    assert hit_dose["reply"] is None

    save_dose = store.save(
        q_dose, route, "Reply...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True}
    )
    assert not save_dose["saved"]
    assert "bypass" in save_dose["reason"]

    # Case B: PII (phone number)
    q_pii = "liên hệ số điện thoại 0912345678 để tư vấn giúp tôi"
    hit_pii = store.lookup(q_pii, route)
    assert hit_pii["decision"] == "bypass"

    save_pii = store.save(
        q_pii, route, "Reply...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True}
    )
    assert not save_pii["saved"]
    assert "bypass" in save_pii["reason"]

    # Assert nothing was stored in qa_questions
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM qa_questions;")
        assert cur.fetchone()[0] == 0


def test_2_parse_error_not_applicable(db_conn):
    store = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1")
    route_error = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"], "parse_error": True}

    hit = store.lookup("răng ê buốt khi uống nước lạnh thì nên làm gì", route_error)
    assert hit["decision"] == "not_applicable"
    assert hit["reply"] is None

    save_res = store.save(
        "răng ê buốt khi uống nước lạnh thì nên làm gì",
        route_error,
        "Reply...",
        [{"tool": "tool1", "id": "dck-seed-1"}],
        "sufficient",
        {"rule1": True},
    )
    assert not save_res["saved"]
    assert save_res["reason"] == "not_applicable"


def test_3_empty_topics_exact_only(db_conn):
    store = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1")
    route_med = {"safety": "none", "scope": "in_kb", "groups": [], "tools": ["tool2"]}

    # Save a medication question with empty topics
    q_raw = "paracetamol có công dụng gì"
    save_res = store.save(
        q_raw, route_med, "Thuốc hạ sốt giảm đau...", [{"tool": "tool2", "id": "med-1"}], "sufficient", {"rule1": True}
    )
    assert save_res["saved"]

    # Exact lookup -> hit_exact
    hit_exact = store.lookup(q_raw, route_med)
    assert hit_exact["decision"] == "hit_exact"
    assert hit_exact["reply"] == "Thuốc hạ sốt giảm đau..."

    # Rephrased query with empty topics -> empty_topics forces semantic off -> miss!
    hit_semantic = store.lookup("công dụng của paracetamol là gì", route_med)
    assert hit_semantic["decision"] in ("miss", "rejected_threshold", "no_embedding_model")
    assert hit_semantic["reply"] is None


def test_4_no_diacritics_exact_only(db_conn):
    store = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1")
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}

    # Save canonical accented question
    q_accent = "răng ê buốt khi uống nước lạnh thì nên làm gì"
    save_res = store.save(
        q_accent, route, "Dùng kem đánh răng chống ê buốt...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True}
    )
    assert save_res["saved"]

    # Lookup without diacritics -> no_diacritics forces semantic off -> miss!
    q_unaccent = "rang e buot khi uong nuoc lanh thi nen lam gi"
    hit = store.lookup(q_unaccent, route)
    assert hit["decision"] == "miss"
    assert hit["reply"] is None


def test_5_mismatch_pipeline_version_or_tools(db_conn):
    store_v1 = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1")
    route_tool1 = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}

    q = "răng ê buốt khi uống nước lạnh thì nên làm gì"
    save_res = store_v1.save(
        q, route_tool1, "Reply v1...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True}
    )
    assert save_res["saved"]

    # Mismatched pipeline_version -> miss
    store_v2 = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v2")
    hit_v2 = store_v2.lookup(q, route_tool1)
    assert hit_v2["decision"] == "miss"

    # Mismatched tools -> miss
    route_tool12 = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1", "tool2"]}
    hit_tools = store_v1.lookup(q, route_tool12)
    assert hit_tools["decision"] == "miss"

    # Exact matching version & tools -> hit_exact
    hit_ok = store_v1.lookup(q, route_tool1)
    assert hit_ok["decision"] == "hit_exact"


def test_5b_resave_after_version_or_route_change(db_conn):
    store_v1 = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1")
    store_v2 = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v2")
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}
    used = [{"tool": "tool1", "id": "dck-seed-1"}]
    q = "răng ê buốt khi uống nước lạnh thì nên làm gì"

    first = store_v1.save(q, route, "Reply v1...", used, "sufficient", {"rule1": True})
    assert first["saved"]
    # Same version and route -> a real duplicate
    assert store_v1.save(q, route, "Reply v1 again...", used, "sufficient", {"rule1": True})["reason"] == "duplicate"

    # New pipeline version: the v1 entry is invisible to lookup, so the new answer replaces it
    second = store_v2.save(q, route, "Reply v2...", used, "sufficient", {"rule1": True})
    assert second["saved"] and second["replaced_entry_id"] == first["entry_id"]
    assert store_v2.lookup(q, route)["reply"] == "Reply v2..."
    assert store_v1.lookup(q, route)["reply"] is None

    # Same version, ROUTE picks other tools this time -> replaced as well
    route12 = {**route, "tools": ["tool1", "tool2"]}
    third = store_v2.save(q, route12, "Reply v2 both tools...", used, "sufficient", {"rule1": True})
    assert third["saved"] and third["replaced_entry_id"] == second["entry_id"]
    assert store_v2.lookup(q, route12)["reply"] == "Reply v2 both tools..."


def test_5c_no_embedding_model_saved_exact_only(db_conn):
    store = QAStore(db_conn, embed_fn=lambda text, topics: None, pipeline_version="v1")
    route_med = {"safety": "none", "scope": "in_kb", "groups": [], "tools": ["tool2"]}
    q = "paracetamol có công dụng gì"

    assert store.save(q, route_med, "Thuốc hạ sốt giảm đau...", [{"tool": "tool2", "id": "med-1"}], "sufficient",
                      {"rule1": True})["saved"]
    assert store.lookup(q, route_med)["decision"] == "hit_exact"
    assert store.lookup("công dụng của paracetamol là gì", route_med)["reply"] is None


def test_6_expired_entry_and_resave(db_conn):
    store = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1")
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}

    q = "răng ê buốt khi uống nước lạnh thì nên làm gì"
    save_res = store.save(
        q, route, "Old reply...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True}
    )
    assert save_res["saved"]
    old_entry_id = save_res["entry_id"]

    # Force expiration in DB
    with db_conn.cursor() as cur:
        cur.execute("UPDATE qa_entries SET expires_at = now() - interval '1 hour' WHERE id = %s", (old_entry_id,))

    # Lookup should now miss (expired)
    hit_expired = store.lookup(q, route)
    assert hit_expired["decision"] == "miss"

    # Save again should succeed, updating stale entry and creating new active entry
    resave_res = store.save(
        q, route, "New updated reply...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True}
    )
    assert resave_res["saved"]
    assert resave_res["entry_id"] != old_entry_id

    # Lookup now hits the new active entry
    hit_new = store.lookup(q, route)
    assert hit_new["decision"] == "hit_exact"
    assert hit_new["reply"] == "New updated reply..."


def test_7_chunk_not_linkable(db_conn):
    store = QAStore(db_conn, embed_fn=dummy_embed_fn, pipeline_version="v1", require_chunk_link=True)
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}

    # Try saving with non-existent chunk in dental_clinic_knowledge
    q = "răng ê buốt khi uống nước lạnh thì nên làm gì"
    bad_save = store.save(
        q, route, "Reply...", [{"tool": "tool1", "id": "non-existent-chunk-999"}], "sufficient", {"rule1": True}
    )
    assert not bad_save["saved"]
    assert bad_save["reason"] == "chunk_not_linkable"

    # Save with existing chunk -> succeeds
    good_save = store.save(
        q, route, "Reply...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True}
    )
    assert good_save["saved"]


def test_8_trap_pairs_no_hit(db_conn):
    # Use identical vector for trap test to prove that guards and intent BLOCK false positives
    # even when cosine similarity is 1.0!
    import numpy as np
    shared_vec = np.ones(1024, dtype=np.float32) / np.sqrt(1024)

    def mock_identical_embed(text: str, topics: list[str]):
        return shared_vec, "bge-m3"

    store = QAStore(db_conn, embed_fn=mock_identical_embed, pipeline_version="v1", threshold=0.90)

    # Trap 1: Age 5 vs Age 50
    route_sau_rang = {"safety": "none", "scope": "in_kb", "groups": ["sau-rang"], "tools": ["tool1"]}
    store.save("trẻ 5 tuổi bị sâu răng nên làm gì", route_sau_rang, "Chăm sóc trẻ...", [{"tool": "tool1", "id": "dck-seed-2"}], "sufficient", {"rule1": True})
    hit_trap1 = store.lookup("người già 50 tuổi bị sâu răng nên làm gì", route_sau_rang)
    assert hit_trap1["decision"] == "rejected_guard"
    assert hit_trap1["reply"] is None

    # Trap 2: Pregnant vs Not Pregnant
    route_ebuot = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}
    store.save("răng ê buốt khi uống nước lạnh thì nên làm gì", route_ebuot, "Dùng kem đánh răng...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True})
    hit_trap2 = store.lookup("bà bầu bị ê buốt khi uống nước lạnh thì nên làm gì", route_ebuot)
    assert hit_trap2["decision"] == "rejected_guard"
    assert hit_trap2["reply"] is None

    # Trap 3: Drug X vs Drug Y
    route_thuoc = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}
    store.save("uống amoxicillin có đỡ đau răng không", route_thuoc, "Amoxicillin là kháng sinh...", [{"tool": "tool1", "id": "dck-seed-1"}], "sufficient", {"rule1": True})
    hit_trap3 = store.lookup("uống paracetamol có đỡ đau răng không", route_thuoc)
    assert hit_trap3["decision"] == "rejected_guard"
    assert hit_trap3["reply"] is None

    # Trap 4: Cause (nguyen_nhan) vs Treatment (xu_tri)
    route_viem_loi = {"safety": "none", "scope": "in_kb", "groups": ["viem-loi"], "tools": ["tool1"]}
    store.save("nguyên nhân viêm lợi là gì", route_viem_loi, "Nguyên nhân do mảng bám vi khuẩn...", [{"tool": "tool1", "id": "dck-seed-3"}], "sufficient", {"rule1": True})
    hit_trap4 = store.lookup("viêm lợi thì phải làm sao", route_viem_loi)
    assert hit_trap4["decision"] == "rejected_intent"
    assert hit_trap4["reply"] is None
