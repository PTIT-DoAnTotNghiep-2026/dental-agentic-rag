"""
Cẩm nang MSD, bản chuyên gia tiếng Việt, mục "Rối loạn Nha Khoa": chỉ tải các bài khai báo trong config/sources/msd.toml.

Nội dung thuộc bản quyền Merck & Co., Inc.: chỉ dùng cá nhân / học tập / nghiên cứu nội bộ, không đăng lại hay dùng thương
mại khi chưa có giấy phép. robots.txt được kiểm tra trước khi tải.
"""
import re
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from bs4 import BeautifulSoup

from ..schema import make_doc
from ..settings import raw_dir
from ..text import clean, slugify, table_to_text
from .base import CrawlError, WebFetcher, config_list, save_docs

NAME = "msd"
HELP = "Cẩm nang MSD bản chuyên gia (vi): các bài khai báo trong config/sources/msd.toml"
CONFIG_KEY = "articles"
GROUP = "vi"
LABEL = "MSD"
BASE = "https://www.msdmanuals.com"
SECTION = "/vi/professional/rối-loạn-nha-khoa"
LICENSE = "Bản quyền Merck & Co., Inc. - chỉ học tập / nghiên cứu"

HEADING_TAGS = ["h1", "h2", "h3", "h4"]
CONTENT_TAGS = HEADING_TAGS + ["p", "li", "table"]
NOISE_SELECTORS = [
    "script", "style", "noscript", "nav", "footer", "header", "form", "button", "svg", "iframe", "img",
    "figure", "figcaption",
    "[class*='TopicFigures']", "[class*='TopicImage']", "[class*='TopicThumbnail']",
    "[class*='TopicCarousel']", "[class*='TopicThreeDModel']",
    "[class*='TopicSubNavigation']",
    # footer bản quyền / "Giới thiệu" / "Từ chối trách nhiệm" nằm trong #mainContainer
    "[class*='Topic_footer']", "[class*='TopicFooter']",
    # link bẫy (honeypot) của site
    "a[href*='n3wbr']",
]
# mục lục đầu bài: "- Căn nguyên |", "- Triệu chứng và Dấu hiệu |"
TOC_LINE = re.compile(r"^- [^|\n]{1,60} \|$")
SEE_ALSO = re.compile(r"^\s*\(Xem thêm[^)]*\)\.?\s*$", re.I)
CITE_NUM = re.compile(r"\s?\(\d{1,3}\)")
CREDIT = re.compile(
    r"^(?:"
    r"(?:Hình ảnh|Ảnh|Bức ảnh)?\s*(?:do|của|từ)\s+(?:bác sĩ|thạc sĩ|tiến sĩ|nha sĩ|[A-Za-zÀ-ỹ\s]+).*cung cấp\.?"
    r"|[^\n/]+/(?:THƯ VIỆN HÌNH ẢNH|SCIENCE PHOTO LIBRARY|SCIENCE SOURCE|CNRI).*"
    r"|Hình ảnh (?:từ|của)\s+.*Thư viện [Hh]ình ảnh.*"
    r")$",
    re.I,
)


def clean_text(text: str) -> str:
    """Bước process: bỏ dòng mục lục đầu bài, liên kết 'Xem thêm', trích dẫn số (1) và credit ảnh."""
    lines = []
    for ln in text.split("\n"):
        ln_s = ln.strip()
        if TOC_LINE.match(ln_s) or SEE_ALSO.match(ln_s) or CREDIT.match(ln_s):
            continue
        ln_clean = CITE_NUM.sub("", ln_s)
        # Sửa khoảng trắng trước dấu câu do xóa trích dẫn: "răng (1)." -> "răng."
        ln_clean = re.sub(r" +([,.;:)])", r"\1", ln_clean)
        if ln_clean.strip():
            lines.append(ln_clean)
    return "\n".join(lines)


