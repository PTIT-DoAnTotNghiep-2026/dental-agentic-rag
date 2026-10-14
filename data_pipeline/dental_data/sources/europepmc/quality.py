"""
Sàng lọc chất lượng bài ngay khi đọc kết quả tìm kiếm (trước khi tải toàn văn), ngoài kiểm tra đúng nhóm (relevance.py).
Mục tiêu: chỉ giữ bài có giá trị cho tư vấn lâm sàng; ưu tiên chất lượng hơn số lượng.

Một bài bị loại khi:
- đã bị rút lại (retracted), hoặc là thông báo rút bài;
- chỉ nghiên cứu trên động vật: MeSH có "Animals" mà không có "Humans";
- tiêu đề khớp exclude_title: nghiên cứu cơ bản / phòng thí nghiệm (in vitro, mô hình động vật, gen, độc lực vi khuẩn,
  hạt nano...), ít giá trị khi tư vấn bệnh nhân;
- xuất bản từ CITATION_GRACE năm trước trở về trước mà có ít hơn min_citations trích dẫn: bài đã có đủ thời gian để được
  trích dẫn nhưng gần như không ai dùng. Bài mới hơn chưa kịp có trích dẫn nên không xét.
"""
import re
from datetime import date

from .query import is_retracted

CITATION_GRACE = 3  # số năm gần đây không xét số trích dẫn (thử nghiệm lâm sàng ở lĩnh vực hẹp được trích dẫn chậm)


def compile_patterns(patterns: list[str]) -> re.Pattern | None:
    """Danh sách regex -> một regex không phân biệt hoa thường, có ranh giới từ ở hai đầu (như từ khóa của nhóm).
    Báo re.error nếu một regex sai."""
    if not patterns:
        return None
    for p in patterns:
        re.compile(p)
    return re.compile(r"\b(?:" + "|".join(f"(?:{p})" for p in patterns) + r")\b", re.IGNORECASE)


def animal_only(rec: dict) -> bool:
    mesh = {m.lower() for m in rec["mesh_terms"]}
    return "animals" in mesh and "humans" not in mesh


def screen(a: dict, rec: dict, exclude: re.Pattern | None, min_citations: int, today: date | None = None) -> str | None:
    """Lý do loại bài; None = giữ. `a` là kết quả tìm kiếm gốc, `rec` là bản ghi đã đọc (records.to_record)."""
    if is_retracted(a):
        return "đã bị rút lại"
    if animal_only(rec):
        return "nghiên cứu trên động vật"
    m = exclude.search(rec["title"]) if exclude else None
    if m:
        return f"tiêu đề loại trừ ('{m.group(0)}')"
    year = int(rec["year"]) if str(rec["year"]).isdigit() else None
    if min_citations and year and year <= (today or date.today()).year - CITATION_GRACE \
            and (rec["cited_by"] or 0) < min_citations:
        return f"ít trích dẫn ({rec['cited_by'] or 0} < {min_citations}, năm {year})"
    return None
