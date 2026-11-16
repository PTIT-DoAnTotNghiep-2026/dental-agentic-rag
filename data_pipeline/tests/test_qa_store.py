"""
Unit tests for safe structured attribute Q&A store (attrs-v1).
Verifies:
- Text normalization & SHA-256 hashing
- Strict dosage detection (bypass) vs symptom duration / age (guards)
- Clinical & demographic guard token extraction
- Vietnamese intent classification with colloquial patterns & disambiguation
- Diacritics and PII bypass logic
- Store operational modes and lookup flows (psycopg3 execute mock)
"""
from __future__ import annotations

import pytest
import sys
from pathlib import Path
from unittest.mock import MagicMock

# Ensure system package is importable
SYSTEM_DIR = Path(__file__).resolve().parents[2] / "system"
if str(SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(SYSTEM_DIR))

from dental_rag.qa_store import (
    normalize_question,
    question_hash,
    has_strict_dosage,
    numeric_guards,
    guard_tokens,
    extract_intent,
    lacks_diacritics,
    PII_RE,
    ATTR_VERSION,
    QAStore,
)


def test_normalize_question():
    raw = "  Răng  Ê Buốt ,  khi Uống Nước Lạnh ?! "
    norm = normalize_question(raw)
    assert norm == "răng ê buốt khi uống nước lạnh"
    h = question_hash(norm)
    assert len(h) == 64  # sha256 hex string
    # Idempotent
    assert normalize_question(norm) == norm
    assert question_hash(norm) == h


def test_has_strict_dosage():
    # Strict dosage patterns -> True
    assert has_strict_dosage("uống amoxicillin 500mg 2 viên một ngày được không")
    assert has_strict_dosage("uống hai viên giảm đau mỗi ngày")
    assert has_strict_dosage("liều dùng paracetamol là bao nhiêu")
    assert has_strict_dosage("cách dùng và liều lượng thuốc augmentin")
    assert has_strict_dosage("uống 1 gói efferalgan")
    assert has_strict_dosage("tiêm 5 ml thuốc tê")

    # Duration and age -> False (NOT strict dosage)
    assert not has_strict_dosage("răng đau 3 ngày chưa hết thì sao")
    assert not has_strict_dosage("bị sưng nướu 2 tuần nay")
    assert not has_strict_dosage("trẻ em 5 tuổi bị sâu răng có trám được không")
    assert not has_strict_dosage("răng ê buốt khi uống nước lạnh thì nên làm gì")

    # "liệu" (whether / material / course) is not "liều" (dose)
    assert not has_strict_dosage("Liệu tôi có nên nhổ răng khôn không?")
    assert not has_strict_dosage("Vật liệu trám răng nào tốt nhất?")
    assert not has_strict_dosage("Liệu trình điều trị viêm lợi kéo dài bao lâu?")
    assert not has_strict_dosage("vat lieu tram rang nao tot nhat")
    assert not has_strict_dosage("lieu trinh dieu tri viem loi keo dai bao lau")
    # dose questions still detected, with or without diacritics
    assert has_strict_dosage("vật liệu này dùng liều bao nhiêu")
    assert has_strict_dosage("lieu dung paracetamol la bao nhieu")


def test_pii_bypass_does_not_log_question_text():
    mock_conn = MagicMock()
    store = QAStore(mock_conn, embed_fn=lambda t, g: None, pipeline_version="v1")
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}
    hit = store.lookup("số điện thoại của tôi là 0912345678, răng tôi bị ê buốt", route)
    assert hit["decision"] == "bypass"
    logged = [c.args[1] for c in mock_conn.execute.call_args_list if "qa_lookup_log" in c.args[0]]
    assert len(logged) == 1
    assert not any("0912345678" in str(v) for v in logged[0])


