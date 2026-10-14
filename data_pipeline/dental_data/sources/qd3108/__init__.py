"""
QĐ 3108/QĐ-BYT (28/07/2015) "Hướng dẫn chẩn đoán và điều trị một số bệnh về Răng Hàm Mặt" (57 bệnh): chỉ giữ các bệnh có
số thứ tự khai báo trong config/sources/qd3108.toml.

Nguồn văn bản: bản HTML toàn văn do vnras.com đăng lại (sạch hơn PDF: PDF bị lỗi font "ƣ", tách chữ và vỡ bảng khi trích
xuất). PDF gốc được tải kèm vào raw để đối chiếu. Văn bản hành chính nhà nước - ghi nguồn Bộ Y tế khi sử dụng.

Mỗi bệnh = một tài liệu; mục lớn (I. ĐỊNH NGHĨA...) = level 2, "1." = level 3, "1.1." = level 4. Heading mang cả đường
dẫn cha: "III. CHẨN ĐOÁN > 1. Viêm tủy có hồi phục > 1.1. Chẩn đoán xác định".
"""
import re
from pathlib import Path

from bs4 import BeautifulSoup

from ...http import make_session
from ...schema import make_doc
from ...settings import raw_dir
from ...text import clean
from .tables import table_to_text
from ..base import CrawlError, config_list, save_docs

NAME = "qd3108"
HELP = "QĐ 3108/QĐ-BYT (vi): các bệnh khai báo trong config/sources/qd3108.toml"
CONFIG_KEY = "diseases"
GROUP = "vi"
LABEL = "QĐ 3108"
PAGE_URL = ("https://vnras.com/huong-dan-chan-doan-va-dieu-tri-mot-so-benh-ve-rang-ham-mat-"
            "theo-bo-y-te-quyet-dinh-so-3108-qd-byt-ngay-28-07-2015/")
PDF_URL = ("https://vnras.com/wp-content/uploads/2024/06/"
           "Huong-dan-chan-doan-va-dieu-tri-mot-so-benh-ve-rang-ham-mat-theo-bo-y-te-vnras.pdf")
LICENSE = "Văn bản hành chính nhà nước (QĐ 3108/QĐ-BYT) - ghi nguồn Bộ Y tế"
N_DISEASES = 57

DISEASE_RE = re.compile(r"^(\d{1,2})\.\s*(.+)$")          # "11. VIÊM TỦY RĂNG"
MAJOR_RE = re.compile(r"^[IVX]+\.\s+\S")                   # "III. CHẨN ĐOÁN"
# "1. Viêm tủy...", "1.1. Chẩn đoán...", cả khi thiếu dấu cách "1.Nguyên tắc" (không khớp số thập phân "1.5 mm")
MINOR_RE = re.compile(r"^(\d+(?:\.\d+)*)\.\s*([^\d\s].*)$")
# tiêu đề mục chuẩn của phác đồ viết liền nội dung: "2. Chẩn đoán phân biệt: Viêm quanh răng..." -> tiêu đề + đoạn văn;
# "1. Lần 1: ..." (bước điều trị) không phải tiêu đề
SECTION_WORDS = r"(?:Chẩn đoán|Điều trị|Lâm sàng|Cận lâm sàng|Nguyên tắc|Phác đồ|Sơ đồ|Tiên lượng|Biến chứng|Phòng bệnh)"
INLINE_HEAD_RE = re.compile(rf"^(\d+(?:\.\d+)*)\.\s*({SECTION_WORDS}[^:]{{0,50}}):\s*(.*)$")
TAIL_RE = re.compile(r"^(Ngày viết:|Facebook|Dược sĩ)")    # chữ ký / nút chia sẻ của trang đăng lại
# lỗi chính tả trong bản đăng lại ("III. CHÂN ĐOÁN", "Chuẩn đoán xác định")
TYPOS = {"CHÂN ĐOÁN": "CHẨN ĐOÁN", "CHUẨN ĐOÁN": "CHẨN ĐOÁN", "Chuẩn đoán": "Chẩn đoán", "chuẩn đoán": "chẩn đoán"}
TYPO_RE = re.compile("|".join(TYPOS))


def minor_heading(txt: str) -> tuple[int, str, str] | None:
    """Tiêu đề đánh số "1." / "1.1." -> (cấp, tiêu đề, phần nội dung viết liền sau dấu ":"); None nếu là đoạn văn."""
    m = INLINE_HEAD_RE.match(txt)
    if m:
        num, head, rest = m.groups()
    else:
        m = MINOR_RE.match(txt)
        if not m or len(txt) >= 120 or txt.endswith((".", ";", ":")):
            return None
        (num, head), rest = m.groups(), ""
    return 3 + num.count("."), f"{num}. {head.strip()}", rest  # "1." -> 3, "1.1." -> 4


