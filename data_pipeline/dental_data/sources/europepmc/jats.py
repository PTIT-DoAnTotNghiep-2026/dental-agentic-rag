"""
Toàn văn JATS (fullTextXML) -> các mục {heading, level, text}; heading mang đường dẫn cha ("Treatment > Fluoride").

- Giữ đúng thứ tự đoạn văn, danh sách, hộp nội dung (<boxed-text>: "Key points", "Clinical relevance"...) trong mỗi mục.
- Bỏ trích dẫn <xref ref-type="bibr"> (và <sup> chỉ chứa trích dẫn) ngay khi đọc, kèm ngoặc rỗng còn lại "[]", "(, )".
- Bỏ bảng và hình (chỉ giữ chú thích bảng, đánh dấu "[Bảng]"), mục hành chính (tham khảo, tài trợ, xung đột lợi ích...).
"""
import re
import xml.etree.ElementTree as ET

from ...text import clean

# mục không mang tri thức chuyên môn (so với tiêu đề mục và thuộc tính sec-type, chữ thường)
SKIP_SECTIONS = ("reference", "acknowledg", "funding", "conflict", "competing interest", "author contribution",
                 "data availability", "data-availability", "footnote", "supplementary", "abbreviation", "ethics",
                 "declaration", "coi-statement")
NON_TEXT = {"table-wrap", "table", "fig", "fig-group", "graphic", "media", "alternatives"}
BOXES = {"boxed-text", "disp-quote"}
EMPTY_BRACKETS = re.compile(r"\s*(?:\[[\s,;–\-]*\]|\([\s,;–\-]*\))")
# dấu phân cách còn lại ở đầu / cuối ngoặc sau khi bỏ trích dẫn: "(; see Figure 1)", "(;;; Table 1)", "(Figure 1;)"
DANGLING_SEP = re.compile(r"(?<=[(\[])[\s,;]*[,;]\s*|\s*[,;][\s,;]*(?=[)\]])")


def _is_citation(el) -> bool:
    return el.tag == "xref" and el.get("ref-type") == "bibr"


def _citation_sup(el) -> bool:
    """<sup><xref>1</xref>–<xref>3</xref></sup>: chỉ số trên chỉ chứa trích dẫn và dấu nối."""
    if el.tag != "sup" or not any(_is_citation(x) for x in el.iter()):
        return False
    rest = (el.text or "") + "".join(x.tail or "" for x in el.iter() if x is not el)
    return not re.sub(r"[\s,;–\-\[\]()]", "", rest)


def _inline(el) -> str:
    parts = [el.text or ""]
    for ch in el:
        if not (_is_citation(ch) or _citation_sup(ch) or ch.tag in NON_TEXT):
            parts.append(_inline(ch))
        parts.append(ch.tail or "")
    return "".join(parts)


def text(el) -> str:
    """Chữ của một phần tử, đã bỏ trích dẫn, bảng, hình."""
    return "" if el is None else clean(DANGLING_SEP.sub("", EMPTY_BRACKETS.sub("", _inline(el))))


def _skip(sec, title: str) -> bool:
    key = f"{title} {sec.get('sec-type', '')}".lower()
    return any(k in key for k in SKIP_SECTIONS)


def blocks(container) -> list[str]:
    """Các dòng nội dung con trực tiếp của một mục, theo thứ tự trong bài (mục con <sec> do bên gọi xử lý)."""
    out = []
    for ch in container:
        if ch.tag == "p":
            out.append(text(ch))
        elif ch.tag == "list":
            out += ["- " + text(li) for li in ch.findall("list-item")]
        elif ch.tag == "def-list":
            out += [f"- {text(d.find('term'))}: {text(d.find('def'))}" for d in ch.findall("def-item")]
        elif ch.tag == "table-wrap":
            cap = ch.find("caption")
            if cap is not None:
                out.append("[Bảng] " + text(cap))
        elif ch.tag in BOXES:
            out += _flatten(ch)
    return [t for t in out if t.strip("- :")]


def _flatten(box) -> list[str]:
    """Hộp nội dung (và các mục con của nó) thành dòng liền, tiêu đề hộp là một dòng riêng."""
    out = [text(box.find("caption/title")), text(box.find("title")), *blocks(box)]
    for sec in box.findall("sec"):
        title = text(sec.find("title"))
        if not _skip(sec, title):
            out += [title, *_flatten(sec)]
    return [t for t in out if t]


def jats_sections(xml: bytes) -> list[dict]:
    """Toàn văn JATS -> các mục (heading mang đường dẫn cha); [] nếu không có <body>."""
    body = ET.fromstring(xml).find("body")
    if body is None:
        return []
    out = []

    def walk(sec, path, level):
        title = text(sec.find("title"))
        if _skip(sec, title):
            return
        p_path = path + [title] if title else path
        txt = "\n".join(blocks(sec))
        if txt:
            out.append({"heading": " > ".join(p_path) or "Body", "level": level, "text": txt})
        for sub in sec.findall("sec"):
            walk(sub, p_path, min(level + 1, 6))

    loose = "\n".join(blocks(body))
    if loose:
        out.append({"heading": "Body", "level": 2, "text": loose})
    for sec in body.findall("sec"):
        walk(sec, [], 2)
    return out