def test_numeric_guards():
    # Duration and age should be extracted as numeric guards
    guards1 = numeric_guards("răng đau 3 ngày chưa hết")
    assert "ngay-3" in guards1

    guards2 = numeric_guards("trẻ 5 tuổi bị sâu răng")
    assert "tuoi-5" in guards2

    guards3 = numeric_guards("bị sưng lợi 2 tuần nay")
    assert "tuan-2" in guards3

    guards4 = numeric_guards("răng ê buốt bình thường")
    assert len(guards4) == 0


def test_guard_tokens():
    # Pregnancy & maternal
    g1 = guard_tokens("bà bầu bị ê buốt khi uống nước lạnh")
    assert "mang-thai" in g1

    g2 = guard_tokens("phụ nữ đang cho con bú uống thuốc gì")
    assert "cho-con-bu" in g2

    # Pediatric & elderly
    g3 = guard_tokens("bé 3 tuổi bị sún răng")
    assert "tre-em" in g3
    assert "tuoi-3" in g3

    g4 = guard_tokens("người già 70 tuổi bị tụt lợi")
    assert "nguoi-cao-tuoi" in g4
    assert "tuoi-70" in g4

    # Systemic conditions
    g5 = guard_tokens("bệnh nhân tiểu đường và cao huyết áp nhổ răng")
    assert "tieu-duong" in g5
    assert "tim-mach" in g5

    # Severe acute symptoms
    g6 = guard_tokens("răng bị đau nhức dữ dội kèm sốt cao và sưng mủ")
    assert "trieu-chung-nang" in g6

    # Dental drugs
    g7 = guard_tokens("uống amoxicillin và paracetamol có đỡ đau răng không")
    assert "amoxicillin" in g7
    assert "paracetamol" in g7


def test_extract_intent():
    # xu_tri (home management / action)
    assert extract_intent("răng ê buốt khi uống nước lạnh thì nên làm gì") == "xu_tri"
    assert extract_intent("uống lạnh bị ê răng xử lý sao") == "xu_tri"
    assert extract_intent("chảy máu chân răng phải làm sao") == "xu_tri"
    assert extract_intent("làm thế nào để giảm đau răng tại nhà") == "xu_tri"

    # nguyen_nhan (causes)
    assert extract_intent("vì sao bị ê buốt răng khi uống lạnh") == "nguyen_nhan"
    assert extract_intent("tại sao răng tôi bị ố vàng") == "nguyen_nhan"
    assert extract_intent("nguyên nhân dẫn đến viêm tủy răng") == "nguyen_nhan"
    assert extract_intent("nguyên nhân viêm lợi là gì") == "nguyen_nhan"

    # dau_hieu (symptoms / signs)
    assert extract_intent("dấu hiệu nhận biết viêm lợi là gì") == "dau_hieu"
    assert extract_intent("triệu chứng sâu răng là gì") == "dau_hieu"
    assert extract_intent("ê buốt khi cắn") == "chua_phan_loai"
    assert extract_intent("đau buốt khi nhai thức ăn") == "chua_phan_loai"

    # phong_ngua (prevention)
    assert extract_intent("cách phòng ngừa sâu răng cho trẻ em") == "phong_ngua"
    assert extract_intent("làm sao để tránh bị hôi miệng") == "phong_ngua"

    # khi_nao_kham (when to visit doctor)
    assert extract_intent("khi nào cần đi khám răng khôn") == "khi_nao_kham"

    # dinh_nghia (pure definitions)
    assert extract_intent("viêm lợi là gì") == "dinh_nghia"
    assert extract_intent("thế nào là viêm quanh răng") == "dinh_nghia"

    # chua_phan_loai (unclassified / greeting)
    assert extract_intent("xin chào bác sĩ") == "chua_phan_loai"
    assert extract_intent("tôi muốn hỏi về răng") == "chua_phan_loai"


def test_lacks_diacritics():
    assert lacks_diacritics("rang e buot khi uong nuoc lanh")
    assert not lacks_diacritics("răng ê buốt khi uống nước lạnh")
    assert not lacks_diacritics("răng e buốt khi uong nước lạnh")


