"""Nạp chunk và vector vào PostgreSQL + pgvector (schema: init.sql ở thư mục gốc, chạy bằng docker-compose.yml).

    python -m dental_data.finetune.load_db --group all                  # chunk + vector bge-m3
    python -m dental_data.finetune.load_db --group all --model bge-m3 --skip-chunks
    python -m dental_data.finetune.load_db --dry-run --group all        # chỉ kiểm tra, không kết nối CSDL

Hai bước, đều ghi đè được (chạy lại không tạo bản trùng):
1. dental_clinic_knowledge: mỗi chunk một dòng (theo chunk_id). `topics` là các nhóm mà <nhóm>/chunks.jsonl chứa chunk,
   tức đúng kho đã dùng để sinh câu hỏi, đào negative và đánh giá mô hình của nhóm; lọc `'<nhóm>' = ANY(topics)` khi tìm
   kiếm cho ra đúng kho đó. Nhãn bệnh gốc của chunk (trường `topics` trong chunks.jsonl, mọi bệnh được nhắc tới) giữ ở
   metadata.topic_tags. Nạp lại một nhóm thì `topics` của nhóm đó được tính lại (thêm chunk mới vào nhóm, gỡ nhóm khỏi
   chunk không còn trong file); nhóm không nạp lần này giữ nguyên.
2. chunk_embeddings: vector của chunk trong <out-dir>/emb/<mô hình>/ (lệnh encode của negatives), cột
   model = tên mô hình. Chỉ nạp vector có hash văn bản khớp embed_text hiện tại của chunk; vector cũ (chunk đã đổi nội
   dung) hay chunk chưa có vector được báo lại. Tạo chỉ mục HNSW riêng của mô hình nếu chưa có.

Kết nối (tham số dòng lệnh > biến môi trường / data_pipeline/.env > .env ở thư mục gốc, cũng là file docker-compose
đọc > mặc định của docker-compose.yml):
    --dsn DATABASE_URL, hoặc POSTGRES_HOST (localhost), POSTGRES_PORT (5432), POSTGRES_DB (dental_rag),
    POSTGRES_USER (postgres), POSTGRES_PASSWORD (postgres123)
"""
import argparse
import os
import re

import numpy as np
from dotenv import load_dotenv

from ..settings import ROOT
from ..storage import setup_console
from .negatives import MODEL, VectorStore, embed_text, emb_dir, text_hash
from .queries import DISEASE_GROUPS, Paths, load_chunks

load_dotenv(ROOT.parent / ".env")  # .env của docker-compose (POSTGRES_*); không ghi đè biến đã có ở data_pipeline/.env

DIM = 1024  # vector(1024) trong init.sql
META_FIELDS = ("doc_id", "url", "lang", "license", "chars", "hash")


def chunk_rows(paths: Paths, groups: list[str]) -> dict[str, dict]:
    """Dòng của bảng dental_clinic_knowledge, theo chunk_id; `topics` là các nhóm (trong `groups`) có file chứa chunk."""
    rows: dict[str, dict] = {}
    for g in groups:
        for c in load_chunks(paths, g):
            r = rows.get(c["id"])
            if r is None:
                rows[c["id"]] = r = {
                    "chunk_id": c["id"], "source": c["source"], "title": c.get("title"), "heading": c.get("heading"),
                    "text": c["text"], "embed_text": embed_text(c), "topics": set(),
                    "metadata": {k: c[k] for k in META_FIELDS if c.get(k) is not None}
                    | {"topic_tags": sorted(c.get("topics") or [])}}
            r["topics"].add(g)
    return rows


def embedding_rows(rows: dict[str, dict], store: VectorStore) -> tuple[list[tuple[str, np.ndarray]], list[str], list[str]]:
    """(chunk_id, vector) nạp được; chunk chưa có vector; chunk có vector cũ (văn bản đã đổi kể từ lúc encode)."""
    ok, missing, stale = [], [], []
    for cid, r in rows.items():
        i = store.pos.get(cid)
        if i is None:
            missing.append(cid)
        elif store.hashes[i] != text_hash(r["embed_text"]):
            stale.append(cid)
        else:
            ok.append((cid, store.vecs[i]))
    return ok, missing, stale


