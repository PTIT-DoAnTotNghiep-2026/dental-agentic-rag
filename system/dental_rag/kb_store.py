"""Kho tri thức của Tool 1 trên PostgreSQL + pgvector: lược đồ (mục 2.1 của init.sql) và đồng bộ từng nhóm bệnh.

Mỗi nhóm bệnh là đúng tập đoạn trong <nhóm>/chunks.jsonl, theo thứ tự dòng của file (bảng kb_group_chunks), kèm vector
của mô hình nhúng của nhóm (bảng chunk_embeddings). Không dùng trường `topics` bên trong đoạn: trường đó là nhãn bệnh
được nhắc tới, khác với nhóm chứa đoạn.
"""

import hashlib
import json
from pathlib import Path
from typing import Callable

import numpy as np

from .common import text_hash

KB_SECTION_START = "-- 2.1 Tool 1"
KB_SECTION_END = "-- 3. CSDL hỏi đáp"


def kb_tables_sql(init_sql: Path) -> str:
    """Mục 2.1 của init.sql: từ dòng tiêu đề mục 2.1 tới trước dòng tiêu đề mục 3 (mọi lệnh có IF NOT EXISTS)."""
    text = Path(init_sql).read_text(encoding="utf-8")
    start, end = text.find(KB_SECTION_START), text.find(KB_SECTION_END)
    if start < 0 or end < start:
        raise RuntimeError(f"không thấy mục '{KB_SECTION_START}' trước '{KB_SECTION_END}' trong {init_sql}")
    return text[text.rfind("\n", 0, start) + 1:text.rfind("\n", 0, end) + 1]


def ensure_kb_tables(conn, init_sql: Path) -> None:
    """Tạo bảng của mục 2.1 nếu chưa có (DB tạo từ init.sql cũ)."""
    conn.execute(kb_tables_sql(init_sql))


def vector_to_pg(v: np.ndarray) -> str:
    """Dạng văn bản của kiểu vector trong pgvector. 9 chữ số có nghĩa: đọc lại đúng từng bit của float32."""
    return "[" + ",".join(f"{float(x):.9g}" for x in np.asarray(v, dtype=np.float32)) + "]"


def vector_from_pg(s: str) -> np.ndarray:
    return np.array(s.strip()[1:-1].split(","), dtype=np.float32)


# ---------------------------------------------------------------- đồng bộ

DOC_FIELDS = ("id", "doc_id", "title", "lang", "url", "source")  # các trường Tool 1 trả về, cùng với text


def group_digest(model: str, docs: list[dict]) -> str:
    """Dấu vân tay của kho một nhóm: mô hình nhúng, và theo đúng thứ tự, các trường Tool 1 dùng của từng đoạn."""
    h = hashlib.sha256(model.encode("utf-8"))
    for d in docs:
        row = [d.get(k) for k in DOC_FIELDS] + [text_hash(d["text"])]
        h.update(("\n" + json.dumps(row, ensure_ascii=False)).encode("utf-8"))
    return h.hexdigest()


def is_synced(conn, group: str, model: str, digest: str) -> bool:
    row = conn.execute("SELECT model, digest FROM kb_sync_state WHERE topic = %s", (group,)).fetchone()
    return row is not None and tuple(row) == (model, digest)