def test_pii_re():
    assert PII_RE.search("số điện thoại của tôi là 0912345678")
    assert PII_RE.search("email test@example.com cần tư vấn")
    assert not PII_RE.search("răng sâu độ 2 có trám được không")


def test_bypass_reason_and_applicable():
    embed_fn = MagicMock(return_value=([0.1] * 1024, "bge-m3"))
    store = QAStore(None, embed_fn=embed_fn, pipeline_version="v1")

    # Safety not none -> not applicable
    assert not store.applicable({"safety": "emergency", "scope": "in_kb"})
    assert not store.applicable({"safety": "prescription", "scope": "in_kb"})
    assert store.applicable({"safety": "none", "scope": "in_kb"})
    assert store.applicable({"safety": "none", "scope": "dental_out_of_kb"})
    assert not store.applicable({"safety": "none", "scope": "out_of_scope"})

    # Strict dosage -> bypass
    assert store.bypass_reason("uống amoxicillin 500mg ngày 2 viên được không") == "dosage"
    assert store.bypass_reason("uống 2 viên giảm đau") == "dosage"

    # PII -> bypass
    assert store.bypass_reason("liên hệ 0987654321 tư vấn giúp tôi") == "pii"

    # Safe valid query -> None
    assert store.bypass_reason("răng ê buốt khi uống nước lạnh thì nên làm gì") is None


def test_store_not_applicable():
    mock_conn = MagicMock()
    embed_fn = MagicMock(return_value=([0.1] * 1024, "bge-m3"))
    store = QAStore(mock_conn, embed_fn=embed_fn, pipeline_version="v1")
    hit = store.lookup("răng ê buốt khi uống nước lạnh", {"safety": "emergency", "scope": "in_kb"})
    assert hit["decision"] == "not_applicable"
    assert hit["reply"] is None
    # No DB query should be made
    assert mock_conn.execute.call_count == 0


def test_store_lookup_exact_hit():
    mock_conn = MagicMock()
    res_lookup = MagicMock()
    res_lookup.fetchone.return_value = (101, 202, "hit_exact", 1.0)
    res_entry = MagicMock()
    res_entry.fetchone.return_value = ("Bạn nên dùng kem đánh răng chuyên dụng...", ["dck-1"])
    mock_conn.execute.side_effect = [res_lookup, res_entry, MagicMock()]

    embed_fn = MagicMock(return_value=([0.1] * 1024, "bge-m3"))
    store = QAStore(mock_conn, embed_fn=embed_fn, pipeline_version="v1", threshold=0.90)
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}

    hit = store.lookup("răng ê buốt khi uống nước lạnh thì nên làm gì", route)
    assert hit is not None
    assert hit["decision"] == "hit_exact"
    assert hit["entry_id"] == 101
    assert hit["similarity"] == 1.0
    assert "kem đánh răng" in hit["reply"]


def test_store_lookup_semantic_hit():
    mock_conn = MagicMock()
    res_lookup = MagicMock()
    res_lookup.fetchone.return_value = (101, 202, "hit_semantic", 0.94)
    res_entry = MagicMock()
    res_entry.fetchone.return_value = ("Dùng kem đánh răng chống ê buốt...", ["dck-1"])
    res_matched = MagicMock()
    res_matched.fetchone.return_value = ("Răng bị buốt lạnh xử lý thế nào",)
    mock_conn.execute.side_effect = [res_lookup, res_entry, res_matched, MagicMock()]

    embed_fn = MagicMock(return_value=([0.1] * 1024, "bge-m3"))
    store = QAStore(mock_conn, embed_fn=embed_fn, pipeline_version="v1", threshold=0.90)
    route = {"safety": "none", "scope": "in_kb", "groups": ["e-buot"], "tools": ["tool1"]}

    hit = store.lookup("uống lạnh bị ê răng xử lý sao", route)
    assert hit["decision"] == "hit_semantic"
    assert hit["similarity"] == 0.94
    assert hit["entry_id"] == 101
    assert "kem đánh răng" in hit["reply"]
