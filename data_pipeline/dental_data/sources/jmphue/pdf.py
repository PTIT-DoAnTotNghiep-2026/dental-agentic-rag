"""
Toàn văn bài Tạp chí Y Dược học (ĐH Y Dược Huế) từ PDF: tải (cache ở data/raw/jmphue/pdf/<id>.pdf) và tách thân bài thành
các mục Đặt vấn đề / Introduction, Đối tượng và phương pháp / Methods, Kết quả / Results, Bàn luận / Discussion, Kết luận /
Conclusion (bỏ tài liệu tham khảo). Cần PyMuPDF.

PDF hai cột, PyMuPDF đọc đúng thứ tự cột. Vì dữ liệu dùng để fine-tune, phần thân chỉ được nhận khi sạch và đủ:
- bỏ đầu / chân trang, ô bảng (dãy dòng ngắn), chú thích bảng / hình ("Bảng 3.5. ...", "Ghi chú: ..."), đoạn toàn số
  (hàng bảng), đoạn không kết thúc bằng dấu câu (hàng bảng bị nối lại, câu bị cụt vì bảng / ngắt trang);
- nối từ ghép bị ngắt dòng ("long-" / "term"), thay chữ ghép "ﬁ" bằng "fi";
- dừng ở Tài liệu tham khảo; danh sách tài liệu tham khảo không có tiêu đề ("1. Armitage GC. ... 2003;74(8)") cũng bị cắt;
- PDF không có lớp chữ (bản scan), không nhận ra cấu trúc, hoặc bị cụt (không tới Kết luận / Tài liệu tham khảo): trả về
  [] kèm lý do, bài giữ tóm tắt.
"""
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

from ...settings import USER_AGENT
from ..base import CrawlError


LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "\xa0": " "})


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def pdf_download_url(pdf_url: str) -> str:
    """Link PDF có khoảng trắng ("/BBao/update/18_No 3_2013.pdf"), cần mã hóa trước khi tải."""
    return quote(pdf_url, safe=":/")


# Tiêu đề mục trong thân bài: dòng viết hoa toàn bộ, có thể đánh số ("1. ĐẶT VẤN ĐỀ", "3.KẾT QUẢ", "2. MATERIALS AND
# METHODS"). Tên viết tắt trong bảng ("KHMVM", "TBSCR") cũng viết hoa nên chỉ nhận tiêu đề có số thứ tự hoặc thuộc nhóm
# mục quen thuộc dưới đây.
PDF_HEADING = re.compile(r"^(\d{1,2}\.\s*)?([^\W\d_][^\d_:]{3,}):?$")
PDF_BODY_START = re.compile(r"^(ĐẶT VẤN ĐỀ|MỞ ĐẦU|INTRODUCTION|BACKGROUND)$")
PDF_KNOWN = re.compile(
    r"^(ĐẶT VẤN ĐỀ|MỞ ĐẦU|ĐỐI TƯỢNG.*PHƯƠNG PHÁP.*|PHƯƠNG PHÁP.*|KẾT QUẢ.*|BÀN LUẬN|KẾT LUẬN.*|KIẾN NGHỊ|HẠN CHẾ.*"
    r"|INTRODUCTION|BACKGROUND|(SUBJECTS?|MATERIALS?|PATIENTS?|PARTICIPANTS?).*METHODS?|METHODS?|RESULTS?.*"
    r"|DISCUSSIONS?.*|CONCLUSIONS?.*|RECOMMENDATIONS?|LIMITATIONS?.*)$")
PDF_END = re.compile(r"^(TÀI LIỆU THAM KHẢO|LỜI CẢM ƠN|XUNG ĐỘT LỢI ÍCH.*|BẢNG VÀ HÌNH|REFERENCES?|ACKNOWLEDGE?MENTS?"
                     r"|CONFLICTS? OF INTERESTS?.*)$")
# mục Đối tượng và phương pháp / Methods (cỡ mẫu, thống kê): bỏ khi keep_methods = false
METHODS = re.compile(r"^(Đối tượng|Phương pháp|Subjects?|Materials?|Patients?|Participants?|Methods?)\b", re.IGNORECASE)
CONCLUSION = re.compile(r"^(Kết luận|Conclusions?|Discussions? and conclusions?)", re.IGNORECASE)
SUBHEADING = re.compile(r"^\d+(\.\d+)+\.?\s")
SENTENCE_END = re.compile(r"[.!?:;]$")
HYPHEN_BREAK = re.compile(r"[^\W\d_]-$")
PARAGRAPH_START = re.compile(r"^([A-ZÀ-Ỵ0-9]|[-•–]\s)")
# chú thích bảng / hình ("Bảng 3.5. ...", "Table 1: ...") và ghi chú dưới bảng: bỏ cả dòng cùng các dòng chữ thường ngay
# sau (phần chú thích xuống dòng); dòng sau đó mở đoạn mới. Phải có dấu chấm / hai chấm sau số để không bỏ câu "Bảng 2 cho
# thấy ...".
CAPTION = re.compile(r"^(Bảng|Biểu đồ|Hình|Sơ đồ|Ảnh|Table|Figure|Fig\.|Chart|Graph)\s*\d+(\.\d+)*\s*[.:](\s|$)"
                     r"|^(Ghi chú|Chú thích|Chú giải|Notes?)\s*:", re.IGNORECASE)
