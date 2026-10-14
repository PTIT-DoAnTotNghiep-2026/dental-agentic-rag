"""
NIDCR (National Institute of Dental and Craniofacial Research, Mỹ): các trang /health-info khai báo trong config/sources/nidcr.toml.

Nội dung NIDCR phần lớn thuộc phạm vi công cộng (public domain), chỉ cần ghi nguồn (NIDCR, tên trang, URL, ngày truy cập).
Đường dẫn khai báo được đối chiếu với sitemap.xml trước khi tải.

Lọc ngay khi crawl: số trích dẫn, video, bìa ấn phẩm, mục "Ask the Expert" / "Fast Facts" (chỉ là liên kết sang trang
khác), References ở mọi cấp, câu mời đọc / tải tài liệu. Đoạn ngắt bằng <br><br> được tách dòng, danh sách lồng nhau
giữ cấp ý ("+ "), chú thích ảnh minh họa từng bước được giữ.
"""
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from ...schema import make_doc
from ...settings import raw_dir
from ...text import clean
from .blocks import block_lines, list_item_lines, table_lines
from ..base import CrawlError, WebFetcher, config_list, save_docs

NAME = "nidcr"
HELP = "NIDCR /health-info (en): các trang khai báo trong config/sources/nidcr.toml"
CONFIG_KEY = "pages"
GROUP = "en-web"
LABEL = "NIDCR"
BASE = "https://www.nidcr.nih.gov"
LICENSE = "Public domain (NIDCR, U.S. government) - ghi nguồn NIDCR"
# mục điều hướng / liên kết ngoài / quảng bá, không mang nội dung (h2-h4, bỏ cả phần bên dưới đến tiêu đề cùng cấp)
SKIP_HEADINGS = ("on this page", "related", "additional resources", "research from nidcr", "references", "share",
                 "ask the expert", "fast facts", "research is nidcr doing")
# video kèm chú thích, bìa ấn phẩm "Fact sheet... Download PDF", nút "Back to top", ô "Read About ..."
NOISE = ("script, style, noscript, nav, aside, form, button, svg, iframe, header, footer, .usa-sidenav, "
         ".usa-breadcrumb, [class*='breadcrumb'], [class*='share'], [class*='toc'], .back-to-top, .c-publication, "
         "figure:has(iframe)")
# dòng điều hướng: mời đọc / tải tài liệu khác, lời cảm ơn người duyệt bài
JUNK_LINE = re.compile(
    r"^(Ask the Expert$|Read (the interview|the Q&A|about|more)\b|Learn (more )?about\b|See (our|text alternative)\b|"
    r"Download the graphic|An infographic about|Fact sheet (for|on)\b|A note to parents: Visit\b|"
    r"NIDCR would like to thank)|\[(JPG|PDF|PNG)\b", re.IGNORECASE)
# câu mời đọc thêm ở cuối một đoạn có nội dung: chỉ cắt câu đó
TRAILING_LINK = re.compile(r"\s*\b(Read (more|the interview)|Learn more)\b[^.]*\.?$", re.IGNORECASE)
# số trích dẫn: <a href="#ref3"><sup>3</sup></a><sup>,</sup>
CITE_TEXT = re.compile(r"^[\d,\s–-]*$")
# <p> chỉ gồm một cụm in đậm ngắn là tiêu đề con: "Brush Your Teeth", "Use fluoride", câu hỏi của bài hỏi-đáp
MAX_PSEUDO_HEADING = 150
MIN_CAPTION_WORDS = 4  # chú thích hình ngắn ("White Spots") chỉ là nhãn ảnh
MIN_TEXT_CHARS = 300   # trang ít chữ hơn (chỉ có liên kết / ảnh) bị bỏ


def page_url(path: str) -> str:
    return f"{BASE}/health-info/{path}"


def page_id(path: str) -> str:
    return "nidcr-" + path.strip("/").replace("/", "-")


def sitemap_paths(web: WebFetcher) -> set[str] | None:
    """Đường dẫn sau /health-info/ có trong sitemap; None nếu không đọc được sitemap."""
    try:
        r = web.session.get(BASE + "/sitemap.xml", timeout=60)
    except requests.RequestException:
        return None
    if not r.ok:
        return None
    prefix = BASE + "/health-info/"
    return {u[len(prefix):].rstrip("/") for u in re.findall(r"<loc>(.*?)</loc>", r.text) if u.startswith(prefix)}


def strip_citations(main) -> None:
    """Bỏ số trích dẫn (liên kết #ref, <sup> chỉ có số / dấu phẩy): "rocks 1, 2 that..." -> "rocks that..."."""
    for a in main.select("a[href^='#ref']"):
        a.decompose()
    for sup in main.find_all("sup"):
        if CITE_TEXT.match(sup.get_text()):
            sup.decompose()


def element_lines(el) -> list[str]:
    """Các dòng văn bản của một phần tử nội dung (p, li, table, figcaption)."""
    if el.name == "table":
        return table_lines(el)
    if el.name == "li":
        return list_item_lines(el)
    if el.name == "figcaption":
        # chú thích ảnh minh họa từng bước (cách dùng chỉ nha khoa...) là nội dung; nhãn ảnh ngắn thì không
        txt = clean(el.get_text(" "))
        return ["- " + txt] if len(txt.split()) >= MIN_CAPTION_WORDS else []
    return block_lines(el)  # NIDCR ngắt đoạn bằng <br><br> trong cùng một <p>


