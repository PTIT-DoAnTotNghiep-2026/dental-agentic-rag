"""Danh sách lồng nhau trong full-summary MedlinePlus ("Make sure that you get enough fluoride by <ul>...</ul>")."""
import copy

from ...text import clean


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
