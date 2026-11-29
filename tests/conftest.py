"""Fixture và bản giả dùng chung cho test của kho tri thức Tool 1 trên PostgreSQL.

`pg_conn`: database riêng `<POSTGRES_DB>_kb_test` (hoặc KB_TEST_DATABASE_URL) trên server trong .env; mỗi test chạy trên
lược đồ mới tạo từ init.sql. Không kết nối được PostgreSQL thì test bị bỏ qua (docker compose up -d postgres).
"""

import hashlib
import os
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
INIT_SQL = ROOT / "init.sql"
DIM = 1024

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass


def _kb_test_dsn() -> str | None:
    if os.getenv("KB_TEST_DATABASE_URL"):
        return os.environ["KB_TEST_DATABASE_URL"]
    try:
        import psycopg
    except ImportError:
        return None
    user, pw = os.getenv("POSTGRES_USER", "postgres"), os.getenv("POSTGRES_PASSWORD", "postgres123")
    host, port = os.getenv("POSTGRES_HOST", "127.0.0.1"), os.getenv("POSTGRES_PORT", "5433")
    db = os.getenv("POSTGRES_DB", "dental_rag") + "_kb_test"
    try:
        with psycopg.connect(f"postgresql://{user}:{pw}@{host}:{port}/postgres", autocommit=True,
                             connect_timeout=5) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,)).fetchone():
                conn.execute(f'CREATE DATABASE "{db}"')
    except Exception:  # noqa: BLE001
        return None
    return f"postgresql://{user}:{pw}@{host}:{port}/{db}"


@pytest.fixture(scope="session")
def pg_dsn():
    dsn = _kb_test_dsn()
    if dsn is None:
        pytest.skip("không có PostgreSQL cho kiểm thử (docker compose up -d postgres hoặc KB_TEST_DATABASE_URL)")
    return dsn


def reset_schema(conn) -> None:
    conn.execute("DROP SCHEMA public CASCADE")
    conn.execute("CREATE SCHEMA public")
    conn.execute(INIT_SQL.read_text(encoding="utf-8"))


@pytest.fixture
def pg_conn(pg_dsn):
    from dental_rag.qa_store import connect
    conn = connect(pg_dsn)
    reset_schema(conn)
    yield conn
    conn.close()


def unit_vector(seed_text: str) -> np.ndarray:
    seed = int.from_bytes(hashlib.sha256(seed_text.encode("utf-8")).digest()[:8], "little")
    v = np.random.default_rng(seed).standard_normal(DIM).astype(np.float32)
    return v / np.linalg.norm(v)


class FakeEmbedder:
    """Thay cho Embedder(path, device): vector xác định theo văn bản, hoặc lấy từ `table` nếu có."""

    table: dict = {}

    def __init__(self, path=None, device="cpu"):
        self.path, self.device = path, device

    def embed(self, texts, max_len=None, batch=None):
        return np.stack([self.table[t] if t in self.table else unit_vector(t) for t in texts]).astype(np.float32)


class FakeAssets:
    """Thay cho Assets: chunks(g) trả đoạn của nhóm theo thứ tự cho trước; mọi nhóm có thư mục bge-m3-ft-<nhóm>."""

    def __init__(self, work: Path, chunks: dict[str, list[dict]]):
        self.work, self._chunks = Path(work), chunks
        self.groups = list(chunks)
        for g in self.groups:
            self.embed_path(f"bge-m3-ft-{g}").mkdir(parents=True, exist_ok=True)

    def chunks(self, group: str) -> list[dict]:
        return [dict(d) for d in self._chunks[group]]

    def embed_path(self, model: str) -> Path:
        return self.work / "models" / model

    def downloaded_vectors(self, model: str) -> Path:
        return self.work / "data" / "embedding" / "emb" / model


def make_doc(cid: str, text: str, lang: str = "vi", source: str = "test") -> dict:
    return {"id": cid, "doc_id": cid.split("#")[0], "title": f"tiêu đề {cid}", "lang": lang, "text": text,
            "url": f"https://example.org/{cid}", "source": source}