def pseudo_heading(el) -> str:
    """Tiêu đề con viết bằng <p><strong>...</strong></p> hoặc <p><span class="heading">...</span></p>; "" nếu không."""
    if el.name != "p":
        return ""
    txt = clean(el.get_text(" "))
    bold = el.find(["strong", "b"]) or el.find("span", class_="heading")
    if not txt or bold is None or clean(bold.get_text(" ")) != txt:
        return ""
    return txt.rstrip(":") if len(txt) <= MAX_PSEUDO_HEADING else ""


def parse(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    # article#content chỉ chứa bài; <main> còn chứa menu bên (aside) "Publications, Clinical Trials..."
    main = soup.select_one("article#content") or soup.select_one("main") or soup.body
    if main is None:
        raise ValueError("trang không có nội dung")
    for tag in main.select(NOISE):
        tag.decompose()
    strip_citations(main)
    h1 = main.find("h1") or soup.find("h1")
    title = clean(h1.get_text(" ")) if h1 else clean(soup.title.get_text()) if soup.title else ""

    sections = [{"heading": title, "level": 1, "text": ""}]
    skip_level = 0  # cấp của tiêu đề đang bị bỏ (0 = không bỏ); tiêu đề cùng cấp hoặc cao hơn kết thúc phần bỏ
    head_level = 1  # cấp của tiêu đề thật (h2-h4) gần nhất; tiêu đề con dạng <p> in đậm nằm dưới nó một cấp
    for el in main.find_all(["h2", "h3", "h4", "p", "li", "table", "figcaption"]):
        if el.name in ("p", "li") and el.find_parent(["li", "table"]) or el.find_parent("figcaption"):
            continue
        if el.name in ("h2", "h3", "h4"):
            head, level = clean(el.get_text(" ")).rstrip(":"), int(el.name[1])
            if skip_level and level > skip_level or not head:
                continue
            skip_level = level if any(k in head.lower() for k in SKIP_HEADINGS) else 0
            if not skip_level:
                sections.append({"heading": head, "level": level, "text": ""})
                head_level = level
            continue
        if skip_level:
            continue
        head = pseudo_heading(el)
        if head:
            level = min(head_level + 1, 4)
            if any(k in head.lower() for k in SKIP_HEADINGS):
                skip_level = level
            else:
                sections.append({"heading": head, "level": level, "text": ""})
            continue
        lines = [TRAILING_LINK.sub("", ln) for ln in element_lines(el)]
        lines = [ln for ln in lines if ln.strip("-+ ") and not JUNK_LINE.search(ln.lstrip("-+ "))]
        if lines:
            s = sections[-1]
            s["text"] = "\n".join([s["text"], *lines]).strip()
    meta = soup.find("meta", attrs={"name": "description"})
    # tiêu đề cha không có chữ riêng vẫn giữ khi ngay sau là mục con: bước process ghép nó vào đường dẫn heading
    keep = [s for i, s in enumerate(sections)
            if s["text"] or s["level"] == 1 or i + 1 < len(sections) and sections[i + 1]["level"] > s["level"]]
    return {
        "title": title,
        "sections": keep,
        "meta_description": meta["content"].strip() if meta and meta.get("content") else "",
    }


def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help="tải lại cả trang đã có HTML trong data/raw/nidcr")
    p.add_argument("--ignore-missing-robots", action="store_true")


def run(args, topic) -> Path:
    paths = config_list(topic, NAME, "pages")
    print(f"[plan] {topic.id}: {len(paths)} trang NIDCR")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots)
    raw = raw_dir(NAME)
    known = None  # sitemap chỉ đọc khi thật sự phải tải
    docs = []
    for i, path in enumerate(paths, 1):
        cache = raw / f"{page_id(path)}.html"
        if args.refresh or not cache.exists():
            if known is None:
                known = sitemap_paths(web) or set()
                if not known:
                    print("[warn] không đọc được sitemap.xml, không đối chiếu được đường dẫn")
            if known and path not in known:
                print(f"[warn] bỏ qua {path}: không có trong sitemap NIDCR (kiểm tra config/sources/{NAME}.toml [{topic.id}])")
                continue
        url = page_url(path)
        try:
            html = web.cached(url, cache, args.refresh)
            if html is None:
                continue
            p = parse(html, url)
        except CrawlError:
            raise
        except Exception as e:
            print(f"[error] {path}: {e}")
            continue
        n_chars = sum(len(s["text"]) for s in p["sections"])
        if not p["title"] or n_chars < MIN_TEXT_CHARS:
            print(f"[warn] bỏ qua {path}: chỉ có {n_chars} ký tự nội dung (trang liên kết / ảnh?), kiểm tra parse()")
            continue
        docs.append(make_doc(id=page_id(path), source=NAME, url=url, title=p["title"], lang="en", license=LICENSE,
                             topics=[topic.id], sections=p["sections"], meta_description=p["meta_description"]))
        print(f"[{i}/{len(paths)}] {p['title']}")
    return save_docs(topic, NAME, docs)
