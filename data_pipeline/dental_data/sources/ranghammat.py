"""
Bệnh viện Răng Hàm Mặt Trung ương Hà Nội (https://ranghammat.org.vn):
Các bài viết kiến thức, tin tức chuyên môn theo khai báo trong config/sources/ranghammat.toml.
"""
import re
from pathlib import Path

from bs4 import BeautifulSoup, Comment

from ..schema import make_doc
from ..settings import raw_dir
from ..text import clean, slugify
from .base import CrawlError, WebFetcher, config_list, config_option, save_docs

NAME = "ranghammat"
HELP = "Bệnh viện Răng Hàm Mặt TW Hà Nội (vi): bài viết từ ranghammat.org.vn"
LABEL = "BV Răng Hàm Mặt TW"
CONFIG_KEY = "pages"
GROUP = "vi"
OPTIONS = {"skip_headings": []}
BASE = "https://ranghammat.org.vn"
LICENSE = "Bệnh viện Răng Hàm Mặt Trung ương Hà Nội - chỉ học tập / nghiên cứu"
LANG = "vi"

NOISE = (
    "script, style, noscript, nav, footer, header, form, button, iframe, svg, "
    ".top-header, .bottom-header, .sticker-container, .tool, .copy-right, .news-other, "
    ".banner-ab, .clock, .fixed-left, .back-top, ._loading, "
    ".popup-schedule, .alrt-popup, .phone-popup, .head-popup, "
    "aside, .sidebar, [class*='sidebar'], [class*='popup'], [class*='modal'], "
    "[class*='hotline'], [class*='zalo'], [class*='chat'], [class*='banner'], "
    "[class*='related'], [class*='comment'], .wp-caption-text, figcaption"
)
JUNK_LINE = re.compile(
    r"^("
    r"Chia sẻ:?|Xem thêm:?|Bản quyền:?|Nguồn:?|Nguồn ảnh:?|Ảnh:?|Ảnh minh họa:?|Hình \d+:?|Video:?|"
    r"Hotline:?|Tổng đài:?|Điện thoại:?|Địa chỉ:?|Cơ sở \d+:?|Phòng khám:?|Email:?|Website:?|Fanpage:?|Zalo:?|"
    r"Để đặt lịch|Đặt lịch khám|Đặt lịch hẹn|Quý khách vui lòng|Người bệnh có thể đến khám|Hãy liên hệ|"
    r"Bài viết được tư vấn|Mọi thông tin.*chỉ mang tính chất tham khảo|"
    r"Thông tin trong bài viết chỉ mang tính chất tham khảo|"
    r"Mọi thắc mắc xin vui lòng|Đăng ký khám|"
    r"Đến Bệnh viện Răng hàm Mặt.*|Tại Bệnh viện Răng Hàm Mặt Trung ương.*với đội ngũ|"
    r"Để được tư vấn.*bạn nên đến Bệnh viện Răng Hàm Mặt.*"
    r").*$",
    re.I,
)

# Loại bỏ các nội dung không cần thiết theo quy chuẩn y khoa:
# - Góc tri ân / Thư cảm ơn: chứa PII (tên, ngày sinh, địa chỉ bệnh nhân)
# - Tin trong ngành: bài dẫn lại từ báo ngoài (suckhoedoisong.vn...) có bản quyền bên thứ 3
# - Tin hoạt động, vinh danh, quy hoạch, hội thao: không có giá trị y khoa
BLOCKED_PATTERNS = re.compile(
    r"(thu-cam-on|cam-on|tri-an|thu-khen|"
    r"suckhoedoisong|suc-khoe-doi-song|"
    r"ky-niem|chao-mung|vinh-danh|quy-hoach|bong-da|giao-huu|dai-hoi|"
    r"cong-doan|doan-thanh-nien|bo-nhiem|trao-quyet-dinh)",
    re.I,
)


def page_url(path: str) -> str:
    return f"{BASE}/{path.strip('/')}"


def page_id(path: str) -> str:
    return f"{NAME}-{slugify(path)}"


def _is_paragraph_heading(el) -> str | None:
    """Kiểm tra nếu thẻ <p> thực chất là một tiêu đề con in đậm (thường gặp trong bài của trang này)."""
    b = el.find(["b", "strong"])
    if not b:
        return None
    b_text = clean(b.get_text(" "))
    p_text = clean(el.get_text(" "))
    if b_text and (b_text == p_text or len(b_text) >= len(p_text) * 0.85):
        if len(b_text) <= 120 and (b_text.endswith("?") or b_text.endswith(":") or b_text.startswith("*")):
            return b_text.lstrip("* ").rstrip(":")
    return None


SKIP_HEADING_PATTERNS = re.compile(
    r"^("
    r"đặt lịch khám|liên hệ|thông tin liên hệ|bài viết liên quan|bài viết khác|xem thêm|"
    r"bảng giá.*|chi phí.*"
    r")$",
    re.I,
)


