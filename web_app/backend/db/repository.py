"""Truy vấn tài khoản, phiên đăng nhập và lịch sử chat."""

import json
import uuid
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from ..core import security
from .database import connect

SESSION_DAYS = 7
TITLE_CHARS = 60


# ---------------------------------------------------------------- tài khoản

def create_user(username: str, password: str, role: str = "user") -> dict:
    """Tạo người dùng; trả None nếu tên đã tồn tại."""
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO app_users (username, password_hash, role) VALUES (%s, %s, %s) "
            "ON CONFLICT (username) DO NOTHING RETURNING id, username, role",
            (username, security.hash_password(password), role)).fetchone()
    return row


def find_user(username: str) -> dict | None:
    with connect() as conn:
        return conn.execute("SELECT id, username, role, password_hash FROM app_users WHERE username = %s",
                            (username,)).fetchone()


def ensure_admin(username: str, password: str) -> str:
    """Tạo admin nếu chưa có; đã có thì chỉ đảm bảo quyền admin (không đổi mật khẩu). Trả 'created' / 'promoted' /
    'exists'."""
    user = find_user(username)
    if user is None:
        create_user(username, password, role="admin")
        return "created"
    if user["role"] != "admin":
        with connect() as conn:
            conn.execute("UPDATE app_users SET role = 'admin' WHERE id = %s", (user["id"],))
        return "promoted"
    return "exists"


def list_users() -> list[dict]:
    with connect() as conn:
        return conn.execute(
            "SELECT u.id, u.username, u.role, u.created_at, count(c.id) AS conversations "
            "FROM app_users u LEFT JOIN chat_conversations c ON c.user_id = u.id "
            "GROUP BY u.id ORDER BY u.created_at").fetchall()


# ---------------------------------------------------------------- phiên đăng nhập

def create_session(user_id: int) -> str:
    token = security.new_session_token()
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    with connect() as conn:
        conn.execute("INSERT INTO app_sessions (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
                     (security.token_hash(token), user_id, expires))
    return token


def session_user(token: str) -> dict | None:
    """Người dùng của phiên còn hạn; phiên hết hạn bị xóa."""
    th = security.token_hash(token)
    with connect() as conn:
        row = conn.execute(
            "SELECT u.id, u.username, u.role, s.expires_at FROM app_sessions s "
            "JOIN app_users u ON u.id = s.user_id WHERE s.token_hash = %s", (th,)).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= datetime.now(timezone.utc):
            conn.execute("DELETE FROM app_sessions WHERE token_hash = %s", (th,))
            return None
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def delete_session(token: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM app_sessions WHERE token_hash = %s", (security.token_hash(token),))


def purge_expired_sessions() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM app_sessions WHERE expires_at <= now()")


# ---------------------------------------------------------------- lịch sử chat

def _title(question: str) -> str:
    q = " ".join(question.split())
    return q if len(q) <= TITLE_CHARS else q[:TITLE_CHARS - 1].rstrip() + "…"


def own_conversation(conversation_id: str, user_id: int) -> dict | None:
    """Cuộc trò chuyện còn hiển thị của người dùng; không phải của họ hoặc đã xóa thì None."""
    try:
        uuid.UUID(str(conversation_id))
    except ValueError:
        return None
    with connect() as conn:
        return conn.execute(
            "SELECT id, title, created_at, updated_at FROM chat_conversations "
            "WHERE id = %s AND user_id = %s AND deleted_at IS NULL", (conversation_id, user_id)).fetchone()


def start_turn(user_id: int, question: str, conversation_id: str | None) -> str | None:
    """Lưu câu hỏi; tạo cuộc mới khi không có id. Trả id cuộc trò chuyện, hoặc None nếu id không hợp lệ."""
    with connect() as conn:
        if conversation_id:
            if own_conversation(conversation_id, user_id) is None:
                return None
            conn.execute("UPDATE chat_conversations SET updated_at = now() WHERE id = %s", (conversation_id,))
        else:
            conversation_id = str(uuid.uuid4())
            conn.execute("INSERT INTO chat_conversations (id, user_id, title) VALUES (%s, %s, %s)",
                         (conversation_id, user_id, _title(question)))
        conn.execute("INSERT INTO chat_messages (conversation_id, role, content) VALUES (%s, 'user', %s)",
                     (conversation_id, question))
    return conversation_id


def save_answer(conversation_id: str, content: str, outcome: str | None, latency_ms: int | None,
                trace: dict | None, error: str | None = None) -> int:
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO chat_messages (conversation_id, role, content, outcome, latency_ms, trace, error) "
            "VALUES (%s, 'assistant', %s, %s, %s, %s, %s) RETURNING id",
            (conversation_id, content, outcome, latency_ms, Jsonb(trace) if trace is not None else None,
             error)).fetchone()
        conn.execute("UPDATE chat_conversations SET updated_at = now() WHERE id = %s", (conversation_id,))
    return row["id"]


