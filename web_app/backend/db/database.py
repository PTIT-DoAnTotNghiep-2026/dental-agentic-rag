"""Kết nối PostgreSQL. Mỗi thao tác mở một kết nối ngắn (autocommit), đủ cho tải của một máy demo và an toàn khi
gọi từ nhiều luồng (request của FastAPI và luồng chạy pipeline).

Bảng của web app được định nghĩa ở mục 6 của init.sql (thư mục gốc). Database tạo mới bằng Docker đã có sẵn các bảng
này. Với database có từ trước, tạo bảng một lần bằng:

    python -m web_app.backend.db.database
"""

from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

INIT_SQL = Path(__file__).resolve().parents[3] / "init.sql"
APP_SECTION_MARKER = "-- 6. Web app"
APP_TABLES = ("app_users", "app_sessions", "chat_conversations", "chat_messages", "chat_message_feedback")
CREATE_COMMAND = "python -m web_app.backend.db.database"

_dsn: str | None = None


def configure(dsn: str) -> None:
    global _dsn
    _dsn = dsn


@contextmanager
def connect():
    if _dsn is None:
        raise RuntimeError("database chưa được cấu hình (gọi configure trước)")
    with psycopg.connect(_dsn, autocommit=True, connect_timeout=10, row_factory=dict_row) as conn:
        yield conn


class MissingTablesError(RuntimeError):
    pass


def missing_tables() -> list[str]:
    with connect() as conn:
        rows = conn.execute("SELECT to_regclass(t) IS NOT NULL AS ok, t FROM unnest(%s::text[]) AS t",
                            (list(APP_TABLES),)).fetchall()
    return [r["t"] for r in rows if not r["ok"]]


def check_schema() -> None:
    """Báo lỗi nếu database thiếu bảng của web app (không tự tạo)."""
    missing = missing_tables()
    if missing:
        raise MissingTablesError(
            f"Database thiếu bảng của web app: {', '.join(missing)}. Tạo một lần bằng `{CREATE_COMMAND}` "
            "(chạy mục 6 của init.sql).")


def app_tables_sql() -> str:
    """Mục 6 của init.sql: từ dòng tiêu đề mục đến hết file."""
    text = INIT_SQL.read_text(encoding="utf-8")
    start = text.find(APP_SECTION_MARKER)
    if start < 0:
        raise RuntimeError(f"không thấy mục '{APP_SECTION_MARKER}' trong {INIT_SQL}")
    return text[text.rfind("\n", 0, start) + 1:]


def create_app_tables() -> None:
    with connect() as conn:
        conn.execute(app_tables_sql())


if __name__ == "__main__":
    from ..core.settings import settings

    configure(settings.app_database_url)
    create_app_tables()
    print(f"Đã tạo (hoặc đã có) các bảng: {', '.join(APP_TABLES)}")
