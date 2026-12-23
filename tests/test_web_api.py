"""Kiểm thử web app: tài khoản, phân quyền, lịch sử chat, trace chỉ dành cho admin.

Cần PostgreSQL: dùng TEST_DATABASE_URL nếu có; nếu không, tạo database `<POSTGRES_DB>_test` trên server trong .env
(`docker compose up -d postgres`). Không kết nối được thì bỏ qua cả file.
"""

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # package web_app; dental_rag được cài bằng pip install -e system
    sys.path.insert(0, str(ROOT))

psycopg = pytest.importorskip("psycopg")
pytest.importorskip("fastapi")
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass


def _test_dsn() -> str | None:
    if os.getenv("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    user, pw = os.getenv("POSTGRES_USER", "postgres"), os.getenv("POSTGRES_PASSWORD", "postgres123")
    host, port = os.getenv("POSTGRES_HOST", "127.0.0.1"), os.getenv("POSTGRES_PORT", "5433")
    db = os.getenv("POSTGRES_DB", "dental_rag") + "_test"
    try:
        with psycopg.connect(f"postgresql://{user}:{pw}@{host}:{port}/postgres", autocommit=True,
                             connect_timeout=5) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,)).fetchone():
                conn.execute(f'CREATE DATABASE "{db}"')
    except Exception:  # noqa: BLE001
        return None
    return f"postgresql://{user}:{pw}@{host}:{port}/{db}"


DSN = _test_dsn()
if DSN is None:
    pytest.skip("không có PostgreSQL cho kiểm thử (docker compose up -d postgres hoặc TEST_DATABASE_URL)",
                allow_module_level=True)

os.environ.update(APP_DATABASE_URL=DSN, MOCK_PIPELINE="1", ADMIN_USERNAME="admin", ADMIN_PASSWORD="admin-pass-123")

from fastapi.testclient import TestClient  # noqa: E402

from web_app.backend.core import mock_pipeline, security  # noqa: E402
from web_app.backend.db import database  # noqa: E402
from web_app.backend.main import app  # noqa: E402

# bắt đầu từ DB trống, rồi tạo bảng bằng mục 6 của init.sql
database.configure(DSN)
with database.connect() as _conn:
    _conn.execute("DROP TABLE IF EXISTS chat_message_feedback, chat_messages, chat_conversations, app_sessions, app_users CASCADE")
database.create_app_tables()

# trace bị cấm xuất hiện trong mọi phản hồi cho người dùng thường
LEAK_MARKERS = ("passage", "verdict", "query_vi", "query_en", "qd3108", "msd-hoi-mieng", "evidence", "europepmc",
                "outcome", "trace")


@pytest.fixture(scope="module", autouse=True)
def fast_mock():
    original = mock_pipeline.time.sleep
    mock_pipeline.time.sleep = lambda s: None
    yield
    mock_pipeline.time.sleep = original


@pytest.fixture(scope="module")
def server():
    with TestClient(app) as c:
        yield c


def client_for(server, username, password="password-123", register=True) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/register" if register else "/api/auth/login",
               json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def ask(c: TestClient, question: str, conversation_id: str | None = None) -> tuple[list[tuple[str, dict]], str]:
    body = {"question": question, **({"conversation_id": conversation_id} if conversation_id else {})}
    events, raw = [], ""
    with c.stream("POST", "/api/chat", json=body) as r:
        assert r.status_code == 200, r.read()
        event = None
        for line in r.iter_lines():
            raw += line + "\n"
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                events.append((event, json.loads(line[5:])))
    return events, raw


def test_password_hashing():
    h = security.hash_password("correct horse")
    assert h.startswith("scrypt$") and "correct horse" not in h
    assert security.verify_password("correct horse", h)
    assert not security.verify_password("wrong", h)
    assert security.hash_password("correct horse") != h  # salt ngẫu nhiên


def test_register_login_logout(server):
    c = TestClient(app)
    assert c.get("/api/auth/me").status_code == 401
    assert c.post("/api/auth/register", json={"username": "An", "password": "short"}).status_code == 422
    assert c.post("/api/auth/register", json={"username": "a b", "password": "password-123"}).status_code == 422
    assert c.post("/api/auth/register", json={"username": "Mai@Gmail.com", "password": "password-123"}).json()[
        "username"] == "mai@gmail.com"
    r = c.post("/api/auth/register", json={"username": "Binh", "password": "password-123"})
    assert r.status_code == 200 and r.json()["username"] == "binh" and r.json()["role"] == "user"
    assert c.get("/api/auth/me").json()["username"] == "binh"
    assert c.post("/api/auth/register", json={"username": "binh", "password": "password-123"}).status_code == 409
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    bad = c.post("/api/auth/login", json={"username": "binh", "password": "nope-nope"})
    unknown = c.post("/api/auth/login", json={"username": "nobody", "password": "nope-nope"})
    assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()
    assert c.post("/api/auth/login", json={"username": "BINH", "password": "password-123"}).status_code == 200