def sync_group(conn, group: str, model: str, docs: list[dict], vectors: np.ndarray) -> bool:
    """Ghi kho của một nhóm vào CSDL trong một transaction: đoạn văn, thứ tự đoạn trong nhóm, vector của `model`.
    Bỏ qua (trả False) khi CSDL đã có đúng kho này. Đoạn đã có (vd. do notebook nạp) được ghi đè các trường Tool 1
    dùng; cột `text` của đoạn đã có giữ nguyên (Tool 1 đọc `embed_text`). `topics` của đoạn = các nhóm chứa đoạn."""
    if len(docs) != len(vectors):
        raise ValueError(f"nhóm {group}: {len(docs)} đoạn nhưng {len(vectors)} vector")
    digest = group_digest(model, docs)
    if is_synced(conn, group, model, digest):
        return False
    with conn.transaction():
        conn.execute("CREATE TEMP TABLE _kb_in (chunk_id text, position int, source text, lang text, title text, "
                     "text text, metadata jsonb, embedding vector(1024)) ON COMMIT DROP")
        with conn.cursor() as cur, cur.copy("COPY _kb_in FROM STDIN") as copy:
            for i, (d, v) in enumerate(zip(docs, vectors)):
                meta = {k: d.get(k) for k in ("url", "doc_id") if d.get(k) is not None}
                copy.write_row((d["id"], i, d.get("source") or "unknown", d.get("lang") or "vi", d.get("title"),
                                d["text"], json.dumps(meta, ensure_ascii=False), vector_to_pg(v)))
        # đoạn đã có mà văn bản Tool 1 đọc (embed_text) đổi: câu trả lời đã lưu dựa trên đoạn đó thành 'stale'.
        # Trigger mục 4.3 chỉ theo dõi cột text, mà cột text của đoạn đã có được giữ nguyên.
        changed = [r[0] for r in conn.execute(
            "SELECT k.chunk_id FROM dental_clinic_knowledge k JOIN _kb_in i ON i.chunk_id = k.chunk_id "
            "WHERE k.embed_text IS DISTINCT FROM i.text").fetchall()]
        conn.execute("""
            INSERT INTO dental_clinic_knowledge AS k (chunk_id, source, lang, title, text, embed_text, topics, metadata)
            SELECT chunk_id, source, lang, title, text, text, '{}', metadata FROM _kb_in
            ON CONFLICT (chunk_id) DO UPDATE SET
                source = EXCLUDED.source, lang = EXCLUDED.lang, title = EXCLUDED.title,
                embed_text = EXCLUDED.embed_text, metadata = k.metadata || EXCLUDED.metadata,
                status = CASE WHEN k.status = 'retired' THEN 'active' ELSE k.status END
            WHERE (k.source, k.lang, k.title, k.embed_text) IS DISTINCT FROM
                  (EXCLUDED.source, EXCLUDED.lang, EXCLUDED.title, EXCLUDED.embed_text)
               OR NOT k.metadata @> EXCLUDED.metadata OR k.status = 'retired'""")
        if changed:
            conn.execute("UPDATE qa_entries e SET status = 'stale' FROM qa_entry_chunks c "
                         "WHERE c.chunk_id = ANY(%s) AND c.entry_id = e.id AND e.status = 'active'", (changed,))
        # Chỉ xóa liên kết của đoạn curated; giữ nguyên các đoạn api_ingested đã được admin duyệt
        old = [r[0] for r in conn.execute(
            "DELETE FROM kb_group_chunks g USING dental_clinic_knowledge k "
            "WHERE g.chunk_id = k.chunk_id AND g.topic = %s AND k.origin = 'curated' RETURNING g.chunk_id",
            (group,)).fetchall()]
        conn.execute(
            "INSERT INTO kb_group_chunks (topic, chunk_id, position) SELECT %s, chunk_id, position FROM _kb_in "
            "ON CONFLICT (topic, chunk_id) DO UPDATE SET position = EXCLUDED.position", (group,))
        # Đặt lại vị trí các đoạn api_ingested còn giữ sau đoạn curated để không trùng position
        conn.execute("""
            WITH extras AS (
                SELECT g.chunk_id, row_number() OVER (ORDER BY g.position, g.chunk_id) - 1 AS idx
                FROM kb_group_chunks g JOIN dental_clinic_knowledge k ON k.chunk_id = g.chunk_id
                WHERE g.topic = %s AND k.origin = 'api_ingested'
            )
            UPDATE kb_group_chunks g SET position = %s + extras.idx
            FROM extras WHERE g.topic = %s AND g.chunk_id = extras.chunk_id""", (group, len(docs), group))
        # topics = các nhóm chứa đoạn; tính lại cho đoạn vừa nạp và đoạn vừa bị bỏ khỏi nhóm
        conn.execute("""
            UPDATE dental_clinic_knowledge AS k
            SET topics = ARRAY(SELECT g.topic FROM kb_group_chunks g WHERE g.chunk_id = k.chunk_id ORDER BY g.topic)
            WHERE k.chunk_id IN (SELECT chunk_id FROM _kb_in UNION SELECT unnest(%s::text[]))
              AND k.topics IS DISTINCT FROM
                  ARRAY(SELECT g.topic FROM kb_group_chunks g WHERE g.chunk_id = k.chunk_id ORDER BY g.topic)""",
                     (old,))
        # đoạn không còn thuộc nhóm nào: ngừng hiệu lực (trigger mục 4.3 đánh dấu 'stale' câu trả lời dựa trên nó)
        conn.execute("UPDATE dental_clinic_knowledge SET status = 'retired' WHERE chunk_id = ANY(%s) "
                     "AND topics = '{}' AND origin = 'curated' AND status = 'active'", (old,))
        conn.execute("""
            INSERT INTO chunk_embeddings AS e (chunk_id, model, embedding)
            SELECT chunk_id, %s, embedding FROM _kb_in
            ON CONFLICT (chunk_id, model) DO UPDATE SET embedding = EXCLUDED.embedding, created_at = now()
            WHERE e.embedding IS DISTINCT FROM EXCLUDED.embedding""", (model,))
        conn.execute("""
            INSERT INTO kb_sync_state (topic, model, digest, n_chunks) VALUES (%s, %s, %s, %s)
            ON CONFLICT (topic) DO UPDATE SET model = EXCLUDED.model, digest = EXCLUDED.digest,
                                              n_chunks = EXCLUDED.n_chunks, synced_at = now()""",
                     (group, model, digest, len(docs)))
    return True