# đoạn hoàn chỉnh kết thúc bằng dấu câu; đoạn khác là hàng bảng bị nối lại hoặc câu bị cụt vì bảng / ngắt trang
PARAGRAPH_END = re.compile(r"[.!?:;…][\"”’)\]]*$")
# lời bình dưới bảng: luôn mở đoạn mới để tiêu đề cột bảng đứng trước bị tách ra (rồi bị bỏ vì không thành câu)
NOTE = re.compile(r"^(Nhận xét|Comments?|Remarks?)\s*:", re.IGNORECASE)
# danh sách tài liệu tham khảo không có tiêu đề: "1. Armitage GC. Diagnosis... 2003;74(8):1237-47."
# Dấu hiệu trích dẫn (năm;tập, et al, tên viết tắt "Armitage GC.", luận văn, nhà xuất bản): kết luận đánh số "1. ... năm
# 2020." không có các dấu hiệu này nên không bị cắt nhầm.
REF_ITEM = re.compile(r"^\[?(\d{1,3})[.)\]]\s*\S")
REF_SIGN = re.compile(r"\b(19|20)\d{2}\s*;\s*\d|\bet al\b|\b[A-Z][a-z]+ [A-Z]{1,3}[,.]|Luận (văn|án)|[Nn]hà xuất bản"
                      r"|\bNXB\b|\b[Jj]ournal\b|\bJ\b|\bPeriodontol|\bDent\b")
REF_WINDOW = 8
TABLE_RUN = 6  # từ ngần này dòng ngắn liên tiếp trở lên là ô bảng (PDF tách mỗi ô một dòng)
TABLE_LINE_MAX = 25
MIN_LETTER_RATIO = 0.5  # đoạn có ít chữ cái hơn tỉ lệ này (trên ký tự không trắng): hàng số của bảng
MIN_BODY_CHARS = 1500


def _pdf_page_lines(data: bytes) -> list[list[str]]:
    try:
        import pymupdf
    except ImportError:
        raise CrawlError("--fulltext cần PyMuPDF: pip install -r requirements.txt")
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [[_nfc(ln).translate(LIGATURES).strip() for ln in page.get_text().split("\n")] for page in doc]


def _drop_page_furniture(pages: list[list[str]]) -> list[str]:
    """Bỏ đầu / chân trang: dòng (số thay bằng #) xuất hiện ở từ 3 trang trở lên, và dòng chỉ có số."""
    pages_with: dict[str, int] = {}
    for lines in pages:
        for key in {re.sub(r"\d+", "#", ln) for ln in lines if ln}:
            pages_with[key] = pages_with.get(key, 0) + 1
    out = []
    for lines in pages:
        out += [ln for ln in lines
                if ln and not ln.isdigit() and not (len(pages) >= 3 and pages_with[re.sub(r"\d+", "#", ln)] >= 3)]
    return out


def _heading(line: str) -> tuple[bool, str] | None:
    """Dòng viết hoa toàn bộ -> (có số thứ tự, nội dung), không thì None."""
    m = PDF_HEADING.match(line)
    return (bool(m.group(1)), m.group(2).strip()) if m and m.group(2).isupper() else None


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


def _reference_list_starts(lines: list[str], i: int) -> bool:
    """Dòng i mở đầu danh sách tài liệu tham khảo (mục 1, có mục 2 ngay sau và từ 2 dòng có dấu hiệu trích dẫn)."""
    m = REF_ITEM.match(lines[i])
    if not m or m.group(1) != "1":
        return False
    window = lines[i:i + REF_WINDOW]
    second = any((n := REF_ITEM.match(ln)) and n.group(1) == "2" for ln in window[1:])
    return second and sum(bool(REF_SIGN.search(ln)) for ln in window) >= 2


