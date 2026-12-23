"""Kiểm thử nguồn tham khảo rút gọn cho người dùng (chống rò rỉ LEAK_MARKERS) và API đánh giá câu trả lời."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from web_app.backend.core.references import build_public_references  # noqa: E402
from web_app.backend.db import database  # noqa: E402

# Đồng bộ danh sách LEAK_MARKERS trong tests/test_web_api.py
LEAK_MARKERS = ("passage", "verdict", "query_vi", "query_en", "qd3108", "msd-hoi-mieng", "evidence", "europepmc",
                "outcome", "trace")


def test_build_public_references_hides_internal_markers_and_deduplicates():
    used = [
        {"n": 1, "id": "qd3108-hoi-mieng#004", "tool": "tool1", "group": "hoi-mieng", "lang": "vi", "src": "qd3108",
         "title": "Quyết định 3108/QĐ-BYT: Hôi miệng", "url": None, "text": "..."},
        {"n": 2, "id": "msd-hoi-mieng#002", "tool": "tool1", "group": "hoi-mieng", "lang": "vi", "src": "msd",
         "title": "Cẩm nang MSD: Hơi thở có mùi", "url": "https://www.msdmanuals.com/vi/demo", "text": "..."},
        # Trùng mục 2 -> phải được khử trùng lặp
        {"n": 3, "id": "msd-hoi-mieng#009", "tool": "tool1", "group": "hoi-mieng", "lang": "vi", "src": "msd",
         "title": "Cẩm nang MSD: Hơi thở có mùi", "url": "https://www.msdmanuals.com/vi/demo", "text": "..."},
        # Nguồn europepmc có URL chứa từ khóa nội bộ 'europepmc' -> phải lọc URL an toàn, giữ tên hiển thị sạch
        {"n": 4, "id": "pmid-31234567#a1b2", "tool": "tool2", "group": None, "lang": "en", "src": "europepmc",
         "title": "Morning halitosis review", "url": "https://europepmc.org/article/MED/31234567", "text": "..."},
        # Nguồn PubMed sạch
        {"n": 5, "id": "pubmed-31234567", "tool": "tool2", "group": None, "lang": "en", "src": "pubmed",
         "title": "Clinical Halitosis Review", "url": "https://pubmed.ncbi.nlm.nih.gov/31234567/", "text": "..."},
    ]
    refs = build_public_references(used, "sufficient")
    assert len(refs) == 4
    dumped = json.dumps(refs, ensure_ascii=False).lower()
    for m in LEAK_MARKERS:
        assert m not in dumped, f"rò rỉ marker {m!r} trong {dumped}"
    assert refs[0]["label"] == "Hướng dẫn Bộ Y tế"
    assert refs[1]["url"] == "https://www.msdmanuals.com/vi/demo"
    assert refs[2]["label"] == "Thư viện Y sinh quốc tế" and refs[2]["url"] is None
    assert refs[3]["url"] == "https://pubmed.ncbi.nlm.nih.gov/31234567/"


def test_build_public_references_empty_for_safety_and_non_answered_outcomes():
    used = [{"id": "qd3108-01#001", "src": "qd3108", "title": "Hôi miệng", "url": None}]
    for out in ("safety:emergency", "safety:prescription_request", "scope:non_dental", "insufficient", "no_passages", "error", None):
        assert build_public_references(used, out) == []
    assert len(build_public_references(used, "partial")) == 1
    assert len(build_public_references(used, "qa_store:hit_exact")) == 1


def test_init_sql_section_6_includes_chat_message_feedback():
    sql = database.app_tables_sql()
    assert "chat_message_feedback" in sql
    assert "chat_message_feedback" in database.APP_TABLES


def test_feedback_endpoints_enforce_ownership_and_validation(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from web_app.backend.api import conversations as conv_api
    from web_app.backend.core import auth as auth_core

    app = FastAPI()
    app.include_router(conv_api.router)
    monkeypatch.setattr(auth_core.repository, "session_user", lambda tok: {"id": 10, "username": "linh", "role": "user"})
    client = TestClient(app)
    client.cookies.set("session", "tok-linh")

    saved = {}

    def fake_upsert(message_id, user_id, rating, comment):
        if message_id != 55 or user_id != 10:
            return None
        saved[message_id] = {"message_id": message_id, "rating": rating, "comment": comment}
        return saved[message_id]

    def fake_delete(message_id, user_id):
        if message_id == 55 and user_id == 10:
            saved.pop(message_id, None)
            return True
        return False

    monkeypatch.setattr(conv_api.repository, "upsert_feedback", fake_upsert)
    monkeypatch.setattr(conv_api.repository, "delete_feedback", fake_delete)

    # Tin không thuộc user -> 404
    assert client.put("/api/conversations/messages/999/feedback", json={"rating": "helpful"}).status_code == 404
    # Giá trị rating sai -> 422
    assert client.put("/api/conversations/messages/55/feedback", json={"rating": "awesome"}).status_code == 422
    # Hợp lệ -> 200
    r = client.put("/api/conversations/messages/55/feedback",
                   json={"rating": "inaccurate", "comment": "Thiếu lưu ý cho trẻ em"})
    assert r.status_code == 200 and r.json()["rating"] == "inaccurate"
    # Xóa feedback -> 200
    assert client.delete("/api/conversations/messages/55/feedback").status_code == 200
    assert 55 not in saved