def test_admin_seeded_and_role_checks(server):
    admin = client_for(server, "admin", "admin-pass-123", register=False)
    assert admin.get("/api/auth/me").json()["role"] == "admin"
    user = client_for(server, "chi")
    assert user.get("/api/admin/conversations").status_code == 403
    assert user.get("/api/admin/users").status_code == 403
    assert TestClient(app).get("/api/admin/conversations").status_code == 401
    assert TestClient(app).post("/api/chat", json={"question": "x"}).status_code == 401


def test_chat_stream_hides_trace_and_saves_history(server):
    c = client_for(server, "dung")
    events, raw = ask(c, "Vì sao sau khi thức dậy hay bị hôi miệng?")
    names = [e for e, _ in events]
    assert names[0] == "conversation" and names[-1] == "done" and "final" in names
    assert {d["stage"] for e, d in events if e == "progress"} <= {"queued", "route", "search", "check", "answer"}
    assert not any(m in raw.lower() for m in LEAK_MARKERS), raw
    conv_id = events[0][1]["conversation_id"]
    final = next(d for e, d in events if e == "final")
    assert final["tone"] is None and "hôi miệng" in final["content"].lower()
    assert isinstance(final.get("references"), list) and len(final["references"]) >= 1
    assert all(r.get("label") for r in final["references"])
    # đánh giá câu trả lời từ người dùng
    fb = c.put(f"/api/conversations/messages/{final['message_id']}/feedback",
               json={"rating": "helpful", "comment": "Rõ ràng"})
    assert fb.status_code == 200 and fb.json()["rating"] == "helpful"
    # câu trả lời hiện dần qua nhiều sự kiện delta, trước final; nối lại khớp phần đầu của câu trả lời cuối
    deltas = [d["text"] for e, d in events if e == "delta"]
    assert len(deltas) > 5 and names.index("delta") < names.index("final")
    assert final["content"].startswith("".join(deltas)[:200])

    events2, _ = ask(c, "Uống thuốc gì để hết đau?", conv_id)  # cùng cuộc trò chuyện
    assert next(d for e, d in events2 if e == "final")["tone"] == "warning"

    listing = c.get("/api/conversations").json()
    assert [x["id"] for x in listing] == [conv_id]
    detail = c.get(f"/api/conversations/{conv_id}")
    body = detail.text.lower()
    assert detail.status_code == 200 and not any(m in body for m in LEAK_MARKERS), body
    msgs = detail.json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert detail.json()["pending"] is False


def test_conversation_isolation_and_soft_delete(server):
    owner = client_for(server, "ema")
    events, _ = ask(owner, "Hôi miệng buổi sáng có sao không?")
    conv_id = events[0][1]["conversation_id"]
    other = client_for(server, "giang")
    assert other.get(f"/api/conversations/{conv_id}").status_code == 404
    assert other.delete(f"/api/conversations/{conv_id}").status_code == 404
    assert other.post("/api/chat", json={"question": "x", "conversation_id": conv_id}).status_code == 404
    assert other.get("/api/conversations/not-a-uuid").status_code == 404

    assert owner.delete(f"/api/conversations/{conv_id}").status_code == 200
    assert owner.get(f"/api/conversations/{conv_id}").status_code == 404
    assert owner.get("/api/conversations").json() == []

    admin = client_for(server, "admin", "admin-pass-123", register=False)
    listing = admin.get("/api/admin/conversations", params={"username": "ema"}).json()
    assert listing["total"] == 1 and listing["items"][0]["deleted_at"] is not None


def test_admin_sees_trace(server):
    c = client_for(server, "hoa")
    events, _ = ask(c, "Vì sao bị hôi miệng khi ngủ dậy?")
    conv_id = events[0][1]["conversation_id"]
    admin = client_for(server, "admin", "admin-pass-123", register=False)
    detail = admin.get(f"/api/admin/conversations/{conv_id}").json()
    assert detail["username"] == "hoa"
    answer = detail["messages"][1]
    assert answer["outcome"] == "sufficient" and answer["latency_ms"] is not None
    trace = answer["trace"]
    assert trace["mock"] is True and trace["route"]["groups"] == ["hoi-mieng"]
    assert trace["checks"][0]["verdict"] == "sufficient" and trace["checked_passages"] and trace["used"]
    users = {u["username"]: u for u in admin.get("/api/admin/users").json()}
    assert users["hoa"]["conversations"] == 1 and users["admin"]["role"] == "admin"
    assert "sufficient" in admin.get("/api/admin/conversations").json()["outcomes"]


def test_spa_routes_serve_index(server):
    for path in ("/", "/login", "/admin"):
        r = server.get(path)
        assert r.status_code == 200 and '<div id="root">' in r.text
    assert server.get("/api/does-not-exist").status_code == 404