def article_url(slug: str) -> str:
    return BASE + quote(f"{SECTION}/{slug}")


def article_id(slug: str) -> str:
    return f"msd-{slugify(slug.rsplit('/', 1)[-1])}"


SKIP_HEADING_PATTERNS = re.compile(
    r"^(?:"
    r"(?:tài liệu\s+)?tham khảo.*|"
    r"references?.*"
    r")$",
    re.I,
)


def parse_article(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    main = soup.select_one("#mainContainer") or soup.find("main") or soup.body
    if main is None:
        raise ValueError("trang không có nội dung (không thấy <body>), có thể là trang lỗi/captcha")
    for sel in NOISE_SELECTORS:
        for tag in main.select(sel):
            tag.decompose()

    h1 = main.find("h1") or soup.find("h1")
    title = clean(h1.get_text(" ")) if h1 else clean(soup.title.get_text()) if soup.title else ""

    sections = [{"heading": title, "level": 1, "text": ""}]
    skipping_section = False
    for el in main.find_all(CONTENT_TAGS):
        # bỏ phần tử lồng nhau để không bị lặp nội dung
        if el.name in ("p", "li") and el.find_parent(["li", "table"]):
            continue
        if el.name == "table" and el.find_parent("table"):
            continue
        if el.name in HEADING_TAGS:
            heading = clean(el.get_text(" "))
            if el is h1 or not heading:  # h3 rỗng là tiêu đề bảng/hình, không tạo mục mới
                continue
            if SKIP_HEADING_PATTERNS.match(heading):
                skipping_section = True
                continue
            skipping_section = False
            # Nếu là tiêu đề phụ trong ngoặc đơn ở ngay đầu bài: gộp vào tên tiêu đề chính
            if heading.startswith("(") and heading.endswith(")") and len(sections) == 1 and not sections[0]["text"]:
                title = f"{title} {heading}"
                sections[0]["heading"] = title
                continue
            sections.append({"heading": heading, "level": int(el.name[1]), "text": ""})
            continue
        if skipping_section:
            continue
        txt = table_to_text(el) if el.name == "table" else clean(el.get_text(" "))
        if not txt:
            continue
        if el.name == "li":
            txt = "- " + txt
        cur = sections[-1]
        cur["text"] = (cur["text"] + "\n" + txt).strip()

    meta = soup.find("meta", attrs={"name": "description"})
    return {
        "title": title,
        "sections": [s for s in sections if s["text"] or s["level"] == 1],
        "meta_description": meta["content"].strip() if meta and meta.get("content") else "",
    }


def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.5, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help="tải lại cả bài đã có HTML trong data/raw/msd")
    p.add_argument("--ignore-missing-robots", action="store_true")


def run(args, topic) -> Path:
    slugs = config_list(topic, NAME, "articles")
    print(f"[plan] {topic.id}: {len(slugs)} bài MSD")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots, accept_language="vi,en;q=0.8")
    raw = raw_dir(NAME)
    docs = []
    for i, slug in enumerate(slugs, 1):
        url = article_url(slug)
        try:
            html = web.cached(url, raw / f"{slug.replace('/', '_')}.html", args.refresh)
            if html is None:
                print(f"[warn] bỏ qua {slug}: không tải được (kiểm tra đường dẫn trong config/sources/{NAME}.toml [{topic.id}])")
                continue
            a = parse_article(html, url)
        except CrawlError:
            raise
        except Exception as e:  # một bài lỗi không làm dừng cả nguồn
            print(f"[error] {slug}: {e}")
            continue
        docs.append(make_doc(id=article_id(slug), source=NAME, url=url, title=a["title"], lang="vi",
                             license=LICENSE, topics=[topic.id], sections=a["sections"],
                             path=unquote(urlparse(url).path), meta_description=a["meta_description"]))
        print(f"[{i}/{len(slugs)}] {a['title']}")
    return save_docs(topic, NAME, docs)
