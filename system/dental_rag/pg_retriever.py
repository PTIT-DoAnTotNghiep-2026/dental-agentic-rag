"""Tool 1 trên PostgreSQL + pgvector: kho của từng nhóm bệnh đọc từ CSDL (kb_store đã đồng bộ).

Cho đúng cùng kết quả với Retriever (kho trên bộ nhớ):
- đoạn của nhóm đọc theo thứ tự trong <nhóm>/chunks.jsonl (kb_group_chunks.position), BM25 cùng thuật toán;
- tìm vector bằng pgvector, quét toàn bộ (tắt index HNSW, vốn tìm gần đúng), lấy RESCORE_FACTOR lần số ứng viên cần,
  rồi tính lại điểm các ứng viên bằng đúng hàm dense_search của bản bộ nhớ.
"""

import numpy as np

from .common import log
from .config import TOOL1_TOP_K
from .kb_store import vector_from_pg, vector_to_pg
from .retriever import Retriever, build_langs
from .search import dense_search


class PgRetriever(Retriever):
    RESCORE_FACTOR = 4
    DENSE_SQL = """
        SELECT g.chunk_id, e.embedding::text
        FROM kb_group_chunks g
        JOIN dental_clinic_knowledge k ON k.chunk_id = g.chunk_id
        JOIN chunk_embeddings e ON e.chunk_id = g.chunk_id AND e.model = %(model)s
        WHERE g.topic = %(group)s AND k.lang = %(lang)s AND k.status = 'active'
        ORDER BY e.embedding <=> %(q)s::vector
        LIMIT %(n)s"""
    DOCS_SQL = """
        SELECT k.chunk_id, k.metadata->>'doc_id', k.title, k.lang, k.embed_text, k.metadata->>'url', k.source
        FROM kb_group_chunks g JOIN dental_clinic_knowledge k ON k.chunk_id = g.chunk_id
        WHERE g.topic = %s AND k.status = 'active' ORDER BY g.position"""

    def __init__(self, assets, conn, device: str, top_k: int = TOOL1_TOP_K, keep: int = 1, use_ft: bool = True,
                 embedder=None, reconnect=None, use_v2_scoring: bool = True):
        """`reconnect()`: tạo kết nối mới khi kết nối hiện tại hỏng (vd. PostgreSQL khởi động lại); None thì báo lỗi."""
        super().__init__(assets, device, top_k=top_k, keep=keep, use_ft=use_ft, embedder=embedder,
                         use_v2_scoring=use_v2_scoring)
        self.conn, self.reconnect = conn, reconnect

    def invalidate_group(self, group: str | None = None) -> None:
        """Xóa chỉ mục BM25/metadata trong RAM để lần tìm tiếp theo nạp lại từ CSDL (sau khi admin duyệt/ngừng chunk)."""
        if group is None:
            self._groups.clear()
        else:
            self._groups.pop(group, None)

    def _group(self, group: str, encode_device: str | None = None) -> dict:
        if group not in self._groups:
            model = self.model_for(group)
            row = self.conn.execute("SELECT model FROM kb_sync_state WHERE topic = %s", (group,)).fetchone()
            if row is None:
                raise RuntimeError(f"kho của nhóm {group} chưa có trong CSDL: chạy kb_store.sync_knowledge trước")
            if row[0] != model:
                raise RuntimeError(f"kho của nhóm {group} trong CSDL dùng mô hình {row[0]}, Tool 1 cần {model}: "
                                   "chạy lại kb_store.sync_knowledge")
            keys = ("id", "doc_id", "title", "lang", "text", "url", "source")
            docs = [dict(zip(keys, r)) for r in self.conn.execute(self.DOCS_SQL, (group,)).fetchall()]
            self._groups[group] = {"docs": {d["id"]: d for d in docs}, "langs": build_langs(docs), "model": model}
        return self._groups[group]

    def _dense(self, group: str, lang: str, vec, k: int) -> list[str]:
        params = {"q": vector_to_pg(vec), "group": group, "lang": lang, "model": self._groups[group]["model"],
                  "n": k * self.RESCORE_FACTOR}
        import psycopg
        try:
            rows = self._dense_rows(params)
        except psycopg.OperationalError:
            if self.reconnect is None:
                raise
            log("  Tool 1: mất kết nối PostgreSQL, kết nối lại")
            self.conn = self.reconnect()
            rows = self._dense_rows(params)
        if not rows:
            return []
        return dense_search(np.stack([vector_from_pg(r[1]) for r in rows]), [r[0] for r in rows], vec, k)

    def _dense_rows(self, params: dict) -> list:
        with self.conn.transaction():
            self.conn.execute("SET LOCAL enable_indexscan = off")  # quét toàn bộ: kết quả chính xác, không qua HNSW
            return self.conn.execute(self.DENSE_SQL, params).fetchall()
