"""
Kiểm tra bài có thật sự nói về nhóm bệnh đang crawl, ngay khi đọc kết quả tìm kiếm (chưa tải toàn văn).

Truy vấn TITLE_ABS khớp cả bài chỉ nhắc nhóm một hai lần trong abstract (vd. bài vitamin D nhắc "caries" một câu, bài
màng sinh học nhắc "caries" làm bối cảnh). Bài được giữ khi nhóm là chủ đề chính của bài: tiêu đề khớp từ khóa của nhóm
(config/topics/<nhóm>.toml), hoặc abstract nhắc nhóm ít nhất `min_hits` lần. MeSH và từ khóa tác giả không được tính làm
bằng chứng: MeSH "Dental Caries" được gắn cho cả bài tim mạch nhắc đường ăn vào, bài hệ vi sinh miệng nói chung.

Loại sớm thì không tốn request tải toàn văn cho bài lạc đề, và --max chỉ đếm bài đúng nhóm.
"""
from ...topics import count_hits
from .records import abstract_text


def evidence(topic, rec: dict, min_hits: int) -> tuple[bool, str]:
    """(True, "") nếu nhóm là chủ đề chính của bài, không thì (False, lý do). min_hits = 0: không kiểm tra."""
    if min_hits <= 0 or topic.pattern.search(rec["title"]):
        return True, ""
    n = count_hits(abstract_text(rec["sections"]), topic)
    if n >= min_hits:
        return True, ""
    return False, f"tiêu đề không khớp nhóm {topic.id}, abstract {n} từ khóa"