def parse(html: str) -> list[dict]:
    """Toàn bộ các bệnh trong trang: [{num, title, sections}]."""
    soup = BeautifulSoup(html, "lxml")
    art = soup.find("article")
    if art is None:
        raise CrawlError("không thấy <article> - cấu trúc trang vnras đã thay đổi")
    for tag in art.select("script, style, noscript, nav, form, button, svg, iframe, img, .ftwp-in-post"):
        tag.decompose()

    docs, cur = [], None
    for el in art.find_all(["h2", "p", "li", "table"]):
        if el.name in ("p", "li") and el.find_parent(["table", "li"]):
            continue
        if el.name == "table" and el.find_parent("table"):
            continue
        if el.name == "h2":
            m = DISEASE_RE.match(clean(el.get_text(" ")))
            cur = None
            if m:  # bỏ MỤC LỤC, DANH MỤC VIẾT TẮT, TÀI LIỆU THAM KHẢO
                num, name = int(m.group(1)), m.group(2).strip()
                cur = {"num": num, "title": f"{num}. {name}", "path": [],
                       "sections": [{"heading": name.capitalize(), "level": 1, "text": ""}]}
                docs.append(cur)
            continue
        if cur is None:
            continue
        # bảng dàn hàng bằng nhiều <p> trong một ô (bảng chẩn đoán phân biệt +/–) được tách lại thành từng hàng
        txt = table_to_text(el) if el.name == "table" else clean(el.get_text(" "))
        if not txt or TAIL_RE.match(txt):
            continue
        txt = TYPO_RE.sub(lambda m: TYPOS[m.group()], txt)
        # tiêu đề mục là đoạn <p> ngắn in đậm hoặc khớp mẫu đánh số
        bold = el.find(["strong", "b"]) if el.name == "p" else None
        is_bold = bold is not None and clean(bold.get_text(" ")) == txt
        head = None
        if el.name == "p" and MAJOR_RE.match(txt) and (is_bold or txt.isupper()):
            head = 2, txt, ""
        elif el.name == "p":
            head = minor_heading(txt)
        if head:
            level, txt, rest = head
            # heading mang cả đường dẫn cha để mỗi mục tự đủ ngữ cảnh khi chia đoạn
            del cur["path"][level - 2:]
            cur["path"].append(txt)
            cur["sections"].append({"heading": " > ".join(cur["path"]), "level": level, "text": rest})
            continue
        if el.name == "li":
            txt = "- " + txt
        s = cur["sections"][-1]
        s["text"] = (s["text"] + "\n" + txt).strip()

    # mục rỗng (chỉ là tiêu đề cha) đã nằm trong đường dẫn heading của mục con
    return [{"num": d["num"], "title": d["title"],
             "sections": [s for s in d["sections"] if s["text"] or s["level"] == 1]} for d in docs]


def add_arguments(p):
    p.add_argument("--refresh", action="store_true", help="tải lại trang vnras dù đã có trong data/raw/qd3108")
    p.add_argument("--no-pdf", action="store_true", help="không tải PDF gốc")


def run(args, topic) -> Path:
    raw = raw_dir(NAME)
    raw.mkdir(parents=True, exist_ok=True)
    s = make_session()

    raw_html = raw / "qd3108.html"
    if raw_html.exists() and not args.refresh:
        print(f"[cache] dùng {raw_html}")
        html = raw_html.read_text(encoding="utf-8")
    else:
        r = s.get(PAGE_URL, timeout=120)
        r.raise_for_status()
        r.encoding = "utf-8"
        html = r.text
        raw_html.write_text(html, encoding="utf-8")
    raw_pdf = raw / "qd3108.pdf"
    if not args.no_pdf and not raw_pdf.exists():
        r = s.get(PDF_URL, timeout=300)
        if r.ok:
            raw_pdf.write_bytes(r.content)
            print(f"[pdf] đã lưu PDF gốc ({len(r.content) // 1024} KB) để đối chiếu")

    diseases = {d["num"]: d for d in parse(html)}
    missing = sorted(set(range(1, N_DISEASES + 1)) - set(diseases))
    print(f"[parse] {len(diseases)} bệnh" + (f" - THIẾU: {missing}" if missing else f" (đủ {N_DISEASES})"))

    docs = []
    for num in sorted(config_list(topic, NAME, "diseases")):
        d = diseases.get(num)
        if d is None:
            print(f"[warn] không tìm thấy bệnh số {num} trong văn bản")
            continue
        docs.append(make_doc(id=f"qd3108-{num:02d}", source=NAME, url=PAGE_URL, title=d["title"], lang="vi",
                             license=LICENSE, topics=[topic.id], sections=d["sections"]))
        print(f"[keep] {d['title']}")
    return save_docs(topic, NAME, docs)
