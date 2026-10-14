import re
from pathlib import Path
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from langchain_text_splitters import RecursiveCharacterTextSplitter

from ..schema import make_doc
from ..settings import raw_dir
from ..text import clean, slugify, table_to_text
from .base import CrawlError, WebFetcher, config_list, config_option, save_docs

NAME = "suckhoedoisong"
HELP = "Báo Sức khỏe & Đời sống (vi): bài báo y khoa Bộ Y tế trong config/sources/suckhoedoisong.toml"
LABEL = "Sức khỏe & Đời sống"
CONFIG_KEY = "pages"
GROUP = "vi"
OPTIONS = {"skip_headings": []}
BASE = "https://suckhoedoisong.vn"
LICENSE = "Báo Sức khỏe & Đời sống - Cơ quan ngôn luận của Bộ Y tế"
LANG = "vi"

# 1. BỔ SUNG SELECTOR XÓA RÁC (Mục lục, Bài liên quan, Chú thích ảnh, Video chèn)
NOISE = (
    "script, style, noscript, nav, footer, header, form, button, iframe, "
    ".relate-container, .box-tinkhac, .box-author, .sharing-top, .zone--adv, "
    "figure.VCSortableInPreviewMode, figcaption, .box-tin-lien-quan, "
    ".VCSortableInPreviewMode, .toc, .table-of-contents"
)

# 2. BỘ LỌC REGEX NÂNG CAO CHO TEXT
JUNK_LINE = re.compile(r"^(Xem thêm:|Mời độc giả xem video|Theo dõi Sức khỏe & Đời sống|ĐỌC NGAY).*$", re.IGNORECASE)
IMAGE_CAPTION = re.compile(r"Ảnh minh họ[aạ](\s*.*Pexels)?.*$", re.IGNORECASE)
VIDEO_PROMO = re.compile(r"Xem thêm video( đang được quan tâm)?:?.*$", re.IGNORECASE)
SKDS_PREFIX = re.compile(r"^SKĐS\s*-\s*")
AUTHOR_SIGNATURE = re.compile(r"(?:\n|^)(?:P/S\s*:?|Theo\s+|Nguồn\s*:?).*$", re.IGNORECASE)
# 3. TỪ KHÓA NHẬN DIỆN BÀI PR/QUẢNG CÁO PHÒNG KHÁM
PR_KEYWORDS = ["hotline:", "website:", "cơ sở 1:", "cơ sở 2:", "phòng khám chuyên khoa", "điện thoại: 1900"]


def page_url(path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return f"{BASE}/{path.lstrip('/')}"


def page_id(path: str) -> str:
    slug = urlparse(page_url(path)).path.rstrip("/").split("/")[-1].replace(".htm", "").replace(".html", "")
    return f"{NAME}-{slugify(slug)}"


def clean_text(text: str) -> str:
    """Loại bỏ các dòng rác báo chí, chú thích ảnh, video chèn ngang và chữ ký cuối bài."""
    # Xóa P/S hoặc chữ ký tác giả trước khi cắt dòng
    text = AUTHOR_SIGNATURE.sub("", text)
    
    lines = []
    for ln in text.split("\n"):
        ln = ln.strip()
        if not ln or JUNK_LINE.match(ln):
            continue
        ln = IMAGE_CAPTION.sub("", ln)
        ln = VIDEO_PROMO.sub("", ln)
        ln = SKDS_PREFIX.sub("", ln)
        if ln.strip():
            lines.append(ln.strip())
    return "\n".join(lines)


def is_pr_article(sections: list) -> bool:
    """Phát hiện bài viết quảng cáo dựa trên mật độ từ khóa thương mại."""
    full_text = " ".join(s["text"] for s in sections).lower()
    count = sum(1 for kw in PR_KEYWORDS if kw in full_text)
    return count >= 2  # Bắt ngưỡng: có từ 2 dấu hiệu PR trở lên thì loại bỏ


def parse(html: str, skip_headings=()) -> dict:
    soup = BeautifulSoup(html, "lxml")
    main = (
        soup.select_one("div.detail-content")
        or soup.select_one("div[data-role='content']")
        or soup.select_one("div.content-detail")
        or soup.find("article")
        or soup.find("main")
        or soup.body
    )
    if main is None:
        raise ValueError("Không tìm thấy nội dung bài viết")

    for tag in main.select(NOISE):
        tag.decompose()

    h1 = soup.find("h1") or main.find("h1")
    title = clean(h1.get_text(" ")) if h1 else ""
    skip = {h.lower() for h in skip_headings}

    sections = [{"heading": title, "level": 1, "text": ""}]
    sapo = soup.select_one(".sapo, .detail-sapo")
    if sapo:
        sapo_text = clean_text(clean(sapo.get_text(" ")))
        if sapo_text:
            sections[0]["text"] = sapo_text

    skipping = False
    for el in main.find_all(["h2", "h3", "h4", "p", "li", "table"]):
        if el.name in ("p", "li") and el.find_parent(["li", "table"]):
            continue
        if el.name == "table" and el.find_parent("table"):
            continue
        if el.name in ("h2", "h3", "h4"):
            heading = clean(el.get_text(" "))
            skipping = heading.lower() in skip
            if not skipping and el is not h1 and heading:
                sections.append({"heading": heading, "level": int(el.name[1]), "text": ""})
            continue
        if skipping:
            continue
            
        txt = table_to_text(el) if el.name == "table" else clean(el.get_text(" "))
        if not txt:
            continue
        if el.name == "li":
            txt = "- " + txt
            
        cur = sections[-1]
        cur["text"] = (cur["text"] + "\n" + txt).strip()

    # Dọn dẹp lại text của từng section ở bước cuối
    for s in sections:
        s["text"] = clean_text(s["text"])

    return {"title": title, "sections": [s for s in sections if s["text"] or s["level"] == 1]}


def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help="tải lại trang dù đã có trong cache raw")
    p.add_argument("--ignore-missing-robots", action="store_true", default=True)

