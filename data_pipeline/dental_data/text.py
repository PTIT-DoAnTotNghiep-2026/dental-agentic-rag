"""Làm sạch văn bản lấy từ HTML."""
import re
import unicodedata

from bs4 import BeautifulSoup


def clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "")
    # get_text(" ") chèn khoảng trắng quanh thẻ inline: "sâu răng , bệnh" -> "sâu răng, bệnh"
    text = re.sub(r" ([,.;:!?)\]])", r"\1", text)
    text = re.sub(r"([(\[]) ", r"\1", text)
    return text.strip()


def html_text(s: str) -> str:
    """Chuỗi có thẻ HTML (<i>, <sup>, <h4>...) -> văn bản thuần."""
    return clean(BeautifulSoup(s or "", "lxml").get_text(" "))


def table_to_text(tbl) -> str:
    rows = []
    for tr in tbl.find_all("tr"):
        cells = [clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def join_sections(sections: list[dict]) -> str:
    return "\n\n".join(
        (f"## {s['heading']}\n{s['text']}" if s["level"] > 1 else s["text"])
        for s in sections if s["text"]
    )


def slugify(s: str) -> str:
    """Bỏ dấu, chữ thường, chỉ giữ a-z0-9 và "-": "Sâu răng" -> "sau-rang"."""
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