def vector_literal(v: np.ndarray) -> str:
    """Dạng văn bản của kiểu vector trong pgvector: [0.1,0.2,...]."""
    return "[" + ",".join(f"{x:.8g}" for x in v.tolist()) + "]"


def index_name(model: str) -> str:
    return "idx_chunk_emb_" + re.sub(r"\W+", "_", model).strip("_").lower()


def dsn_from_env() -> str:
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    env = {"host": ("POSTGRES_HOST", "localhost"), "port": ("POSTGRES_PORT", "5432"),
           "dbname": ("POSTGRES_DB", "dental_rag"), "user": ("POSTGRES_USER", "postgres"),
           "password": ("POSTGRES_PASSWORD", "postgres123")}
    return " ".join(f"{k}={os.getenv(name) or default}" for k, (name, default) in env.items())


# ---------- ghi vào CSDL ----------

def _check_schema(cur):
    for table in ("dental_clinic_knowledge", "chunk_embeddings"):
        cur.execute("SELECT to_regclass(%s)", (table,))
        if cur.fetchone()[0] is None:
            raise SystemExit(f"CSDL chưa có bảng {table}: tạo bằng init.sql (CSDL mới của docker compose tự chạy "
                             f"init.sql; CSDL cũ: `docker compose down -v` rồi `docker compose up -d`, lệnh này xóa "
                             f"dữ liệu cũ, hoặc chạy init.sql bằng psql)")


def load_chunks_db(cur, rows: dict[str, dict], groups: list[str]) -> int:
    from psycopg.types.json import Jsonb
    cur.execute("CREATE TEMP TABLE tmp_chunks (chunk_id text, source text, title text, heading text, text text, "
                "embed_text text, topics text[], metadata jsonb) ON COMMIT DROP")
    with cur.copy("COPY tmp_chunks FROM STDIN") as cp:
        for r in rows.values():
            cp.write_row((r["chunk_id"], r["source"], r["title"], r["heading"], r["text"], r["embed_text"],
                          sorted(r["topics"]), Jsonb(r["metadata"])))
    cur.execute("""
        INSERT INTO dental_clinic_knowledge AS k (chunk_id, source, title, heading, text, embed_text, topics, metadata)
        SELECT chunk_id, source, title, heading, text, embed_text, topics, metadata FROM tmp_chunks
        ON CONFLICT (chunk_id) DO UPDATE SET
            source = EXCLUDED.source, title = EXCLUDED.title, heading = EXCLUDED.heading, text = EXCLUDED.text,
            embed_text = EXCLUDED.embed_text, metadata = EXCLUDED.metadata,
            topics = ARRAY(SELECT t FROM unnest(k.topics) AS t WHERE t <> ALL (%(groups)s)
                           UNION SELECT unnest(EXCLUDED.topics) ORDER BY 1)""", {"groups": groups})
    n = cur.rowcount
    # chunk không còn trong file của nhóm đang nạp: gỡ nhóm đó khỏi topics
    cur.execute("""
        UPDATE dental_clinic_knowledge AS k SET topics = ARRAY(SELECT t FROM unnest(k.topics) AS t
                                                            WHERE t <> ALL (%(groups)s) ORDER BY t)
        WHERE k.topics && %(groups)s::text[] AND NOT EXISTS (SELECT 1 FROM tmp_chunks c WHERE c.chunk_id = k.chunk_id)""",
                {"groups": groups})
    return n


def load_embeddings_db(cur, model: str, items: list[tuple[str, np.ndarray]]) -> int:
    from psycopg import sql
    cur.execute(f"CREATE TEMP TABLE tmp_emb (chunk_id text, embedding vector({DIM})) ON COMMIT DROP")
    with cur.copy("COPY tmp_emb FROM STDIN") as cp:
        for cid, v in items:
            cp.write_row((cid, vector_literal(v)))
    cur.execute("""
        INSERT INTO chunk_embeddings (chunk_id, model, embedding)
        SELECT chunk_id, %s, embedding FROM tmp_emb JOIN dental_clinic_knowledge USING (chunk_id)
        ON CONFLICT (chunk_id, model) DO UPDATE SET embedding = EXCLUDED.embedding, created_at = now()""", (model,))
    n = cur.rowcount
    cur.execute(sql.SQL("CREATE INDEX IF NOT EXISTS {} ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) "
                        "WHERE model = {}").format(sql.Identifier(index_name(model)), sql.Literal(model)))
    return n


