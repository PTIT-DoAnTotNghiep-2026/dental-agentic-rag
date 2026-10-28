"""Nạp CSDL: gộp topics của chunk thuộc nhiều nhóm, chỉ nạp vector khớp văn bản hiện tại, định dạng vector pgvector.
Chỉ kiểm tra phần chuẩn bị dữ liệu (không cần PostgreSQL)."""
import numpy as np

from dental_data.finetune import load_db, negatives, queries
from dental_data.storage import write_jsonl


def chunk(id, text, topics=()):
    return {"id": id, "doc_id": id.split("#")[0], "source": "x", "title": "T", "heading": "H", "text": text,
            "embed_text": f"T > H\n{text}", "lang": "vi", "url": "u", "topics": list(topics), "chars": len(text)}


def test_chunk_and_embedding_rows(tmp_path):
    write_jsonl(tmp_path / "data" / "sau-rang" / "chunks.jsonl",
                [chunk("a#0", "một", ["sau-rang"]), chunk("b#0", "hai", ["hoi-mieng"])])
    write_jsonl(tmp_path / "data" / "e-buot" / "chunks.jsonl", [chunk("a#0", "một"), chunk("c#0", "ba")])
    p = queries.Paths.resolve(str(tmp_path / "data"), str(tmp_path / "out"))
    rows = load_db.chunk_rows(p, ["sau-rang", "e-buot"])
    # topics theo file nhóm chứa chunk, không theo nhãn gốc (nhãn gốc giữ ở metadata.topic_tags)
    assert rows["a#0"]["topics"] == {"sau-rang", "e-buot"} and rows["b#0"]["topics"] == {"sau-rang"}
    assert rows["b#0"]["metadata"]["topic_tags"] == ["hoi-mieng"]
    assert rows["a#0"]["metadata"] == {"doc_id": "a", "url": "u", "lang": "vi", "chars": 3, "topic_tags": ["sau-rang"]}

    store = negatives.VectorStore(tmp_path / "emb", "chunks")
    store.put("a#0", negatives.text_hash("T > H\nmột"), np.ones(4, np.float32))
    store.put("b#0", negatives.text_hash("T > H\nhai cũ"), np.ones(4, np.float32))
    ok, missing, stale = load_db.embedding_rows(rows, store)
    assert [cid for cid, _ in ok] == ["a#0"] and missing == ["c#0"] and stale == ["b#0"]


def test_vector_literal_and_index_name():
    assert load_db.vector_literal(np.array([0.5, -0.25, 2 ** -30], np.float32)) == "[0.5,-0.25,9.3132257e-10]"
    assert load_db.index_name("bge-m3") == "idx_chunk_emb_bge_m3"  # trùng tên chỉ mục trong init.sql
    assert load_db.index_name("bge-m3-ft-sau-rang") == "idx_chunk_emb_bge_m3_ft_sau_rang"