def sync_knowledge(conn, assets, groups: list[str], model_for: Callable[[str], str],
                   embedder_factory: Callable[[str], object]) -> dict[str, bool]:
    """Đồng bộ kho của các nhóm từ thư mục làm việc vào CSDL. Vector lấy từ dataset đã tải (corpus_vectors); chỉ mã
    hóa đoạn chưa có vector. Nhóm đã đồng bộ đúng dữ liệu thì bỏ qua, không đọc vector. Trả {nhóm: đã ghi}."""
    from .embedding import corpus_vectors
    done = {}
    for g in groups:
        docs, model = assets.chunks(g), model_for(g)
        if is_synced(conn, g, model, group_digest(model, docs)):
            done[g] = False
            continue
        vectors, _ = corpus_vectors(assets, model, docs, lambda m=model: embedder_factory(m))
        done[g] = sync_group(conn, g, model, docs, vectors)
    return done


def backfill_missing_embeddings(conn, embedder_factory: Callable[[str], object]) -> dict:
    """Đọc `v_chunks_missing_embedding`, nhúng từng mô hình một (tránh giữ nhiều mô hình trên GPU),
    ghi vào `chunk_embeddings` và gắn vào `kb_group_chunks` để Tool 1 truy xuất được ngay."""
    from collections import defaultdict
    from .common import free_gpu

    rows = conn.execute("""
        SELECT v.chunk_id, v.model, m.topic, k.embed_text
        FROM v_chunks_missing_embedding v
        JOIN dental_clinic_knowledge k ON k.chunk_id = v.chunk_id
        JOIN embedding_model_map m ON m.model = v.model AND m.topic = ANY(k.topics)
        WHERE k.status = 'active'
        ORDER BY v.model, v.chunk_id
    """).fetchall()
    if not rows:
        return {"embedded": 0, "topics": []}

    by_model: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for row in rows:
        if isinstance(row, dict):
            cid, model, topic, text = row["chunk_id"], row["model"], row["topic"], row["embed_text"]
        else:
            cid, model, topic, text = row
        by_model[model].append((cid, topic, text))

    embedded_pairs: set[tuple[str, str]] = set()
    touched_topics: set[str] = set()
    for model, items in by_model.items():
        unique_chunks = list(dict.fromkeys((cid, text) for cid, _, text in items))
        emb = embedder_factory(model)
        vecs = emb.embed([text for _, text in unique_chunks])
        del emb
        free_gpu()
        vec_map = {cid: vec for (cid, _), vec in zip(unique_chunks, vecs)}
        with conn.transaction():
            for cid, vec in vec_map.items():
                conn.execute(
                    "INSERT INTO chunk_embeddings (chunk_id, model, embedding) VALUES (%s, %s, %s::vector) "
                    "ON CONFLICT (chunk_id, model) DO UPDATE SET embedding = EXCLUDED.embedding, created_at = now()",
                    (cid, model, vector_to_pg(vec)),
                )
                embedded_pairs.add((cid, model))
            for cid, topic, _ in items:
                conn.execute(
                    "INSERT INTO kb_group_chunks (topic, chunk_id, position) "
                    "SELECT %s, %s, COALESCE((SELECT max(position) + 1 FROM kb_group_chunks WHERE topic = %s), 0) "
                    "ON CONFLICT (topic, chunk_id) DO NOTHING",
                    (topic, cid, topic),
                )
                touched_topics.add(topic)
    return {"embedded": len(embedded_pairs), "topics": sorted(touched_topics)}


