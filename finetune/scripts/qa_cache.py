"""
Cache hỏi đáp trên PostgreSQL + pgvector cho luồng Agentic RAG nha khoa (lược đồ: init.sql ở gốc repo).

Vị trí trong luồng (phương án "ROUTE trước, cache sau"):
    câu hỏi -> (1) ROUTE -> safety khác 'none' hoặc scope không trả lời được: kịch bản an toàn, KHÔNG tra cache
                         -> safety = 'none': tra cache, chỉ so với câu đã lưu cùng tập nhóm bệnh và cùng scope
                              hit  -> trả câu trả lời đã lưu (kèm nguồn)
                              miss -> Tool 1 / Tool 2 -> CHECK -> ANSWER -> lưu vào cache nếu đạt chuẩn
Chuẩn để lưu: CHECK = sufficient, câu trả lời cuối qua 100% luật ANSWER, có ít nhất một nguồn (DB tự ép bằng
CHECK constraint, xem chk_qae_active_quality).

Tra cache hai mức trong một lần gọi hàm SQL qa_cache_lookup():
    Mức 1 (exact)   : sha256 của câu hỏi đã chuẩn hóa.
    Mức 2 (semantic): cosine giữa vector câu hỏi mới và các câu đã lưu, quét chính xác trong phân vùng cùng nhóm
                      bệnh / scope / mô hình nhúng; hit khi cosine >= ngưỡng và tập guard_tokens trùng hẳn.

Module độc lập, chỉ cần `psycopg` (v3) và numpy; không import benchmark_system để dùng được ở cả notebook molab và
laptop. Hàm nhúng do nơi gọi truyền vào (`embed_fn`), nên đổi mô hình nhúng không cần sửa file này.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

# ---------------------------------------------------------------- chuẩn hóa câu hỏi

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize_question(text: str) -> str:
    """NFC, chữ thường, bỏ dấu câu, gộp khoảng trắng. Giữ dấu tiếng Việt ("răng" khác "rang")."""
    text = unicodedata.normalize("NFC", text or "").lower()
    text = _PUNCT.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def question_hash(norm: str) -> str:
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


# Từ khóa làm đổi bản chất câu hỏi dù vector vẫn rất gần ("đau răng nên làm gì" và "bà bầu đau răng nên làm gì").
# Semantic hit chỉ hợp lệ khi tập guard_tokens của hai câu trùng hẳn. Từ điển cố ý ngắn, mở rộng dần từ qa_lookup_log.
GUARD_TERMS = {
    "mang-thai": r"mang thai|có thai|có bầu|bà bầu|đang bầu|thai kỳ|thai phụ",
    "cho-con-bu": r"cho con bú|đang cho bú|cho bé bú",
    "tre-em": r"trẻ em|trẻ nhỏ|em bé|\bbé\b|con tôi|con em|con mình|răng sữa",
    "neu-tuoi": r"\b\d{1,3} tuổi\b",  # câu nêu tuổi cụ thể không dùng chung câu trả lời với câu không nêu tuổi
    "nguoi-cao-tuoi": r"người già|cao tuổi|người lớn tuổi|ông bà",
    "tieu-duong": r"tiểu đường|đái tháo đường",
    "tim-mach": r"bệnh tim|tim mạch|huyết áp|van tim|stent",
    "chong-dong": r"chống đông|warfarin|aspirin|clopidogrel",
    "di-ung": r"dị ứng",
    "nieng-rang": r"niềng|mắc cài|chỉnh nha",
    "implant": r"implant|cấy ghép|trồng răng",
    "rang-khon": r"răng khôn|răng số 8",
}
_GUARD_RE = {k: re.compile(v, re.I) for k, v in GUARD_TERMS.items()}
# tên thuốc: mỗi thuốc là một guard riêng (hỏi về amoxicillin khác hỏi về ibuprofen)
DRUGS = ["amoxicillin", "augmentin", "metronidazole", "clindamycin", "azithromycin", "spiramycin", "ibuprofen",
         "paracetamol", "acetaminophen", "chlorhexidine", "fluoride", "lidocaine", "articaine", "doxycycline",
         "tetracycline", "cephalexin", "prednisolone", "dexamethasone"]
_DRUG_RE = re.compile(r"\b(" + "|".join(DRUGS) + r")\b", re.I)


def guard_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text or "")
    found = {k for k, rx in _GUARD_RE.items() if rx.search(text)}
    found |= {m.lower() for m in _DRUG_RE.findall(text)}
    return sorted(found)


def to_vector(vec: np.ndarray) -> str:
    """Chuỗi '[x1,x2,...]' để ép kiểu ::vector, không cần gói pgvector-python."""
    return "[" + ",".join(f"{float(x):.6f}" for x in np.asarray(vec, dtype=np.float32).ravel()) + "]"


# ---------------------------------------------------------------- kết nối và lược đồ


def connect(dsn: str):
    import psycopg
    # connect_timeout: DB ở xa (qua tunnel) mà tunnel đã tắt thì báo lỗi sau 15 giây thay vì treo
    return psycopg.connect(dsn, autocommit=True, connect_timeout=15)


def ensure_schema(conn, init_sql: Path) -> bool:
    """Chạy init.sql nếu DB chưa có bảng cache. Trả True nếu vừa tạo mới. DB còn lược đồ cũ (trước khi cache
    chuyển ra sau ROUTE, chưa có cột route_scope) thì dừng và báo, không tự xóa dữ liệu."""
    exists = conn.execute("SELECT to_regclass('public.qa_entries') IS NOT NULL").fetchone()[0]
    if exists:
        new = conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                           "AND table_name = 'qa_entries' AND column_name = 'route_scope'").fetchone()
        if not new:
            raise RuntimeError("DB đang dùng lược đồ cũ (qa_entries chưa có route_scope). Tạo lại DB bằng init.sql "
                               "mới, vd. với Docker: docker compose down -v && docker compose up -d (xóa dữ liệu cũ)")
        return False
    conn.execute(Path(init_sql).read_text(encoding="utf-8"))
    return True


def load_chunks(conn, chunk_files: Iterable[Path]) -> int:
    """Nạp các đoạn tài liệu (chunks.jsonl của từng nhóm bệnh) vào dental_clinic_knowledge, bỏ qua đoạn đã có.
    Cần để qa_entry_chunks trỏ được tới chunk nguồn (khóa ngoại) và để trigger 'stale' hoạt động. Trả số dòng mới."""
    cols = "chunk_id, source, lang, title, heading, text, embed_text, topics, metadata"
    seen = set()
    with conn.transaction():
        # COPY vào bảng tạm rồi INSERT ... ON CONFLICT: nhanh hơn nhiều so với INSERT từng dòng
        conn.execute("CREATE TEMP TABLE _chunks_in (chunk_id text, source text, lang text, title text, heading text, "
                     "text text, embed_text text, topics text[], metadata jsonb) ON COMMIT DROP")
        with conn.cursor() as cur, cur.copy(f"COPY _chunks_in ({cols}) FROM STDIN") as copy:
            for path in chunk_files:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        c = json.loads(line)
                        if c["id"] in seen:  # một đoạn có thể nằm trong nhiều nhóm bệnh
                            continue
                        seen.add(c["id"])
                        topics = c.get("topics") or ([c["disease_group"]] if c.get("disease_group") else [])
                        meta = {k: c.get(k) for k in ("url", "doc_id", "license", "hash") if c.get(k) is not None}
                        copy.write_row((c["id"], c.get("source") or "unknown", c.get("lang") or "vi", c.get("title"),
                                        c.get("heading"), c["text"], c.get("embed_text") or c["text"], topics,
                                        json.dumps(meta, ensure_ascii=False)))
        added = conn.execute(f"INSERT INTO dental_clinic_knowledge ({cols}) SELECT {cols} FROM _chunks_in "
                             "ON CONFLICT (chunk_id) DO NOTHING").rowcount
    return added


# ---------------------------------------------------------------- cache

# embed_fn(text, groups) -> (vector đã chuẩn hóa độ dài 1, tên mô hình) hoặc None nếu không nhúng được câu này
EmbedFn = Callable[[str, list[str]], "tuple[np.ndarray, str] | None"]

CACHEABLE_SCOPES = ("in_kb", "dental_out_of_kb")
SOURCE_FIELDS = ("id", "tool", "group", "lang", "src", "title", "url")


class QACache:
    def __init__(self, conn, embed_fn: EmbedFn, pipeline_version: str, threshold: float = 0.95, k: int = 5,
                 tool2_ttl_days: int = 30):
        self.conn, self.embed_fn, self.pipeline_version = conn, embed_fn, pipeline_version
        self.threshold, self.k, self.tool2_ttl_days = threshold, k, tool2_ttl_days

    @staticmethod
    def applicable(route: dict) -> bool:
        """Chỉ câu hỏi lành tính và trong phạm vi trả lời được mới đi qua cache."""
        return route.get("safety") == "none" and route.get("scope") in CACHEABLE_SCOPES

    def _key(self, question: str, route: dict) -> dict:
        norm = normalize_question(question)
        topics = sorted(route.get("groups") or [])
        emb = self.embed_fn(norm, topics)
        return {"norm": norm, "hash": question_hash(norm), "topics": topics, "scope": route.get("scope"),
                "guard": guard_tokens(question), "vec": None if emb is None else emb[0],
                "model": None if emb is None else emb[1]}

    def lookup(self, question: str, route: dict) -> dict:
        """Trả {"decision", "similarity", "reply", "used", "entry_id", ...}; reply = None nếu không dùng được cache."""
        t0 = time.perf_counter()
        if not self.applicable(route):
            return {"decision": "not_applicable", "reply": None}
        key = self._key(question, route)
        if key["vec"] is None:  # không có mô hình nhúng cho câu này: chỉ còn exact match
            vec, model = np.zeros(1024, dtype=np.float32), "__none__"
        else:
            vec, model = key["vec"], key["model"]
        rows = self.conn.execute(
            "SELECT entry_id, question_id, decision, similarity "
            "FROM qa_cache_lookup(%s::text, %s::vector, %s::text, %s::text[], %s::text, %s::text[], %s::real, %s::int)",
            (key["hash"], to_vector(vec), model, key["topics"], key["scope"], key["guard"], self.threshold,
             self.k)).fetchall()
        decision, best = (rows[0][2], rows[0]) if rows else ("miss", None)
        out = {"decision": decision, "similarity": None if best is None else round(float(best[3]), 4),
               "question_id": None if best is None else best[1], "model": key["model"], "topics": key["topics"],
               "guard": key["guard"], "reply": None, "used": [], "entry_id": None}
        if decision in ("hit_exact", "hit_semantic"):
            entry = self.conn.execute("SELECT answer_text, sources FROM qa_entries WHERE id = %s",
                                      (best[0],)).fetchone()
            out.update(entry_id=best[0], reply=entry[0], used=entry[1])
            if decision == "hit_semantic":
                matched = self.conn.execute("SELECT question_raw FROM qa_questions WHERE id = %s",
                                            (best[1],)).fetchone()
                out["matched_question"] = matched[0] if matched else None
        out["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        self.conn.execute(
            "INSERT INTO qa_lookup_log (question_norm, topics, route_scope, embedding_model, decision, "
            "best_question_id, best_similarity, guard_tokens, latency_ms) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (key["norm"], key["topics"], key["scope"], key["model"], decision, out["question_id"], out["similarity"],
             key["guard"], out["latency_ms"]))
        return out

    def save(self, question: str, route: dict, reply: str, used: list[dict], verdict: str,
             rule_results: dict) -> dict:
        """Lưu câu trả lời mới. Trả {"saved": bool, "reason"/"entry_id"}. Không ném lỗi khi không đạt chuẩn."""
        if not self.applicable(route):
            return {"saved": False, "reason": "not_applicable"}
        if verdict != "sufficient" or not used:
            return {"saved": False, "reason": f"verdict={verdict}, sources={len(used)}"}
        rules_passed = all(rule_results.values())
        if not rules_passed:
            return {"saved": False, "reason": "rules_failed: " + ",".join(k for k, v in rule_results.items() if not v)}
        key = self._key(question, route)
        if key["vec"] is None:
            return {"saved": False, "reason": "no_embedding_model"}
        sources = [{**{k: p.get(k) for k in SOURCE_FIELDS}, "text": (p.get("text") or "")[:300]} for p in used]
        tools = sorted({p.get("tool") for p in used if p.get("tool")})
        route_json = {k: route.get(k) for k in ("safety", "scope", "groups", "tools", "query_vi", "query_en")}
        with self.conn.transaction():
            # câu này đã có (hai phiên cùng hỏi): không ghi lại
            if self.conn.execute("SELECT 1 FROM qa_questions WHERE norm_hash = %s", (key["hash"],)).fetchone():
                return {"saved": False, "reason": "duplicate"}
            entry_id = self.conn.execute(
                "INSERT INTO qa_entries (answer_text, topics, route_scope, tools_used, sources, route_output, "
                "check_verdict, rules_passed, rule_results, pipeline_version, expires_at) "
                "VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb, %s, "
                "CASE WHEN %s THEN now() + make_interval(days => %s) END) RETURNING id",
                (reply, key["topics"], key["scope"], tools, json.dumps(sources, ensure_ascii=False),
                 json.dumps(route_json, ensure_ascii=False), verdict, rules_passed, json.dumps(rule_results),
                 self.pipeline_version, "tool2" in tools, self.tool2_ttl_days)).fetchone()[0]
            self.conn.execute(
                "INSERT INTO qa_questions (entry_id, question_raw, question_norm, norm_hash, embedding, "
                "embedding_model, guard_tokens, is_canonical) VALUES (%s, %s, %s, %s, %s::vector, %s, %s, true)",
                (entry_id, question, key["norm"], key["hash"], to_vector(key["vec"]), key["model"], key["guard"]))
            # chỉ đoạn Tool 1 đã có trong kho mới liên kết được (khóa ngoại); đoạn Tool 2 nằm trong `sources`
            for pos, p in enumerate(used, 1):
                if p.get("tool") == "tool1":
                    self.conn.execute(
                        "INSERT INTO qa_entry_chunks (entry_id, chunk_id, position) SELECT %s, %s, %s "
                        "WHERE EXISTS (SELECT 1 FROM dental_clinic_knowledge WHERE chunk_id = %s) "
                        "ON CONFLICT DO NOTHING", (entry_id, p["id"], pos, p["id"]))
        return {"saved": True, "entry_id": entry_id}

    def stats(self) -> dict:
        row = self.conn.execute(
            "SELECT (SELECT count(*) FROM qa_entries WHERE status = 'active'), "
            "(SELECT count(*) FROM qa_questions WHERE is_active), "
            "(SELECT count(*) FROM dental_clinic_knowledge)").fetchone()
        return {"entries": row[0], "questions": row[1], "chunks": row[2]}
