"""
Kiểm tra bài có thật sự nói về nhóm bệnh đang crawl, ngay khi đọc kết quả tìm kiếm (chưa tải toàn văn).

Truy vấn TITLE_ABS khớp cả bài chỉ nhắc nhóm một lần trong abstract (vd. bài vitamin D nhắc "caries" một câu), và MeSH dễ
gắn nhầm. Bài được giữ khi có bằng chứng về chính nhóm này, cùng quy tắc với bước process
(pipeline/process/filtering.py): tiêu đề khớp từ khóa của nhóm (config/topics/<nhóm>.toml), hoặc abstract nhắc nhóm ít
nhất `min_hits` lần, hoặc MeSH / từ khóa tác giả khớp và abstract nhắc nhóm ít nhất một lần.

Loại sớm thì không tốn request tải toàn văn cho bài lạc đề, và --max chỉ đếm bài đúng nhóm.
"""
from ...topics import count_hits
from .records import abstract_text


def evidence(topic, rec: dict, min_hits: int) -> tuple[bool, str]:
    """(True, "") nếu bài có bằng chứng về nhóm, không thì (False, lý do). min_hits = 0: không kiểm tra."""
    if min_hits <= 0:
        return True, ""
    terms = " | ".join(t for t in rec["mesh_terms"] + rec["keywords"] if t)
    n = count_hits(abstract_text(rec["sections"]), topic)
    if topic.pattern.search(rec["title"]) or n >= min_hits or (n and topic.pattern.search(terms)):
        return True, ""
    return False, f"tiêu đề không khớp nhóm {topic.id}, abstract {n} từ khóa"