def activate_chunk(conn, chunk_id: str, topics: list[str], retriever=None) -> dict:
    """Duyệt một đoạn tri thức (`status = 'active'`, cập nhật `topics`). Nếu có `retriever` thật thì nhúng vector,
    cập nhật `chunk_embeddings` + `kb_group_chunks` trong cùng transaction rồi làm mới chỉ mục BM25 của nhóm."""
    row = conn.execute("SELECT chunk_id, embed_text, status FROM dental_clinic_knowledge WHERE chunk_id = %s",
                       (chunk_id,)).fetchone()
    if row is None:
        raise KeyError(chunk_id)
    embed_text = row["embed_text"] if isinstance(row, dict) else row[1]

    vectors_by_topic: dict[str, tuple[str, np.ndarray]] = {}
    if retriever is not None and hasattr(retriever, "_embedder") and hasattr(retriever, "model_for"):
        for topic in topics:
            model = retriever.model_for(topic)
            vec = retriever._embedder(model).embed([embed_text])[0]
            vectors_by_topic[topic] = (model, vec)

    with conn.transaction():
        conn.execute("UPDATE dental_clinic_knowledge SET status = 'active', topics = %s WHERE chunk_id = %s",
                     (topics, chunk_id))
        if vectors_by_topic:
            for topic, (model, vec) in vectors_by_topic.items():
                conn.execute(
                    "INSERT INTO chunk_embeddings (chunk_id, model, embedding) VALUES (%s, %s, %s::vector) "
                    "ON CONFLICT (chunk_id, model) DO UPDATE SET embedding = EXCLUDED.embedding, created_at = now()",
                    (chunk_id, model, vector_to_pg(vec)),
                )
                conn.execute(
                    "INSERT INTO kb_group_chunks (topic, chunk_id, position) "
                    "SELECT %s, %s, COALESCE((SELECT max(position) + 1 FROM kb_group_chunks WHERE topic = %s), 0) "
                    "ON CONFLICT (topic, chunk_id) DO NOTHING",
                    (topic, chunk_id, topic),
                )

    if vectors_by_topic and hasattr(retriever, "invalidate_group"):
        for topic in topics:
            retriever.invalidate_group(topic)
    return {"chunk_id": chunk_id, "status": "active", "topics": topics, "embedded": bool(vectors_by_topic)}


def retire_chunk(conn, chunk_id: str, retriever=None) -> dict:
    """Ngừng hiệu lực một đoạn (`status = 'retired'`). Trigger CSDL tự đánh dấu `stale` các `qa_entries` phụ thuộc."""
    row = conn.execute("SELECT chunk_id, topics FROM dental_clinic_knowledge WHERE chunk_id = %s",
                       (chunk_id,)).fetchone()
    if row is None:
        raise KeyError(chunk_id)
    topics = (row["topics"] if isinstance(row, dict) else row[1]) or []

    with conn.transaction():
        before = conn.execute(
            "SELECT count(*) FROM qa_entries e JOIN qa_entry_chunks c ON c.entry_id = e.id "
            "WHERE c.chunk_id = %s AND e.status = 'active'", (chunk_id,)).fetchone()
        stale_qa_count = before["count"] if isinstance(before, dict) else before[0]
        conn.execute("UPDATE dental_clinic_knowledge SET status = 'retired' WHERE chunk_id = %s", (chunk_id,))
        conn.execute("DELETE FROM kb_group_chunks WHERE chunk_id = %s", (chunk_id,))

    if retriever is not None and hasattr(retriever, "invalidate_group"):
        for topic in topics:
            retriever.invalidate_group(topic)
        if not topics:
            retriever.invalidate_group()
    return {"chunk_id": chunk_id, "status": "retired", "topics": topics, "stale_qa_count": int(stale_qa_count)}
