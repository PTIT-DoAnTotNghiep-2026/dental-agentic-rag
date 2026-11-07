"""
Toàn văn bài Tạp chí Y học TP.HCM từ PDF: tải (cache ở data/raw/tapchiyhoctphcm/pdf/<id>.pdf) và tách thân bài thành các
mục Đặt vấn đề, Đối tượng và phương pháp, Kết quả, Bàn luận, Kết luận (bỏ tài liệu tham khảo). Cần PyMuPDF.

Chỉ các số từ 2016 còn PDF; link của số cũ trả 404 và bài không có PDF thì giữ tóm tắt.
"""
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

from ...settings import USER_AGENT
from ..base import CrawlError


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def pdf_download_url(pdf_url: str) -> str:
    """Link PDF trong trang bài có khoảng trắng ("upload/2018/22 5/170.pdf"), cần mã hóa trước khi tải."""
    return quote(pdf_url, safe=":/")


# Tiêu đề mục trong thân bài PDF: dòng viết hoa toàn bộ, có thể đánh số ("1. ĐẶT VẤN ĐỀ"). "VNC", "CDC/AAP" trong bảng
# cũng viết hoa nên chỉ nhận tiêu đề có số thứ tự hoặc thuộc nhóm mục quen thuộc dưới đây.
PDF_HEADING = re.compile(r"^(\d{1,2}\.\s*)?([^\W\d_][^\d_:]{3,}):?$")
PDF_BODY_START = re.compile(r"^(ĐẶT VẤN ĐỀ|MỞ ĐẦU)$")
PDF_KNOWN = re.compile(r"^(ĐẶT VẤN ĐỀ|MỞ ĐẦU|ĐỐI TƯỢNG.*PHƯƠNG PHÁP.*|PHƯƠNG PHÁP.*|KẾT QUẢ.*|BÀN LUẬN|KẾT LUẬN.*"
                       r"|KIẾN NGHỊ|TỔNG QUAN.*)$")
PDF_END = re.compile(r"^(TÀI LIỆU THAM KHẢO|LỜI CẢM ƠN|CONFLICT.*|ĐẠO ĐỨC.*)$")
SUBHEADING = re.compile(r"^\d+(\.\d+)+\.?\s")
SENTENCE_END = re.compile(r"[.!?:;]$")
PARAGRAPH_START = re.compile(r"^([A-ZÀ-Ỵ0-9]|[-•–]\s)")
TABLE_RUN = 6  # từ ngần này dòng ngắn liên tiếp trở lên là ô bảng (PDF tách mỗi ô một dòng)
TABLE_LINE_MAX = 25
# chú thích tác giả ở trang đầu: các dòng đơn vị "* Bộ môn ...", "Tác giả liên lạc: ...", "ĐT: ...", "Email: ..." (số từ
# 2024: "*Tác giả liên hệ: <tên>. <đơn vị>. E-mail:" và địa chỉ email có thể xuống dòng)
CONTACT_START = re.compile(r"^\*?\s*Tác giả liên (lạc|hệ)\s*:")
CONTACT_LINE = re.compile(r"^(ĐT|Điện thoại|E-?mail)\s*:", re.IGNORECASE)
AFFILIATION_LINE = re.compile(r"^\*+\s*\S")
EMAIL = re.compile(r"\S+@\S+\.\w+")


def _pdf_page_lines(data: bytes) -> list[list[str]]:
    try:
        import pymupdf
    except ImportError:
        raise CrawlError("--fulltext cần PyMuPDF: pip install -r requirements.txt")
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [[_nfc(ln).strip() for ln in page.get_text().split("\n")] for page in doc]


def _drop_page_furniture(pages: list[list[str]]) -> list[str]:
    """Bỏ đầu / chân trang: dòng (số trang thay bằng #) xuất hiện ở từ 3 trang trở lên, và dòng chỉ có số."""
    pages_with: dict[str, int] = {}
    for lines in pages:
        for key in {re.sub(r"\d+", "#", ln) for ln in lines if ln}:
            pages_with[key] = pages_with.get(key, 0) + 1
    out = []
    for lines in pages:
        out += [ln for ln in lines
                if ln and not ln.isdigit() and not (len(pages) >= 3 and pages_with[re.sub(r"\d+", "#", ln)] >= 3)]
    return out


def _drop_author_contact(lines: list[str]) -> list[str]:
    """Bỏ chú thích tác giả (đơn vị, tên, số điện thoại, email). Chú thích có thể nằm sau "ĐẶT VẤN ĐỀ" và bị nối vào giữa
    đoạn thân bài."""
    out, i = [], 0
    while i < len(lines):
        if not CONTACT_START.match(lines[i]):
            out.append(lines[i])
            i += 1
            continue
        while out and AFFILIATION_LINE.match(out[-1]):
            out.pop()
        has_email = bool(EMAIL.search(lines[i]))
        i += 1
        while i < len(lines) and (CONTACT_LINE.match(lines[i]) or not has_email and EMAIL.search(lines[i])):
            has_email = has_email or bool(EMAIL.search(lines[i]))
            i += 1
    return out