def parse(html: str, skip_headings=()) -> dict:
    """HTML một bài viết -> {"title", "sections", "breadcrumbs"}."""
    soup = BeautifulSoup(html, "lxml")

    # 1. Trích xuất breadcrumbs (nếu có) trước khi xóa bỏ các khối header/nav
    breadcrumbs = []
    bc_el = soup.select_one(".breadcrumb, ol.breadcrumb, [class*='breadcrumb']")
    if bc_el:
        bc_items = [clean(a.get_text(" ")) for a in bc_el.find_all(["a", "span", "li"]) if a.get_text(strip=True)]
        breadcrumbs = list(dict.fromkeys([b for b in bc_items if b and b not in (">", "/", "»")]))

    # 2. Xóa sạch toàn bộ comment HTML (<!-- ... -->)
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

    main = soup.select_one(".detail-news") or soup.find("article") or soup.find("main") or soup.body
    if main is None:
        raise ValueError("trang không có nội dung (không thấy .detail-news hoặc <body>)")
    for tag in main.select(NOISE):
        tag.decompose()
    h1 = main.find("h1") or soup.find("h1")
    title = clean(h1.get_text(" ")) if h1 else ""
    skip = {h.lower() for h in skip_headings}

    sections = [{"heading": title, "level": 1, "text": ""}]
    skipping = False
    for el in main.find_all(["h2", "h3", "h4", "p", "li"]):
        if el.name in ("h2", "h3", "h4"):
            heading = clean(el.get_text(" "))
            skipping = (heading.lower() in skip) or bool(SKIP_HEADING_PATTERNS.match(heading))
            if not skipping:
                sections.append({"heading": heading, "level": int(el.name[1]), "text": ""})
            continue

        p_heading = _is_paragraph_heading(el) if el.name == "p" else None
        if p_heading:
            skipping = (p_heading.lower() in skip) or bool(SKIP_HEADING_PATTERNS.match(p_heading))
            if not skipping:
                sections.append({"heading": p_heading, "level": 2, "text": ""})
            continue

        if skipping or (el.name == "p" and el.find_parent("li")):
            continue
        txt = clean(el.get_text(" "))
        if not txt:
            continue
        cur = sections[-1]
        cur["text"] = (cur["text"] + "\n" + ("- " if el.name == "li" else "") + txt).strip()

    return {
        "title": title,
        "sections": [s for s in sections if s["text"] or s["level"] == 1],
        "breadcrumbs": breadcrumbs,
    }


def clean_text(text: str) -> str:
    """Bước process: làm sạch riêng của nguồn."""
    return "\n".join(ln for ln in text.split("\n") if not JUNK_LINE.match(ln))


def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help=f"tải lại cả trang đã có HTML trong data/raw/{NAME}")
    p.add_argument("--ignore-missing-robots", action="store_true", default=True,
                   help="tiếp tục khi site không có robots.txt (mặc định True vì trang trả về 404 cho robots.txt)")


def run(args, topic) -> Path:
    pages = config_list(topic, NAME, CONFIG_KEY)
    skip_headings = config_option(topic, NAME, OPTIONS, "skip_headings")
    print(f"[plan] {topic.id}: {len(pages)} trang {NAME}")
    # ranghammat.org.vn trả về 404 cho robots.txt nên mặc định ignore_missing_robots=True
    web = WebFetcher(BASE, args.delay, ignore_missing_robots=getattr(args, "ignore_missing_robots", True))
    if hasattr(web, "session") and hasattr(web.session, "headers"):
        web.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        })
    raw = raw_dir(NAME)
    docs = []
    for i, path in enumerate(pages, 1):
        if BLOCKED_PATTERNS.search(path):
            print(f"[skip] loại bỏ {path}: thuộc danh sách loại trừ (thư cảm ơn/PII, báo ngoài, tin hoạt động)")
            continue
        url = page_url(path)
        try:
            html = web.cached(url, raw / f"{page_id(path)}.html", args.refresh)
            if html is None:
                print(f"[warn] bỏ qua {path}: không tải được (kiểm tra config/sources/{NAME}.toml [{topic.id}])")
                continue
            p = parse(html, skip_headings)
        except CrawlError:
            raise
        except Exception as e:
            print(f"[error] {path}: {e}")
            continue
        if not p["title"]:
            print(f"[warn] bỏ qua {path}: không tìm thấy tiêu đề (<h1>), kiểm tra parse()")
            continue
        docs.append(make_doc(id=page_id(path), source=NAME, url=url, title=p["title"], lang=LANG, license=LICENSE,
                             topics=[topic.id], sections=p["sections"], breadcrumbs=p.get("breadcrumbs", [])))
        print(f"[{i}/{len(pages)}] {p['title']}")
    return save_docs(topic, NAME, docs)