def chunk_sections(sections: list, chunk_size: int = 1200, chunk_overlap: int = 200) -> list:
    """Chia nhỏ text quá dài bằng thuật toán nhận diện ngữ nghĩa."""
    text_splitter = RecursiveCharacterTextSplitter(
        separators=["\n\n", "\n", ".", "?", "!", " ", ""],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
        is_separator_regex=False,
    )
    
    chunked_sections = []
    for sec in sections:
        if not sec["text"]:
            continue
            
        # Nếu text ngắn hơn mức cho phép, giữ nguyên
        if len(sec["text"]) <= chunk_size:
            chunked_sections.append(sec)
            continue
            
        # Nếu text quá dài, tiến hành chia chunk
        chunks = text_splitter.split_text(sec["text"])
        for idx, chunk in enumerate(chunks):
            # Cập nhật heading cho các chunk phía sau để không mất bối cảnh
            heading_suffix = f" (Phần {idx + 1})" if idx > 0 else ""
            chunked_sections.append({
                "heading": sec["heading"] + heading_suffix,
                "level": sec["level"],
                "text": chunk
            })
            
    return chunked_sections

def run(args, topic) -> Path:
    pages = config_list(topic, NAME, CONFIG_KEY)
    skip_headings = config_option(topic, NAME, OPTIONS, "skip_headings")
    print(f"[plan] {topic.id}: {len(pages)} bài {NAME}")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots)
    raw = raw_dir(NAME)
    docs = []

    for i, path in enumerate(pages, 1):
        url = page_url(path)
        pid = page_id(path)
        try:
            html = web.cached(url, raw / f"{pid}.html", args.refresh)
            if html is None:
                print(f"[warn] bỏ qua {url}: không tải được")
                continue
            p = parse(html, skip_headings)
        except CrawlError:
            raise
        except Exception as e:
            print(f"[error] {url}: {e}")
            continue

        if not p["title"]:
            print(f"[warn] bỏ qua {url}: không tìm thấy tiêu đề")
            continue

        # Lọc bỏ bài PR
        if is_pr_article(p["sections"]):
            print(f"[warn] bỏ qua {url}: phát hiện bài viết PR/Quảng cáo")
            continue

        # => ÁP DỤNG CHIA CHUNK NGỮ NGHĨA TẠI ĐÂY
        final_sections = chunk_sections(p["sections"], chunk_size=1200, chunk_overlap=150)

        docs.append(make_doc(
            id=pid, 
            source=NAME, 
            url=url, 
            title=p["title"], 
            lang=LANG,
            license=LICENSE, 
            topics=[topic.id], 
            sections=final_sections # Sử dụng sections đã được tối ưu
        ))
        print(f"[{i}/{len(pages)}] {p['title']}")

    return save_docs(topic, NAME, docs)