def _drop_table_cells(lines: list[str]) -> list[str]:
    """Bỏ các dãy dòng ngắn liên tiếp (ô bảng); không bỏ tiêu đề mục."""
    def short(ln):
        return len(ln) <= TABLE_LINE_MAX and not _heading(ln) and not SUBHEADING.match(ln)
    out, i = [], 0
    while i < len(lines):
        j = i
        while j < len(lines) and short(lines[j]):
            j += 1
        if j - i >= TABLE_RUN:
            i = j
        else:
            out += lines[i:max(j, i + 1)]
            i = max(j, i + 1)
    return out


def _paragraphs(lines: list[str]) -> str:
    """Nối các dòng bị ngắt theo bề rộng trang thành đoạn; câu kết thúc bằng dấu câu và dòng sau viết hoa là đoạn mới."""
    paras: list[str] = []
    for ln in lines:
        new = (not paras or SUBHEADING.match(ln) or SUBHEADING.match(paras[-1]) and len(paras[-1]) < 90
               or (SENTENCE_END.search(paras[-1]) and PARAGRAPH_START.match(ln)))
        if new:
            paras.append(ln)
        else:
            paras[-1] += " " + ln
    return "\n".join(paras)


def _heading(line: str) -> tuple[bool, str] | None:
    """Dòng viết hoa toàn bộ -> (có số thứ tự, nội dung), không thì None."""
    m = PDF_HEADING.match(line)
    return (bool(m.group(1)), m.group(2).strip()) if m and m.group(2).isupper() else None


def pdf_sections(data: bytes) -> list[dict]:
    """PDF bài báo -> các mục thân bài [{"heading", "level": 2, "text"}], từ Đặt vấn đề / Mở đầu đến trước Tài liệu tham
    khảo. [] nếu không nhận ra cấu trúc (PDF scan không có lớp chữ, bố cục lạ): khi đó giữ tóm tắt."""
    lines = _drop_table_cells(_drop_author_contact(_drop_page_furniture(_pdf_page_lines(data))))
    start = next((i for i, ln in enumerate(lines)
                  if PDF_BODY_START.match(re.sub(r"^\d{1,2}\.\s*", "", ln))), None)
    if start is None:
        return []
    sections, heading, buf = [], None, []

    def flush():
        text = _paragraphs(buf)
        if heading and text:
            sections.append({"heading": heading, "level": 2, "text": text})

    i = start
    while i < len(lines):
        h = _heading(lines[i])
        if h and PDF_END.match(h[1]):
            break
        if h and (h[0] or PDF_KNOWN.match(h[1])):
            flush()
            name = h[1]
            # tiêu đề dài bị ngắt dòng: "ĐỐI TƯỢNG VÀ PHƯƠNG PHÁP" / "NGHIÊN CỨU"
            while i + 1 < len(lines):
                nxt = _heading(lines[i + 1])
                if not nxt or nxt[0] or PDF_KNOWN.match(nxt[1]) or PDF_END.match(nxt[1]) or len(lines[i + 1]) >= 20:
                    break
                name += " " + nxt[1]
                i += 1
            heading, buf = name.capitalize(), []
        elif heading:
            buf.append(lines[i])
        i += 1
    flush()
    return sections


def download_pdf(web, url: str, path: Path, refresh: bool = False) -> bytes | None:
    """PDF từ cache nếu đã có, không thì tải (kiểm tra robots.txt, nghỉ web.delay giây) và lưu lại; None nếu không tải được
    (404: PDF số cũ đã bị gỡ)."""
    if path.exists() and not refresh:
        return path.read_bytes()
    robots = web.robots()
    if robots is not None and not robots.can_fetch(USER_AGENT, url):
        print(f"[skip] robots.txt không cho phép: {url}")
        return None
    time.sleep(web.delay)
    r = web.session.get(url, timeout=120)
    if r.status_code != 200:
        print(f"[warn] {r.status_code}: {url}")
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    return r.content


def fetch_fulltext(web, raw: Path, aid: str, pdf_url: str, refresh: bool) -> list[dict]:
    """Tải PDF của bài và tách thân bài; [] nếu bài không có PDF, PDF đã bị gỡ (404) hoặc không nhận ra cấu trúc, khi đó
    giữ tóm tắt."""
    if not pdf_url:
        return []
    try:
        data = download_pdf(web, pdf_download_url(pdf_url), raw / "pdf" / f"{aid}.pdf", refresh)
        sections = pdf_sections(data) if data else []
    except CrawlError:
        raise
    except Exception as e:
        print(f"[error] {pdf_url}: {e}")
        return []
    if data and not sections:
        print(f"[warn] không tách được thân bài từ {pdf_url}, giữ tóm tắt")
    return sections