def _paragraphs(lines: list[str]) -> str:
    """Nối các dòng bị ngắt theo bề rộng cột thành đoạn (câu kết thúc bằng dấu câu và dòng sau viết hoa là đoạn mới), bỏ
    chú thích bảng / hình, hàng bảng và câu bị cụt."""
    paras: list[str] = []
    fresh = True  # dòng kế tiếp mở đoạn mới (đầu mục, sau chú thích bảng)
    caption = False  # đang trong chú thích bảng / hình
    for ln in lines:
        if CAPTION.match(ln) or caption and ln[:1].islower():
            fresh = caption = True
            continue
        caption = False
        new = (fresh or NOTE.match(ln) or SUBHEADING.match(ln) or SUBHEADING.match(paras[-1]) and len(paras[-1]) < 90
               or (SENTENCE_END.search(paras[-1]) and PARAGRAPH_START.match(ln)))
        fresh = False
        if new:
            paras.append(ln)
        elif HYPHEN_BREAK.search(paras[-1]) and ln[:1].islower():
            paras[-1] += ln  # từ ghép bị ngắt dòng: "long-" / "term" -> "long-term"
        else:
            paras[-1] += " " + ln
    return "\n".join(p for p in paras if _keep_paragraph(p))


def _keep_paragraph(p: str) -> bool:
    if SUBHEADING.match(p):
        return True
    visible = re.sub(r"\s", "", p)
    if not visible or sum(c.isalpha() for c in visible) / len(visible) < MIN_LETTER_RATIO:
        return False
    return bool(PARAGRAPH_END.search(p))


def body_sections(lines: list[str], keep_methods: bool = False) -> tuple[list[dict], str]:
    """Các dòng của PDF (đã bỏ đầu / chân trang) -> (mục thân bài [{"heading", "level": 2, "text"}], lý do nếu rỗng)."""
    lines = _drop_table_cells(lines)
    start = next((i for i, ln in enumerate(lines)
                  if PDF_BODY_START.match(re.sub(r"^\d{1,2}\.\s*", "", ln))), None)
    if start is None:
        return [], "không thấy mục Đặt vấn đề / Introduction"
    sections, heading, buf, ended = [], None, [], False

    def flush():
        text = _paragraphs(buf)
        if heading and text:
            sections.append({"heading": heading, "level": 2, "text": text})

    i = start
    while i < len(lines):
        h = _heading(lines[i])
        if h and PDF_END.match(h[1]) or _reference_list_starts(lines, i):
            ended = True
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
    if not ended and not (sections and CONCLUSION.match(sections[-1]["heading"])):
        return [], "PDF bị cụt (không tới Kết luận / Tài liệu tham khảo)"
    if sum(len(s["text"]) for s in sections) < MIN_BODY_CHARS:
        return [], f"thân bài dưới {MIN_BODY_CHARS} ký tự"
    if not keep_methods:
        sections = [s for s in sections if not METHODS.match(s["heading"])]
    return sections, ""


def pdf_sections(data: bytes, keep_methods: bool = False) -> tuple[list[dict], str]:
    """PDF bài báo -> (mục thân bài, lý do nếu rỗng). PDF scan không có lớp chữ trả về rỗng."""
    pages = _pdf_page_lines(data)
    if not any(ln for p in pages for ln in p):
        return [], "PDF không có lớp chữ (bản scan)"
    return body_sections(_drop_page_furniture(pages), keep_methods)


def download_pdf(web, url: str, path: Path, refresh: bool = False) -> bytes | None:
    """PDF từ cache nếu đã có, không thì tải (kiểm tra robots.txt, nghỉ web.delay giây) và lưu lại; None nếu không tải được
    hoặc nội dung không phải PDF."""
    if path.exists() and not refresh:
        return path.read_bytes()
    robots = web.robots()
    if robots is not None and not robots.can_fetch(USER_AGENT, url):
        print(f"[skip] robots.txt không cho phép: {url}")
        return None
    time.sleep(web.delay)
    r = web.session.get(url, timeout=120)
    if r.status_code != 200 or not r.content.startswith(b"%PDF"):
        print(f"[warn] {r.status_code} {r.headers.get('content-type', '')}: {url}")
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    return r.content


def fetch_fulltext(web, raw: Path, aid: str, pdf_url: str, refresh: bool, keep_methods: bool = False) -> list[dict]:
    """Tải PDF của bài và tách thân bài; [] nếu bài không có PDF, không tải được hoặc thân bài không đạt, khi đó giữ tóm
    tắt."""
    if not pdf_url:
        return []
    try:
        data = download_pdf(web, pdf_download_url(pdf_url), raw / "pdf" / f"{aid}.pdf", refresh)
        sections, why = pdf_sections(data, keep_methods) if data else ([], "")
    except CrawlError:
        raise
    except Exception as e:
        print(f"[error] {pdf_url}: {e}")
        return []
    if why:
        print(f"[warn] bỏ toàn văn {pdf_url}: {why}, giữ tóm tắt")
    return sections
