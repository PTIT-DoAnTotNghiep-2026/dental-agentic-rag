"""Bộ rút gọn ngữ cảnh cho hội thoại nhiều lượt (chạy TRƯỚC ROUTE).

Mục tiêu: chuyển câu hỏi nối tiếp có từ quy chiếu ("thuốc đó uống sau ăn được không?", "còn bà bầu thì sao?")
thành một câu hỏi tiếng Việt độc lập trước khi đưa vào ROUTE -> QAStore -> Tool 1/2 -> CHECK -> ANSWER.
Nhờ vậy bộ điều phối SFT và CSDL hỏi đáp vẫn làm việc đúng với phân phối đơn lượt, còn ca cấp cứu và câu đã đầy
đủ ngữ nghĩa thì bỏ qua hoàn toàn bước này (0 độ trễ thêm).
"""

import re
import time

from .config import THINK, emergency_rule, fold

CONDENSE_SYSTEM = (
    "Bạn là bộ viết lại câu hỏi nha khoa. Dựa vào lịch sử hội thoại ngắn và câu hỏi mới nhất của người dùng, "
    "hãy viết lại câu hỏi mới nhất thành MỘT câu hỏi tiếng Việt độc lập, ngắn gọn, đầy đủ chủ ngữ và tên bệnh/thuốc "
    "nếu câu mới có từ quy chiếu (như 'nó', 'thuốc đó', 'bệnh này', 'còn...').\n"
    "Quy tắc bắt buộc:\n"
    "- KHÔNG trả lời câu hỏi, KHÔNG thêm lời khuyên hay giả định triệu chứng mới.\n"
    "- Giữ nguyên ý định (hỏi công dụng, tác dụng phụ, xin kê đơn, hỏi chẩn đoán...).\n"
    "- Nếu câu mới đã độc lập hoặc chuyển chủ đề mới, giữ nguyên câu mới.\n"
    "- Chỉ xuất đúng 1 câu hỏi tiếng Việt, không giải thích."
)

# Từ/cụm quy chiếu hoặc câu hỏi nối tiếp phụ thuộc lượt trước (trên văn bản đã bỏ dấu)
_CONTEXT_CUE_RE = re.compile(
    r"\b(?:thuoc|benh|cach|loai|trieu chung|phuong phap|tinh trang|van de|lieu phap|kem|nuoc suc mieng)\s+(?:nay|do|kia|ay|tren)\b"
    r"|\b(?:no|chung)\b"
    r"|^(?:vay|the thi|con|ngoai ra|the con|nhu vay|nhu the|tuong tu)\b"
    r"|^(?:co sao khong|co nguy hiem khong|co nen khong|co duoc khong|duoc khong|bao lau|uong bao lau|dung bao lau|"
    r"dung duoc cho|tac dung phu|chong chi dinh|tuong tac|chi phi|gia bao nhieu|tai sao vay|vi sao vay)\b",
    re.I,
)

# Chủ đề/thuật ngữ độc lập: câu ngắn nhưng đã nêu rõ chủ đề thì không cần viết lại
_STANDALONE_TOPIC_RE = re.compile(
    r"\b(?:sau rang|viem loi|viem nuou|viem nha chu|viem quanh rang|e buot|hoi mieng|rang khon|nho rang|"
    r"tay trang|nieng rang|implant|cao rang|voi rang|ap xe|nhiet mieng|tuy rang|tram rang|boc rang su|"
    r"amoxicillin|augmentin|ibuprofen|paracetamol|acetaminophen|panadol|efferalgan|hapacol|rodogyl|"
    r"metronidazole|chlorhexidine|clindamycin|azithromycin|cataflam|flagyl|kamistad|givalex)\b",
    re.I,
)

_REFUSAL_PREFIX_RE = re.compile(r"^(?:xin loi|toi khong the|luu y:)", re.I)

MAX_HISTORY_MESSAGES = 6
MAX_MSG_CHARS = 300
MAX_REWRITTEN_CHARS = 400


def needs_context(question: str, history: list[dict] | None) -> bool:
    """Chỉ kích hoạt condenser khi có lịch sử, KHÔNG phải ca cấp cứu, và câu hỏi mang tính quy chiếu/rút gọn."""
    if not history or not (question or "").strip():
        return False
    if emergency_rule(question):
        return False
    folded = fold(question)
    if not folded:
        return False
    if _CONTEXT_CUE_RE.search(folded):
        return True
    words = folded.split()
    if len(words) <= 5 and not _STANDALONE_TOPIC_RE.search(folded):
        return True
    return False


def _format_history(history: list[dict]) -> tuple[str, int]:
    recent = [m for m in history[-MAX_HISTORY_MESSAGES:] if (m.get("content") or "").strip()]
    lines = []
    for m in recent:
        role = "Người dùng" if m.get("role") == "user" else "Trợ lý"
        text = " ".join(str(m.get("content") or "").split())
        if len(text) > MAX_MSG_CHARS:
            text = text[:MAX_MSG_CHARS - 1].rstrip() + "…"
        lines.append(f"{role}: {text}")
    turns = sum(1 for m in recent if m.get("role") == "user")
    return "\n".join(lines), turns


def condense_question(question: str, history: list[dict] | None, llm) -> dict:
    """Viết lại câu hỏi nối tiếp thành câu độc lập. Mọi lỗi hoặc đầu ra bất thường đều quay về câu gốc an toàn."""
    base = {"applied": False, "original": question, "rewritten": question, "turns_used": 0, "seconds": 0.0}
    if llm is None or not needs_context(question, history):
        return base
    hist_text, turns = _format_history(history or [])
    if not hist_text:
        return base
    prompt = f"Lịch sử hội thoại gần đây:\n{hist_text}\n\nCâu hỏi mới nhất:\n{question.strip()}\n\nCâu hỏi độc lập:"
    t0 = time.perf_counter()
    try:
        raw = llm.chat(CONDENSE_SYSTEM, prompt, "condense")
    except Exception as e:  # noqa: BLE001  lỗi LLM khi viết lại ngữ cảnh: chạy tiếp với câu gốc
        return {**base, "turns_used": turns, "seconds": round(time.perf_counter() - t0, 3),
                "error": f"{type(e).__name__}: {e}"}
    seconds = round(time.perf_counter() - t0, 3)
    cleaned = THINK.sub("", raw or "").strip()
    # Lấy dòng đầu tiên không rỗng, bỏ dấu ngoặc kép bao quanh nếu LLM thêm vào
    lines = [ln.strip().strip('"\'“”') for ln in cleaned.splitlines() if ln.strip()]
    candidate = re.sub(r"^(?:câu hỏi(?: độc lập)?\s*:\s*)", "", lines[0], flags=re.I).strip() if lines else ""
    if (not candidate or len(candidate) < 4 or len(candidate) > MAX_REWRITTEN_CHARS
            or _REFUSAL_PREFIX_RE.search(fold(candidate))):
        return {**base, "turns_used": turns, "seconds": seconds}
    applied = candidate.strip().lower() != question.strip().lower()
    return {"applied": applied, "original": question, "rewritten": candidate if applied else question,
            "turns_used": turns, "seconds": seconds}
