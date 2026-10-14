"""
Bảng của bản đăng lại QĐ 3108: nhiều bảng dàn hàng bằng nhiều <p> trong cùng một ô, ví dụ bảng chẩn đoán phân biệt
    | Có mảng bám răng<p>Thay đổi màu sắc lợi</p>... | <p>+</p><p>+</p>... | <p>+</p><p>+</p>... |
get_text() dồn mỗi ô thành một dòng ("Có mảng bám răng Thay đổi màu sắc lợi ... | + + + + + – – –"), mất tương ứng hàng.
"""
from ...text import clean

LINE_SEP = "⁣"  # ký tự ẩn đánh dấu chỗ xuống dòng trước khi clean() gộp khoảng trắng


def cell_lines(cell) -> list[str]:
    """Các dòng trong một ô: tách ở <br> và ở đầu mỗi <p>/<div>/<li> con (sửa ô tại chỗ)."""
    for br in cell.find_all("br"):
        br.replace_with(LINE_SEP)
    for child in cell.find_all(["p", "div", "li"]):
        child.insert_before(LINE_SEP)
    return [t for t in (clean(x) for x in cell.get_text(" ").split(LINE_SEP)) if t]


def table_to_text(tbl) -> str:
    """Bảng -> mỗi hàng một dòng "ô | ô". Hàng mà mọi ô có cùng số dòng (> 1) được tách thành từng hàng; ô nhiều dòng
    còn lại nối các dòng bằng "; " (hoặc dấu cách khi dòng trước đã kết thúc bằng dấu câu)."""
    rows = []
    for tr in tbl.find_all("tr"):
        cells = [cell_lines(c) for c in tr.find_all(["th", "td"], recursive=False)]
        if not any(cells):
            continue
        n = len(cells[0])
        if n > 1 and len(cells) > 1 and all(len(c) == n for c in cells):
            rows += [" | ".join(c[i] for c in cells) for i in range(n)]
        else:
            rows.append(" | ".join(join_cell(c) for c in cells))
    return "\n".join(rows)


def join_cell(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        out += ln if not out else (" " if out[-1] in ".!?:;" else "; ") + ln
    return out
