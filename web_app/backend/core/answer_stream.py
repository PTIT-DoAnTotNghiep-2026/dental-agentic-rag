"""Lọc chữ đang sinh của bước ANSWER trước khi gửi cho người dùng.

Chữ thô từ LLM chưa qua post_check: còn chỉ mục [n], có thể có ký tự ngoại lai (CJK) và câu kê liều cho người đọc.
Bộ lọc chỉ gửi phần đã chắc chắn sạch:
- câu đã kết thúc (. ! ? hoặc xuống dòng): bỏ [n] và ký tự ngoại lai; câu khớp luật kê liều thì bỏ cả câu;
- câu đang viết dở: gửi tới hết từ cuối cùng đã trọn, trừ khi câu chứa tín hiệu khởi phát của một trong 4 nhánh
  PERSONAL_DOSE (đại từ người đọc, từ khuyên/tần suất, động từ dùng thuốc đầu câu, hoặc từ "liều"); câu như vậy được
  giữ lại tới khi kết thúc và qua kiểm tra;
- giữ lại phần "[..." chưa đóng và khoảng trắng cuối, để không lộ một nửa chỉ mục.
Phần đã gửi chỉ nối thêm; nếu bản lọc mới không còn bắt đầu bằng phần đã gửi (hiếm), trả `reset` kèm toàn bộ bản lọc.
Bản cuối cùng (sau post_check) luôn thay thế khi pipeline xong.
"""

import re

from dental_rag.config import CITATION_GROUP, DOSE_VERB, FOREIGN_SCRIPT, PERSONAL_DOSE, SENTENCE_END

# Bao phủ cả 4 nhánh PERSONAL_DOSE: đại từ, lời khuyên/tần suất, động từ dùng thuốc đầu câu (kể cả gạch đầu dòng), và "liều"
DOSE_HOLD_TRIGGER = re.compile(
    r"\b(?:bạn|em|anh|chị|nên|hãy|cần|có thể|mỗi ngày|mỗi lần|hằng ngày|hàng ngày|liều)\b"
    r"|^\s*(?:[-*•–]\s*)?" + DOSE_VERB,
    re.I,
)
OPEN_BRACKET_TAIL = re.compile(r"\s*\[[^\]]*$")


def _strip_foreign(text: str) -> str:
    if not FOREIGN_SCRIPT.search(text):
        return text
    text = FOREIGN_SCRIPT.sub("", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"[ \t]+([.,;:!?])", r"\1", text)


class AnswerStream:
    def __init__(self):
        self.raw = ""
        self.sent = ""

    def _clean(self) -> str:
        *done, partial = SENTENCE_END.split(self.raw)
        text = "".join(s for s in done if not PERSONAL_DOSE.search(s))
        if not DOSE_HOLD_TRIGGER.search(partial):
            cut = max(partial.rfind(" "), partial.rfind("\t"))
            text += partial[:cut] if cut > 0 else ""
        text = OPEN_BRACKET_TAIL.sub("", CITATION_GROUP.sub("", text))
        text = _strip_foreign(text)
        return text.rstrip(" \t")

    def feed(self, chunk: str) -> tuple[str, str] | None:
        """Nhận một mẩu chữ thô; trả ("delta", phần mới) hoặc ("reset", toàn bộ) hoặc None nếu chưa có gì để gửi."""
        self.raw += chunk
        clean = self._clean()
        if clean == self.sent:
            return None
        if clean.startswith(self.sent):
            delta, self.sent = clean[len(self.sent):], clean
            return ("delta", delta)
        if len(clean) < len(self.sent) and self.sent.startswith(clean):
            return None  # bản lọc tạm ngắn lại (vd. vừa gặp "[" mở): chờ thêm chữ
        self.sent = clean
        return ("reset", clean)
