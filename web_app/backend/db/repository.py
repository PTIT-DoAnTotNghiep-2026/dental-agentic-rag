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
    cols = ("m.id, m.role, m.content, m.outcome, m.created_at, m.latency_ms, m.trace, m.error, "
            "f.rating AS fb_rating, f.comment AS fb_comment" if with_trace
            else "m.id, m.role, m.content, m.outcome, m.created_at, m.trace->'used' AS used_passages, "
                 "f.rating AS fb_rating, f.comment AS fb_comment")
    with connect() as conn:
        return conn.execute(
            f"SELECT {cols} FROM chat_messages m "
            "LEFT JOIN chat_message_feedback f ON f.message_id = m.id "
            "WHERE m.conversation_id = %s ORDER BY m.id",
            (conversation_id,)).fetchall()


def upsert_feedback(message_id: int, user_id: int, rating: str, comment: str | None) -> dict | None:
    """Lưu hoặc cập nhật đánh giá của người dùng cho một câu trả lời thuộc cuộc trò chuyện của chính họ."""
    clean_comment = (comment or "").strip() or None
    with connect() as conn:
        owned = conn.execute(
            "SELECT m.id FROM chat_messages m JOIN chat_conversations c ON c.id = m.conversation_id "
            "WHERE m.id = %s AND m.role = 'assistant' AND c.user_id = %s AND c.deleted_at IS NULL",
            (message_id, user_id)).fetchone()
        if owned is None:
            return None
        return conn.execute(
            "INSERT INTO chat_message_feedback (message_id, user_id, rating, comment) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (message_id) DO UPDATE SET rating = EXCLUDED.rating, comment = EXCLUDED.comment, "
            "updated_at = now() RETURNING message_id, rating, comment",
            (message_id, user_id, rating, clean_comment)).fetchone()


def delete_feedback(message_id: int, user_id: int) -> bool:
    with connect() as conn:
        rc = conn.execute(
            "DELETE FROM chat_message_feedback f USING chat_messages m, chat_conversations c "
            "WHERE f.message_id = m.id AND m.conversation_id = c.id "
            "AND f.message_id = %s AND c.user_id = %s AND c.deleted_at IS NULL",
            (message_id, user_id)).rowcount
    return rc > 0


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
            "(SELECT count(*) FROM chat_messages m WHERE m.conversation_id = c.id) AS message_count, "
            "(SELECT count(*) FROM chat_message_feedback f JOIN chat_messages m ON m.id = f.message_id "
            " WHERE m.conversation_id = c.id AND f.rating = 'helpful') AS helpful_count, "
            "(SELECT count(*) FROM chat_message_feedback f JOIN chat_messages m ON m.id = f.message_id "
            " WHERE m.conversation_id = c.id AND f.rating = 'inaccurate') AS inaccurate_count "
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


# ---------------------------------------------------------------- quản trị KB & QA Cache (v2)

def _has_table(conn, name: str) -> bool:
    row = conn.execute("SELECT to_regclass(%s) IS NOT NULL AS ok", (f"public.{name}",)).fetchone()
    return bool(row and row["ok"])


def admin_kb_queue(status: str = "quarantined", origin: str = "api_ingested",
                   limit: int = 50, offset: int = 0) -> dict:
    with connect() as conn:
        if not _has_table(conn, "dental_clinic_knowledge"):
            return {"available": False, "items": [], "total": 0,
                    "counts": {"quarantined": 0, "active": 0, "retired": 0}, "missing_embeddings": 0}
        where, params = [], []
        if status and status != "all":
            where.append("k.status = %s")
            params.append(status)
        if origin and origin != "all":
            where.append("k.origin = %s")
            params.append(origin)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        total = conn.execute(f"SELECT count(*) AS n FROM dental_clinic_knowledge k {clause}", params).fetchone()["n"]
        items = conn.execute(
            "SELECT k.chunk_id, k.source, k.lang, k.title, k.text, k.topics, k.metadata, k.origin, k.status, "
            "k.ext_id_type, k.ext_id, k.ingested_at, k.ingest_meta, k.created_at "
            f"FROM dental_clinic_knowledge k {clause} "
            "ORDER BY coalesce(k.ingested_at, k.created_at) DESC, k.id DESC LIMIT %s OFFSET %s",
            [*params, limit, offset]).fetchall()
        cnt_where = "WHERE origin = %s" if origin and origin != "all" else ""
        cnt_params = [origin] if origin and origin != "all" else []
        cnt_rows = conn.execute(f"SELECT status, count(*) AS n FROM dental_clinic_knowledge {cnt_where} GROUP BY status",
                                cnt_params).fetchall()
        counts = {"quarantined": 0, "active": 0, "retired": 0}
        for r in cnt_rows:
            if r["status"] in counts:
                counts[r["status"]] = r["n"]
        missing = 0
        if _has_table(conn, "v_chunks_missing_embedding"):
            missing = conn.execute("SELECT count(*) AS n FROM v_chunks_missing_embedding").fetchone()["n"]
    return {"available": True, "items": items, "total": total, "counts": counts, "missing_embeddings": missing}