def run(paths: Paths, groups: list[str], model: str, dsn: str | None, skip_chunks: bool, dry_run: bool):
    rows = chunk_rows(paths, groups)
    d = emb_dir(paths, model)
    store = VectorStore(d, "chunks")
    if store.vecs and len(store.vecs[0]) != DIM:
        raise SystemExit(f"vector của {model} có {len(store.vecs[0])} chiều, bảng chunk_embeddings cần {DIM}")
    items, missing, stale = embedding_rows(rows, store)
    print(f"load_db [{', '.join(groups)}]: {len(rows)} chunk; vector {model}: {len(items)} nạp được, "
          f"{len(missing)} chưa có, "
          f"{len(stale)} cũ (văn bản đã đổi) <- {d}")
    if missing:
        print(f"  ! {len(missing)} chunk chưa có vector (ví dụ {missing[0]}): chạy encode của negatives")
    if stale:
        print(f"  ! {len(stale)} chunk đổi văn bản từ lúc encode (ví dụ {stale[0]}): chạy lại encode để mã hóa lại")
    if dry_run:
        return
    import psycopg
    with psycopg.connect(dsn or dsn_from_env()) as conn, conn.cursor() as cur:
        _check_schema(cur)
        if not skip_chunks:
            print(f"  dental_clinic_knowledge: ghi {load_chunks_db(cur, rows, groups)} chunk")
        if items:
            n = load_embeddings_db(cur, model, items)
            print(f"  chunk_embeddings (model = {model}): ghi {n} vector, chỉ mục {index_name(model)}")
            if n < len(items):  # chỉ xảy ra với --skip-chunks
                print(f"  ! {len(items) - n} vector bỏ qua vì chunk chưa có trong dental_clinic_knowledge "
                      f"(chạy lại không có --skip-chunks)")
        cur.execute("SELECT count(*) FROM chunk_embeddings WHERE model = %s", (model,))
        print(f"  CSDL hiện có {cur.fetchone()[0]} vector của {model}")


def main():
    setup_console()
    p = argparse.ArgumentParser(prog="python -m dental_data.finetune.load_db")
    p.add_argument("--data-dir", help="thư mục chứa <nhóm>/chunks.jsonl (mặc định: $FINETUNE_DATA_DIR "
                                      "hoặc data/chunk_data/)")
    p.add_argument("--chunks", help="file chunks.jsonl của nhóm, thay cho --data-dir (chỉ với một nhóm)")
    p.add_argument("--out-dir", help="thư mục kết quả chứa emb/<mô hình>/ (mặc định: $FINETUNE_OUT_DIR "
                                     "hoặc data/finetune/)")
    p.add_argument("--group", required=True, choices=DISEASE_GROUPS + ["all"], help="nhóm bệnh (all: mọi nhóm)")
    p.add_argument("--model", default=MODEL, help=f"tên mô hình, cũng là giá trị cột model (mặc định {MODEL})")
    p.add_argument("--dsn", help="chuỗi kết nối PostgreSQL (mặc định: $DATABASE_URL hoặc các biến POSTGRES_*)")
    p.add_argument("--skip-chunks", action="store_true", help="chỉ nạp vector (chunk đã có trong CSDL)")
    p.add_argument("--dry-run", action="store_true", help="chỉ đếm và kiểm tra, không ghi vào CSDL")
    args = p.parse_args()
    groups = DISEASE_GROUPS if args.group == "all" else [args.group]
    if args.chunks and len(groups) > 1:
        raise SystemExit("--chunks chỉ dùng với một nhóm (--group <nhóm>)")
    run(Paths.resolve(args.data_dir, args.out_dir, args.chunks), groups, args.model, args.dsn, args.skip_chunks,
        args.dry_run)


if __name__ == "__main__":
    main()
