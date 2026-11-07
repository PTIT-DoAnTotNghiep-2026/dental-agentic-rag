"""
Vinmec (vi): bài viết sức khỏe (/vie/bai-viet/...) và trang bệnh (/vie/benh/...) khai báo trong config/sources/vinmec.toml.

Hai loại trang có cấu trúc khác nhau:
- bài viết: tiêu đề <h1> trong .post-header, nội dung trong #main-article (mục lục #toc-container bị bỏ);
- trang bệnh: không có <h1> (tiêu đề lấy từ <title>), mỗi mục là một .item_detial_sick với <h2>.

Danh sách bài: sitemap https://www.vinmec.com/sitemap.xml (posts-vi-*.xml, diseases-vi-1.xml). Nội dung thuộc bản quyền
Vinmec: chỉ dùng học tập / nghiên cứu, không đăng lại. robots.txt được kiểm tra trước khi tải.
"""
import re
from pathlib import Path

from bs4 import BeautifulSoup

from ...schema import make_doc
from ...settings import raw_dir
from ...text import clean, slugify, table_to_text
from ..base import CrawlError, WebFetcher, config_list, config_option, save_docs
from .cleaning import CONTACT_LINE, JUNK_LINE, clean_text  # noqa: F401  (clean_text là hook của nguồn)

NAME = "vinmec"
HELP = "Vinmec (vi): bài viết và trang bệnh khai báo trong config/sources/vinmec.toml"
LABEL = "Vinmec"
CONFIG_KEY = "pages"
GROUP = "vi"
OPTIONS = {"skip_headings": []}  # tiêu đề mục (h2-h4) bỏ qua, cùng các đoạn bên dưới
BASE = "https://www.vinmec.com"
SECTION = "/vie"
LICENSE = "Bản quyền Vinmec - chỉ học tập / nghiên cứu"
LANG = "vi"

NOISE = "script, style, noscript, nav, footer, header, form, button, iframe, img, svg, #toc-container, " \
        ".list_topic_bottom_detail_drug"
# đoạn mở đầu danh sách liên kết cuối bài: bỏ đoạn này và mọi thứ sau nó đến tiêu đề kế tiếp
STOP_PARA = re.compile(r"^(Xem thêm|Bài viết liên quan|Tài liệu tham khảo|Nguồn tham khảo)\b", re.IGNORECASE)
TITLE_SUFFIX = re.compile(r"\s*\|\s*Vinmec\s*$", re.IGNORECASE)


def page_url(path: str) -> str:
    return f"{BASE}{SECTION}/{path.strip('/')}"


def page_id(path: str) -> str:
    """vinmec-<đoạn cuối đường dẫn>: "benh/sau-rang-4504" -> "vinmec-sau-rang-4504"."""
    return f"{NAME}-{slugify(path.strip('/').rsplit('/', 1)[-1])}"


def parse(html: str, skip_headings=()) -> dict:
    """HTML bài viết / trang bệnh -> {"title", "sections"}. Mỗi mục: heading, level (1 = tiêu đề bài, 2-4), text."""
    soup = BeautifulSoup(html, "lxml")
    main = soup.select_one("#main-article") or soup.select_one(".content_detail_sick")
    if main is None:
        raise ValueError("không thấy nội dung bài (#main-article / .content_detail_sick), trang đổi cấu trúc?")
    h1 = soup.select_one(".post-header h1") or soup.find("h1")
    if h1 is not None:
        title = clean(h1.get_text(" "))
    else:
        title = TITLE_SUFFIX.sub("", clean(soup.title.get_text())) if soup.title else ""
    for tag in main.select(NOISE):
        tag.decompose()
    skip = {h.lower() for h in skip_headings}

    sections = [{"heading": title, "level": 1, "text": ""}]
    skipping = False
    for el in main.find_all(["h2", "h3", "h4", "p", "li", "table"]):
        if el.name in ("h2", "h3", "h4"):
            heading = clean(el.get_text(" "))
            if not heading:
                continue
            skipping = heading.lower() in skip
            if not skipping:
                sections.append({"heading": heading, "level": int(el.name[1]), "text": ""})
            continue
        # bỏ phần tử lồng nhau để không bị lặp nội dung
        if el.name in ("p", "li") and el.find_parent(["li", "table"]) or el.name == "table" and el.find_parent("table"):
            continue
        if skipping:
            continue
        txt = table_to_text(el) if el.name == "table" else clean(el.get_text(" "))
        if not txt or JUNK_LINE.match(txt) or CONTACT_LINE.search(txt):
            continue
        if STOP_PARA.match(txt):
            skipping = True
            continue
        cur = sections[-1]
        cur["text"] = (cur["text"] + "\n" + ("- " if el.name == "li" else "") + txt).strip()
    return {"title": title, "sections": [s for s in sections if s["text"] or s["level"] == 1]}



def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help=f"tải lại cả trang đã có HTML trong data/raw/{NAME}")
    p.add_argument("--ignore-missing-robots", action="store_true")


def run(args, topic) -> Path:
    pages = config_list(topic, NAME, CONFIG_KEY)
    skip_headings = config_option(topic, NAME, OPTIONS, "skip_headings")
    print(f"[plan] {topic.id}: {len(pages)} trang {NAME}")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots, accept_language="vi,en;q=0.8")
    raw = raw_dir(NAME)
    docs, seen = [], set()
    for i, path in enumerate(pages, 1):
        url, pid = page_url(path), page_id(path)
        if pid in seen:
            print(f"[warn] bỏ qua {path}: khai báo hai lần trong config/sources/{NAME}.toml [{topic.id}]")
            continue
        seen.add(pid)
        try:
            html = web.cached(url, raw / f"{pid}.html", args.refresh)
            if html is None:
                print(f"[warn] bỏ qua {path}: không tải được (kiểm tra config/sources/{NAME}.toml [{topic.id}])")
                continue
            p = parse(html, skip_headings)
        except CrawlError:
            raise
        except Exception as e:  # một trang lỗi không làm dừng cả nguồn
            print(f"[error] {path}: {e}")
            continue
        if not p["title"] or len(p["sections"]) < 2 and not p["sections"][0]["text"]:
            print(f"[warn] bỏ qua {path}: không có tiêu đề hoặc nội dung, kiểm tra parse()")
            continue
        docs.append(make_doc(id=pid, source=NAME, url=url, title=p["title"], lang=LANG, license=LICENSE,
                             topics=[topic.id], sections=p["sections"],
                             page_type="benh" if path.strip("/").startswith("benh/") else "bai-viet"))
        print(f"[{i}/{len(pages)}] {p['title']}")
    return save_docs(topic, NAME, docs)