def admin_kb_review(chunk_id: str, action: str, topics: list[str] | None, retriever=None) -> dict:
    from dental_rag.kb_store import activate_chunk, retire_chunk
    with connect() as conn:
        if not _has_table(conn, "dental_clinic_knowledge"):
            raise RuntimeError("Kho tri thức chưa được khởi tạo trong database này")
        if action == "approve":
            if not topics:
                row = conn.execute("SELECT topics FROM dental_clinic_knowledge WHERE chunk_id = %s",
                                   (chunk_id,)).fetchone()
                if row is None:
                    raise KeyError(chunk_id)
                topics = list(row["topics"] or [])
            if not topics:
                raise ValueError("Cần chọn ít nhất một nhóm bệnh trước khi duyệt vào kho")
            return activate_chunk(conn, chunk_id, topics, retriever=retriever)
        return retire_chunk(conn, chunk_id, retriever=retriever)


def admin_kb_reembed(retriever, embedder_factory) -> dict:
    from dental_rag.kb_store import backfill_missing_embeddings
    with connect() as conn:
        if not _has_table(conn, "v_chunks_missing_embedding"):
            return {"embedded": 0, "topics": []}
        res = backfill_missing_embeddings(conn, embedder_factory)
    if retriever is not None and hasattr(retriever, "invalidate_group"):
        for t in res["topics"]:
            retriever.invalidate_group(t)
    return res


def admin_qa_cache_stats(decision: str | None = None, feedback: str | None = None,
                         limit: int = 50, offset: int = 0) -> dict:
    with connect() as conn:
        if not _has_table(conn, "qa_entries") or not _has_table(conn, "qa_lookup_log"):
            return {
                "available": False,
                "entries_by_status": {"active": 0, "stale": 0, "retired": 0},
                "decisions": {},
                "feedback_counts": {"correct": 0, "wrong_match": 0, "unlabeled": 0},
                "logs": [],
                "total_logs": 0,
                "entries": [],
            }
        entries_by_status = {"active": 0, "stale": 0, "retired": 0}
        for r in conn.execute("SELECT status, count(*) AS n FROM qa_entries GROUP BY status").fetchall():
            if r["status"] in entries_by_status:
                entries_by_status[r["status"]] = r["n"]
        decisions = {r["decision"]: r["n"] for r in conn.execute(
            "SELECT decision, count(*) AS n FROM qa_lookup_log GROUP BY decision").fetchall()}
        fb_counts = {"correct": 0, "wrong_match": 0, "unlabeled": 0}
        for r in conn.execute("SELECT coalesce(feedback, 'unlabeled') AS fb, count(*) AS n "
                              "FROM qa_lookup_log GROUP BY 1").fetchall():
            if r["fb"] in fb_counts:
                fb_counts[r["fb"]] = r["n"]

        where, params = [], []
        if decision:
            where.append("l.decision = %s")
            params.append(decision)
        if feedback == "unlabeled":
            where.append("l.feedback IS NULL")
        elif feedback in ("correct", "wrong_match"):
            where.append("l.feedback = %s")
            params.append(feedback)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        total_logs = conn.execute(f"SELECT count(*) AS n FROM qa_lookup_log l {clause}", params).fetchone()["n"]
        logs = conn.execute(
            "SELECT l.id, l.asked_at, l.question_norm, l.topics, l.route_scope, l.intent, l.decision, "
            "l.best_question_id, l.best_similarity, l.guard_tokens, l.latency_ms, l.note, l.feedback, "
            "q.question_raw AS matched_question "
            "FROM qa_lookup_log l LEFT JOIN qa_questions q ON q.id = l.best_question_id "
            f"{clause} ORDER BY l.id DESC LIMIT %s OFFSET %s", [*params, limit, offset]).fetchall()
        entries = conn.execute(
            "SELECT e.id, e.status, e.topics, e.route_scope, e.tools_used, e.pipeline_version, "
            "e.expires_at, e.created_at, left(e.answer_text, 220) AS answer_preview, "
            "(SELECT q.question_raw FROM qa_questions q WHERE q.entry_id = e.id AND q.is_canonical LIMIT 1) AS canonical_question "
            "FROM qa_entries e ORDER BY e.id DESC LIMIT 30").fetchall()
    return {
        "available": True,
        "entries_by_status": entries_by_status,
        "decisions": decisions,
        "feedback_counts": fb_counts,
        "logs": logs,
        "total_logs": total_logs,
        "entries": entries,
    }


def admin_qa_log_feedback(log_id: int, feedback: str | None) -> dict | None:
    with connect() as conn:
        if not _has_table(conn, "qa_lookup_log"):
            return None
        return conn.execute(
            "UPDATE qa_lookup_log SET feedback = %s WHERE id = %s RETURNING id, feedback",
            (feedback, log_id)).fetchone()


def admin_qa_entry_status(entry_id: int, status: str) -> dict | None:
    with connect() as conn:
        if not _has_table(conn, "qa_entries"):
            return None
        return conn.execute(
            "UPDATE qa_entries SET status = %s WHERE id = %s RETURNING id, status",
            (status, entry_id)).fetchone()


def expire_qa_entries() -> int:
    with connect() as conn:
        if not _has_table(conn, "qa_entries"):
            return 0
        row = conn.execute("SELECT qa_store_expire() AS n").fetchone()
    return int(row["n"]) if row else 0