def list_conversations(user_id: int) -> list[dict]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, title, created_at, updated_at FROM chat_conversations "
            "WHERE user_id = %s AND deleted_at IS NULL ORDER BY updated_at DESC LIMIT 200", (user_id,)).fetchall()


def messages(conversation_id: str, with_trace: bool) -> list[dict]:
    cols = ("id, role, content, outcome, created_at, latency_ms, trace, error" if with_trace
            else "id, role, content, outcome, created_at")
    with connect() as conn:
        return conn.execute(f"SELECT {cols} FROM chat_messages WHERE conversation_id = %s ORDER BY id",
                            (conversation_id,)).fetchall()


def recent_messages(conversation_id: str, limit: int = 6, exclude_last_user: bool = False) -> list[dict]:
    """Lấy tối đa `limit` tin nhắn gần nhất theo thứ tự cũ -> mới để bộ rút gọn ngữ cảnh đọc."""
    fetch_n = limit + (1 if exclude_last_user else 0)
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, role, content FROM chat_messages WHERE conversation_id = %s ORDER BY id DESC LIMIT %s",
            (conversation_id, fetch_n)).fetchall()
    rows.reverse()
    if exclude_last_user and rows and rows[-1]["role"] == "user":
        rows = rows[:-1]
    return rows[-limit:]


def soft_delete(conversation_id: str, user_id: int) -> bool:
    if own_conversation(conversation_id, user_id) is None:
        return False
    with connect() as conn:
        conn.execute("UPDATE chat_conversations SET deleted_at = now() WHERE id = %s", (conversation_id,))
    return True


# ---------------------------------------------------------------- quản trị

def admin_conversations(username: str | None, outcome: str | None, limit: int, offset: int) -> tuple[list, int]:
    where, params = [], []
    if username:
        where.append("u.username = %s")
        params.append(username.strip().lower())
    if outcome:
        where.append("last.outcome LIKE %s")
        params.append(outcome + "%")
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    base = (
        "FROM chat_conversations c JOIN app_users u ON u.id = c.user_id "
        "LEFT JOIN LATERAL (SELECT outcome, latency_ms, error, (trace->>'mock')::boolean AS mock "
        "  FROM chat_messages m WHERE m.conversation_id = c.id AND m.role = 'assistant' "
        "  ORDER BY m.id DESC LIMIT 1) last ON true "
        f"{clause}")
    with connect() as conn:
        total = conn.execute(f"SELECT count(*) AS n {base}", params).fetchone()["n"]
        rows = conn.execute(
            "SELECT c.id, c.title, c.created_at, c.updated_at, c.deleted_at, u.username, "
            "last.outcome, last.latency_ms, last.error IS NOT NULL AS has_error, coalesce(last.mock, false) AS mock, "
            "(SELECT count(*) FROM chat_messages m WHERE m.conversation_id = c.id) AS message_count "
            f"{base} ORDER BY c.updated_at DESC LIMIT %s OFFSET %s", [*params, limit, offset]).fetchall()
    return rows, total


def admin_conversation(conversation_id: str) -> dict | None:
    try:
        uuid.UUID(str(conversation_id))
    except ValueError:
        return None
    with connect() as conn:
        return conn.execute(
            "SELECT c.id, c.title, c.created_at, c.updated_at, c.deleted_at, u.username FROM chat_conversations c "
            "JOIN app_users u ON u.id = c.user_id WHERE c.id = %s", (conversation_id,)).fetchone()


def admin_outcomes() -> list[str]:
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT outcome FROM chat_messages WHERE outcome IS NOT NULL "
                            "ORDER BY outcome").fetchall()
    return [r["outcome"] for r in rows]


def trace_size(trace: dict) -> int:
    return len(json.dumps(trace, ensure_ascii=False, default=str))
