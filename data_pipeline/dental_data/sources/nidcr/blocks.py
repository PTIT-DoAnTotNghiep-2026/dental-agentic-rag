"""
Văn bản của từng khối HTML NIDCR: đoạn ngắt bằng <br><br> trong cùng một <p>, danh sách lồng nhau, ô bảng nhiều dòng.
"""
import copy

from ...text import clean

LINE_SEP = "⁣"  # ký tự ẩn đánh dấu chỗ xuống dòng trước khi clean() gộp khoảng trắng


def block_lines(el) -> list[str]:
    """Các dòng của một phần tử: tách ở <br> và ở đầu mỗi <p>/<div>/<li> con (sửa phần tử tại chỗ).
    "Đoạn 1<br><br>Đoạn 2" -> ["Đoạn 1", "Đoạn 2"]; get_text() thường gộp hai đoạn thành một dòng."""
    for br in el.find_all("br"):
        br.replace_with(LINE_SEP)
    for child in el.find_all(["p", "div", "li"]):
        child.insert_before(LINE_SEP)
    return [t for t in (clean(x) for x in el.get_text(" ").split(LINE_SEP)) if t]


def list_item_lines(li, depth: int = 0) -> list[str]:
    """<li> -> ["- ý", "+ ý con", ...]: ý của danh sách lồng bên trong ghi bằng "+ " (bước process bỏ thụt lề đầu dòng
    nhưng giữ "+", nên cấp ý không mất). Không sửa cây HTML gốc."""
    own = copy.copy(li)
    for sub in own.find_all(["ul", "ol"]):
        sub.decompose()
    text = clean(own.get_text(" "))
    out = [("+ " if depth else "- ") + text] if text else []
    for sub_list in li.find_all(["ul", "ol"], recursive=False):
        for sub in sub_list.find_all("li", recursive=False):
            out += list_item_lines(sub, depth + 1)
    return out


def table_lines(tbl) -> list[str]:
    """Bảng -> mỗi hàng một dòng "ô | ô"; các dòng trong một ô (<br>) nối bằng "; " thay vì dồn sát nhau:
    "Loose teeth<br>Pain while chewing" -> "Loose teeth; Pain while chewing"."""
    rows = []
    for tr in tbl.find_all("tr"):
        cells = [block_lines(c) for c in tr.find_all(["th", "td"], recursive=False)]
        if any(cells):
            rows.append(" | ".join(join_cell(c) for c in cells))
    return rows


def join_cell(lines: list[str]) -> str:
    out = ""
    for ln in lines:
        out += ln if not out else (" " if out[-1] in ".!?:;" else "; ") + ln
    return out
