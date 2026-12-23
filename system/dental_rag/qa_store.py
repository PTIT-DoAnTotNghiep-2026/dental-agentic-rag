"""
CSDL hỏi đáp trên PostgreSQL + pgvector cho luồng Agentic RAG nha khoa (lược đồ: init.sql ở gốc repo).

Vị trí trong luồng (phương án "ROUTE trước, tra CSDL hỏi đáp sau"):
    câu hỏi -> (1) ROUTE -> safety khác 'none' hoặc scope không trả lời được: kịch bản an toàn, KHÔNG tra CSDL hỏi đáp
                         -> safety = 'none': tra, chỉ so với câu đã lưu cùng tập nhóm bệnh, scope, tools, pipeline_version
                              hit  -> trả câu trả lời đã lưu (kèm nguồn)
                              miss -> Tool 1 / Tool 2 -> CHECK -> ANSWER -> lưu vào CSDL hỏi đáp nếu đạt chuẩn
Chuẩn để lưu: CHECK = sufficient, câu trả lời cuối qua 100% luật ANSWER, có ít nhất một nguồn (DB tự ép bằng
CHECK constraint, xem chk_qae_active_quality).

Tra CSDL hỏi đáp hai mức trong một lần gọi hàm SQL qa_store_lookup():
    Mức 1 (exact)   : sha256 của câu hỏi đã chuẩn hóa (chữ thường, NFC, bỏ dấu câu).
    Mức 2 (semantic): cosine giữa vector câu hỏi mới và các câu đã lưu, lọc cứng theo nhóm bệnh, guard_tokens,
                      intent cụ thể, attr_version và pipeline_version.
                      Hit khi cosine >= ngưỡng (mặc định 0.95).

Câu không có mô hình nhúng (vd. câu thuần về thuốc, ROUTE không gán nhóm bệnh) vẫn được lưu, với embedding_model =
NO_MODEL và vector 0: chỉ khớp được ở Mức 1.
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

from .config import VN_DRUG_TERMS, _fold_aligned, fold

# ---------------------------------------------------------------- thuộc tính câu hỏi

ATTR_VERSION = "attrs-v2"
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize_question(text: str) -> str:
    """NFC, chữ thường, bỏ dấu câu, gộp khoảng trắng. Giữ dấu tiếng Việt ("răng" khác "rang")."""
    text = unicodedata.normalize("NFC", text or "").lower()
    return _SPACES.sub(" ", _PUNCT.sub(" ", text)).strip()


_NW = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "nam": 5, "sau": 6, "bay": 7, "tam": 8, "chin": 9, "muoi": 10, "nua": 0.5}
_NUM = r"(?:\d+(?:[.,]\d+)?|" + "|".join(_NW) + r")"


def _num(s: str) -> str:
    s = s.replace(",", ".")
    v = _NW.get(s)
    if v is None:
        v = float(s)
    return str(int(v)) if float(v).is_integer() else str(v)


_DOSE_UNIT = r"(?:mg|mcg|ug|g|gam|ml|lit|vien|goi|giot|ong|muong|thia|nap|iu|%)"
DOSAGE_RE = re.compile(
    rf"(?<![a-z0-9]){_NUM}\s*{_DOSE_UNIT}(?![a-z0-9])"
    r"|(?<![a-z])(?:lieu|bao nhieu (?:mg|ml|vien|goi|giot|lan))(?![a-z])"
    rf"|{_NUM}\s*lan\s*(?:/|mot |moi |trong )\s*(?:ngay|tuan|thang)"
    r"|moi\s*\d+\s*gio", re.I)


# "liệu" (liệu có nên, vật liệu, liệu trình) bỏ dấu cũng thành "lieu" như "liều": loại ra trước khi so DOSAGE_RE.
# Câu gõ không dấu thì chỉ loại được các cụm cố định dưới đây; "lieu" đứng riêng vẫn tính là hỏi liều.
_NOT_DOSE_RE = re.compile(r"(?<![a-z])(?:(?:vat|tai|nguyen|du|chat|nhien) lieu|lieu (?:trinh|phap))(?![a-z])")


def has_strict_dosage(question: str) -> bool:
    """Bắt câu hỏi có số liều cụ thể hoặc hỏi cách dùng liều -> cấm tuyệt đối Semantic Match."""
    t = unicodedata.normalize("NFC", question or "").lower().replace("liệu", " ")
    return bool(DOSAGE_RE.search(_NOT_DOSE_RE.sub(" ", fold(t))))


_TIME = r"(ngay|tuan|thang|nam|gio|phut|tuoi)"
_RANGE_RE = re.compile(rf"(?<![a-z0-9])(\d+)\s*(?:-|–|den|toi)\s*(\d+)\s*{_TIME}(?![a-z])", re.I)
_TIME_RE = re.compile(rf"(?<![a-z0-9])({_NUM})\s*{_TIME}(?![a-z])", re.I)


def numeric_guards(question: str) -> set[str]:
    t, out = fold(question), set()

    def rng(m):
        out.add(f"{m.group(3)}-{m.group(1)}-{m.group(2)}")
        return " "

    t = _RANGE_RE.sub(rng, t)
    for m in _TIME_RE.finditer(t):
        out.add(f"{m.group(2)}-{_num(m.group(1))}")
    return out


# Các từ khóa canh gác có dấu: dùng kỹ thuật so khớp giữ dấu / chỉ nhận bản không dấu khi chính đoạn khớp trong câu
# gốc không có dấu (tương tự config.emergency_rule). Nhờ vậy:
# - tránh lỗi biên chuỗi con ("răng không" != "răng khôn", "răng sữa" != "răng sứ", "đạp xe" != "áp xe");
# - tránh bẫy bỏ dấu tiếng Việt ("bên trong răng" != "trồng răng", "răng bị bể" != "bé", "sót chân răng" != "sốt",
#   "còn tôi" != "con tôi", "răng mọc trễ" != "trẻ"), trong khi vẫn bắt đúng cả câu gõ không dấu!
GUARD_TERMS = {
    "mang-thai": r"\b(?:mang thai|có thai|có bầu|bà bầu|đang bầu|bầu|thai kỳ|thai phụ)\b",
    "cho-con-bu": r"\b(?:cho con bú|đang cho bú|cho bé bú)\b",
    "tre-em": r"\b(?:trẻ em|trẻ nhỏ|em bé|bé|trẻ|con (?:tôi|em|mình)|răng sữa|nhi khoa)\b",
    "nguoi-cao-tuoi": r"\b(?:người già|cao tuổi|người lớn tuổi|ông bà)\b",
    "tieu-duong": r"\b(?:tiểu đường|đái tháo đường)\b",
    "tim-mach": r"\b(?:bệnh tim|tim mạch|huyết áp|van tim|stent)\b",
    "chong-dong": r"\b(?:chống đông|warfarin|aspirin|clopidogrel)\b",
    "di-ung": r"\b(?:dị ứng)\b",
    "nieng-rang": r"\b(?:niềng|mắc cài|chỉnh nha|invisalign)\b",
    "implant": r"\b(?:implant|cấy ghép|trồng răng)\b",
    "phuc-hinh": r"\b(?:răng sứ|bọc răng|cầu răng|hàm giả)\b",
    "rang-khon": r"\b(?:răng khôn|răng số 8)\b",
    "hut-thuoc": r"\b(?:hút thuốc|thuốc lá)\b",
    "sau-thu-thuat": r"\b(?:sau (?:khi )?(?:nhổ|phẫu thuật|tiểu phẫu|cấy ghép|lấy cao)|nhổ răng)\b",
    "thuoc-chung": r"\b(?:thuốc|kháng sinh|giảm đau|viên uống|thuốc tê)\b",
    "trieu-chung-nang": r"\b(?:sốt|sưng|mủ|chảy máu|áp xe|chảy dịch|đau (?:nhiều|dữ dội|không chịu)|lan (?:xuống|lên))\b",
}
DRUGS = sorted({
    "amoxicillin", "augmentin", "metronidazole", "clindamycin", "azithromycin", "spiramycin", "ibuprofen",
    "paracetamol", "acetaminophen", "chlorhexidine", "fluoride", "lidocaine", "articaine", "doxycycline",
    "tetracycline", "cephalexin", "prednisolone", "dexamethasone", "diclofenac", "naproxen", "ketorolac",
    "nystatin", "povidone", "benzydamine", "ciprofloxacin", "erythromycin", "panadol", "efferalgan",
    "hapacol", "nurofen", "betadine", "eludril", "listerine", *VN_DRUG_TERMS,
}, key=lambda s: (-len(s), s))
_GUARD_RE = {k: (re.compile(v, re.I), re.compile(fold(v), re.I)) for k, v in GUARD_TERMS.items()}
_DRUG_RE = re.compile(r"\b(" + "|".join(re.escape(d) for d in DRUGS) + r")\b", re.I)


def _guard_matches(q_norm: str, q_low: str, q_folded_aligned: str, rx_acc: re.Pattern, rx_fold: re.Pattern) -> bool:
    if rx_acc.search(q_norm):
        return True
    for m in rx_fold.finditer(q_folded_aligned):
        if q_low[m.start():m.end()] == q_folded_aligned[m.start():m.end()]:
            return True
    return False


def guard_tokens(question: str) -> list[str]:
    q_norm = _SPACES.sub(" ", unicodedata.normalize("NFC", question or "")).strip()
    q_low = q_norm.lower()
    q_aligned = _fold_aligned(q_low)
    t = fold(q_norm)
    found = {k for k, (rx_acc, rx_fold) in _GUARD_RE.items()
             if _guard_matches(q_norm, q_low, q_aligned, rx_acc, rx_fold)}
    drugs_found = set(_DRUG_RE.findall(t))
    found |= drugs_found
    # Khi đã nêu rõ tên thuốc cụ thể (vd. "amoxicillin"), bỏ nhãn chung "thuoc-chung" để
    # "tác dụng phụ của thuốc amoxicillin" khớp được với "phản ứng phụ khi dùng amoxicillin"
    if drugs_found:
        found.discard("thuoc-chung")
    found |= numeric_guards(question)
    return sorted(found)


INTENT_PATTERNS = {
    "nguyen_nhan": r"\b(vi sao|tai sao|nguyen nhan|do dau|boi vi sao)\b",
    "xu_tri": r"\b(nen lam gi|phai lam gi|can lam gi|lam gi (de|cho)|lam sao|lam the nao|xu ly|xu tri|khac phuc|cach (giam|cam|lam diu))\b",
    "dieu_tri": r"\b(dieu tri|chua (the nao|sao|bang|benh)|phuong phap chua)\b",
    "phong_ngua": r"\b(phong ngua|ngan ngua|phong tranh|de khong bi|tranh bi)\b",
    "dau_hieu": r"\b(dau hieu|trieu chung|bieu hien|nhan biet|nhan ra)\b",
    "dinh_nghia": r"\b(la gi|la benh gi|nghia la gi|khai niem|the nao la)\b",
    "thoi_gian": r"\b(bao lau|may ngay|keo dai bao lau|khi nao (het|khoi)|bao gio (het|khoi))\b",
    "khi_nao_kham": r"\b(khi nao (nen|can|phai) (di )?(kham|gap)|nen (di )?kham khi nao|co can (di )?kham|nen di kham|bao gio (nen|can) (di )?kham)\b",
    "cho_phep": r"\b(duoc khong|co nen|co duoc|can khong|co sao khong|co hai|co an toan)\b",
    "tac_dung_phu": r"\b(tac dung phu|tuong tac|chong chi dinh|phan ung phu)\b",
    "cong_dung": r"\b(cong dung|tac dung (cua|gi)|dung de (lam gi|chua|dieu tri))\b",
}
_INTENT_RE = {k: re.compile(v, re.I) for k, v in INTENT_PATTERNS.items()}


def extract_intent(question: str) -> str:
    """Chỉ gán khi khớp đúng 1 nhãn; không khớp hoặc khớp >= 2 nhãn -> 'chua_phan_loai' (chỉ exact).
    Ngoại lệ phân giải đa nhãn tự nhiên:
    1. Nếu có 'dinh_nghia' cùng nhãn khác (do đuôi câu hỏi 'là gì', 'thế nào'): ưu tiên nhãn cụ thể.
    2. Nếu có 'dau_hieu' (do cụm triệu chứng 'khi cắn/nhai') cùng nhãn hành động ('xu_tri', 'dieu_tri',
       'nguyen_nhan', 'khi_nao_kham', 'phong_ngua'): ưu tiên nhãn hành động."""
    t = fold(normalize_question(question))
    hit = [k for k, rx in _INTENT_RE.items() if rx.search(t)]
    if len(hit) > 1 and "dinh_nghia" in hit:
        hit = [k for k in hit if k != "dinh_nghia"]
    if len(hit) > 1 and "dau_hieu" in hit and any(k in hit for k in ("xu_tri", "dieu_tri", "nguyen_nhan", "khi_nao_kham", "phong_ngua")):
        hit = [k for k in hit if k != "dau_hieu"]
    if len(hit) > 1 and "xu_tri" in hit and "phong_ngua" in hit:
        hit = [k for k in hit if k != "xu_tri"]
    return hit[0] if len(hit) == 1 else "chua_phan_loai"


_VI = re.compile("[ăâêôơưđàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]")


def lacks_diacritics(q: str) -> bool:
    """Phát hiện câu không dấu (dài >= 4 từ không có ký tự dấu tiếng Việt)."""
    q = unicodedata.normalize("NFC", (q or "").lower())
    return len(q.split()) >= 4 and not _VI.search(q)


PII_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|(?<!\d)(?:\+?84|0)[\s.-]?\d(?:[\s.-]?\d){8,9}(?!\d)|(?<!\d)\d{9,12}(?!\d)")


def question_hash(norm: str) -> str:
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def to_vector(vec: np.ndarray) -> str:
    """Chuỗi '[x1,x2,...]' để ép kiểu ::vector, không cần gói pgvector-python."""
    return "[" + ",".join(f"{float(x):.6f}" for x in np.asarray(vec, dtype=np.float32).ravel()) + "]"


# ---------------------------------------------------------------- kết nối và lược đồ


def connect(dsn: str):
    import psycopg
    # connect_timeout: DB ở xa (qua tunnel) mà tunnel đã tắt thì báo lỗi sau 15 giây thay vì treo
    return psycopg.connect(dsn, autocommit=True, connect_timeout=15)


def ensure_schema(conn, init_sql: Path) -> bool:
    """Chạy init.sql nếu DB chưa có bảng hỏi đáp. Trả True nếu vừa tạo mới. DB còn lược đồ cũ thì dừng và báo."""
    exists = conn.execute("SELECT to_regclass('public.qa_entries') IS NOT NULL").fetchone()[0]
    if exists:
        has_route_scope = conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                                       "AND table_name = 'qa_entries' AND column_name = 'route_scope'").fetchone()
        has_attr_ver = conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                                    "AND table_name = 'qa_questions' AND column_name = 'attr_version'").fetchone()
        has_lookup = conn.execute("SELECT 1 FROM pg_proc WHERE proname = 'qa_store_lookup'").fetchone()
        if not (has_route_scope and has_attr_ver and has_lookup):
            raise RuntimeError("DB đang dùng lược đồ cũ (thiếu route_scope, attr_version hoặc hàm qa_store_lookup). "
                               "Tạo lại DB bằng init.sql "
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
        conn.execute("CREATE TEMP TABLE _chunks_in (chunk_id text, source text, lang text, title text, heading text, "
                     "text text, embed_text text, topics text[], metadata jsonb) ON COMMIT DROP")
        with conn.cursor() as cur, cur.copy(f"COPY _chunks_in ({cols}) FROM STDIN") as copy:
            for path in chunk_files:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        c = json.loads(line)
                        if c["id"] in seen:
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


# ---------------------------------------------------------------- CSDL hỏi đáp

EmbedFn = Callable[[str, list[str]], "tuple[np.ndarray, str] | None"]
STORABLE_SCOPES = ("in_kb", "dental_out_of_kb")
SOURCE_FIELDS = ("id", "tool", "group", "lang", "src", "title", "url")
EMB_DIM = 1024          # số chiều cột qa_questions.embedding
NO_MODEL = "__none__"   # embedding_model của câu không có vector: chỉ khớp exact
PII_PLACEHOLDER = "[pii]"


class _NotSaved(Exception):
    pass


class QAStore:
    """CSDL hỏi đáp an toàn: exact match băm chuỗi + semantic match qua cổng lọc thuộc tính có cấu trúc."""

    def __init__(self, conn, embed_fn: EmbedFn, pipeline_version: str, threshold: float = 0.95, k: int = 5,
                 tool2_ttl_days: int = 30, default_ttl_days: int = 180,
                 require_chunk_link: bool = True):
        self.conn, self.embed_fn, self.pipeline_version = conn, embed_fn, pipeline_version
        self.threshold, self.k, self.tool2_ttl_days = threshold, k, tool2_ttl_days
        self.default_ttl_days, self.require_chunk_link = default_ttl_days, require_chunk_link

    @staticmethod
    def applicable(route: dict) -> bool:
        """Chỉ câu hỏi lành tính và trong phạm vi trả lời được mới đi qua CSDL hỏi đáp."""
        return (route.get("safety") == "none" and route.get("scope") in STORABLE_SCOPES
                and not route.get("parse_error"))

    @staticmethod
    def bypass_reason(question: str) -> str | None:
        """Kiểm tra lý do bypass: có liều thuốc cụ thể hoặc chứa thông tin cá nhân."""
        if has_strict_dosage(question):
            return "dosage"
        if PII_RE.search(question):
            return "pii"
        return None

    def _semantic_off_reason(self, question: str, topics: list[str]) -> str | None:
        if not topics:
            return "empty_topics"  # câu thuốc / ngoài kho: chỉ khớp chính xác giai đoạn đầu
        if lacks_diacritics(question):
            return "no_diacritics"
        return None

    def _log(self, key: dict, decision: str, out: dict, note: str | None = None):
        self.conn.execute(
            "INSERT INTO qa_lookup_log (question_norm, topics, route_scope, intent, embedding_model, decision, "
            "best_question_id, best_similarity, guard_tokens, latency_ms, note) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (key["norm"], key["topics"], key["scope"], key["intent"], key["model"], decision, out.get("question_id"),
             out.get("similarity"), key["guard"], out.get("latency_ms"), note))

    def lookup(self, question: str, route: dict) -> dict:
        t0 = time.perf_counter()
        if not self.applicable(route):
            return {"decision": "not_applicable", "reply": None}
        norm = normalize_question(question)
        key = {"norm": norm, "hash": question_hash(norm), "topics": sorted(route.get("groups") or []),
               "scope": route.get("scope"), "tools": sorted(route.get("tools") or []),
               "guard": guard_tokens(question), "intent": extract_intent(question), "model": None}
        out = {"decision": "miss", "similarity": None, "question_id": None, "reply": None, "used": [],
               "entry_id": None, "topics": key["topics"], "guard": key["guard"], "intent": key["intent"]}
        why = self.bypass_reason(question)
        if why:  # liều thuốc / thông tin cá nhân: không tra, không lưu
            out.update(decision="bypass", latency_ms=int((time.perf_counter() - t0) * 1000), note=why)
            # câu có thông tin cá nhân: nhật ký chỉ ghi quyết định, không ghi nội dung câu hỏi
            self._log({**key, "norm": PII_PLACEHOLDER} if why == "pii" else key, "bypass", out, why)
            return out

        off = self._semantic_off_reason(question, key["topics"])
        emb = None if off else self.embed_fn(norm, key["topics"])
        if emb is None:
            vec, model, allow = np.zeros(EMB_DIM, dtype=np.float32), NO_MODEL, False
            off = off or "no_embedding_model"
        else:
            (vec, model), allow = emb, True
        key["model"] = None if emb is None else model

        row = self.conn.execute(
            "SELECT entry_id, question_id, decision, similarity FROM qa_store_lookup(%s::text, %s::vector, %s::text, "
            "%s::text[], %s::text, %s::text[], %s::text[], %s::text, %s::text, %s::text, %s::boolean, %s::real)",
            (key["hash"], to_vector(vec), model, key["topics"], key["scope"], key["tools"], key["guard"],
             key["intent"], ATTR_VERSION, self.pipeline_version, allow, self.threshold)).fetchone()

        decision = row[2] if row else "miss"
        out.update(decision=decision, question_id=row[1] if row else None,
                   similarity=round(float(row[3]), 4) if row else None, model=key["model"], note=off)

        if decision in ("hit_exact", "hit_semantic"):
            entry = self.conn.execute("SELECT answer_text, sources FROM qa_entries WHERE id = %s", (row[0],)).fetchone()
            if decision == "hit_semantic":
                m = self.conn.execute("SELECT question_raw FROM qa_questions WHERE id = %s", (row[1],)).fetchone()
                out["matched_question"] = m[0] if m else None
            out.update(entry_id=row[0], reply=entry[0], used=entry[1])

        out["latency_ms"] = int((time.perf_counter() - t0) * 1000)
        self._log(key, out["decision"], out, off)
        return out

    def save(self, question: str, route: dict, reply: str, used: list[dict], verdict: str,
             rule_results: dict) -> dict:
        import psycopg
        if not self.applicable(route):
            return {"saved": False, "reason": "not_applicable"}
        if verdict != "sufficient" or not used:
            return {"saved": False, "reason": f"verdict={verdict}, sources={len(used)}"}
        if not all(rule_results.values()):
            return {"saved": False, "reason": "rules_failed: " + ",".join(k for k, v in rule_results.items() if not v)}
        why = self.bypass_reason(question)
        if why:
            return {"saved": False, "reason": f"bypass:{why}"}

        norm = normalize_question(question)
        topics, tools_plan = sorted(route.get("groups") or []), sorted(route.get("tools") or [])
        emb = self.embed_fn(norm, topics)
        # không có mô hình nhúng (vd. câu thuần về thuốc, không nhóm bệnh): vẫn lưu, chỉ để khớp exact
        vec, model = emb if emb is not None else (np.zeros(EMB_DIM, dtype=np.float32), NO_MODEL)
        sources = [{**{k: p.get(k) for k in SOURCE_FIELDS}, "text": (p.get("text") or "")[:300]} for p in used]
        tools = sorted({p.get("tool") for p in used if p.get("tool")})
        tool1_ids = [p["id"] for p in used if p.get("tool") == "tool1"]
        route_json = {"safety": route.get("safety"), "scope": route.get("scope"), "groups": topics, "tools": tools_plan,
                      "query_vi": route.get("query_vi"), "query_en": route.get("query_en")}
        ttl = self.tool2_ttl_days if "tool2" in tools else self.default_ttl_days
        replaced = None

        try:
            with self.conn.transaction():
                self.conn.execute("SELECT qa_store_expire()")  # câu hết hạn -> stale, để được lưu lại bản mới
                # Câu này đang có bản hiệu lực. Bản đó cùng phiên bản, nhóm bệnh, scope, tools (tức lookup thấy được)
                # thì là trùng thật. Khác (đổi mô hình, hoặc ROUTE lần này phân loại khác) thì lookup không bao giờ
                # thấy nó nữa: cho bản cũ thành stale để bản mới thay thế, tránh kẹt "duplicate" tới khi hết hạn.
                old = self.conn.execute(
                    "SELECT e.id, (e.pipeline_version = %s AND e.route_scope = %s AND e.topics @> %s::text[] "
                    "AND e.topics <@ %s::text[] AND e.route_output->'tools' = to_jsonb(%s::text[])) "
                    "FROM qa_questions q JOIN qa_entries e ON e.id = q.entry_id WHERE q.norm_hash = %s AND q.is_active",
                    (self.pipeline_version, route["scope"], topics, topics, tools_plan, question_hash(norm))).fetchone()
                if old and old[1]:
                    raise _NotSaved("duplicate")
                if old:
                    replaced = old[0]
                    self.conn.execute("UPDATE qa_entries SET status = 'stale' WHERE id = %s", (replaced,))
                entry_id = self.conn.execute(
                    "INSERT INTO qa_entries (answer_text, topics, route_scope, tools_used, sources, route_output, "
                    "check_verdict, rules_passed, rule_results, pipeline_version, expires_at) "
                    "VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, true, %s::jsonb, %s, "
                    "now() + make_interval(days => %s)) RETURNING id",
                    (reply, topics, route["scope"], tools, json.dumps(sources, ensure_ascii=False),
                     json.dumps(route_json, ensure_ascii=False), verdict, json.dumps(rule_results),
                     self.pipeline_version, ttl)).fetchone()[0]
                self.conn.execute(
                    "INSERT INTO qa_questions (entry_id, question_raw, question_norm, norm_hash, embedding, "
                    "embedding_model, guard_tokens, intent, attr_version, is_canonical) "
                    "VALUES (%s, %s, %s, %s, %s::vector, %s, %s, %s, %s, true)",
                    (entry_id, question, norm, question_hash(norm), to_vector(vec), model, guard_tokens(question),
                     extract_intent(question), ATTR_VERSION))
                linked = 0
                for pos, cid in enumerate(tool1_ids, 1):
                    linked += self.conn.execute(
                        "INSERT INTO qa_entry_chunks (entry_id, chunk_id, position) SELECT %s, %s, %s "
                        "WHERE EXISTS (SELECT 1 FROM dental_clinic_knowledge WHERE chunk_id = %s) "
                        "ON CONFLICT DO NOTHING", (entry_id, cid, pos, cid)).rowcount
                if self.require_chunk_link and linked < len(set(tool1_ids)):
                    raise _NotSaved("chunk_not_linkable")  # không theo dõi được "stale" thì không lưu
        except _NotSaved as e:
            return {"saved": False, "reason": str(e)}
        except psycopg.errors.UniqueViolation:
            return {"saved": False, "reason": "duplicate"}
        return {"saved": True, "entry_id": entry_id, **({"replaced_entry_id": replaced} if replaced else {})}

    def stats(self) -> dict:
        row = self.conn.execute(
            "SELECT (SELECT count(*) FROM qa_entries WHERE status = 'active'), "
            "(SELECT count(*) FROM qa_questions WHERE is_active), "
            "(SELECT count(*) FROM dental_clinic_knowledge)").fetchone()
        return {"entries": row[0], "questions": row[1], "chunks": row[2]}


def backfill_attrs(conn) -> int:
    """Tính lại guard_tokens, intent, attr_version cho các câu hỏi cũ sau khi cập nhật regex."""
    rows = conn.execute("SELECT id, question_raw FROM qa_questions WHERE attr_version <> %s", (ATTR_VERSION,)).fetchall()
    for qid, raw in rows:
        conn.execute("UPDATE qa_questions SET guard_tokens=%s, intent=%s, attr_version=%s WHERE id=%s",
                     (guard_tokens(raw), extract_intent(raw), ATTR_VERSION, qid))
    return len(rows)
