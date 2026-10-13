"""
Bệnh viện Đa khoa Tâm Anh (https://tamanhhospital.vn):
Các bài viết cẩm nang bệnh học, kiến thức chuyên khoa Răng Hàm Mặt theo khai báo trong config/sources/tamanh.toml.
"""
import re
from pathlib import Path

from bs4 import BeautifulSoup

from ..schema import make_doc
from ..settings import raw_dir
from ..text import clean, slugify
from .base import CrawlError, WebFetcher, config_list, config_option, save_docs

NAME = "tamanh"
HELP = "Bệnh viện Đa khoa Tâm Anh (vi): bài viết từ tamanhhospital.vn"
LABEL = "BV Tâm Anh"
CONFIG_KEY = "pages"
GROUP = "vi"
OPTIONS = {"skip_headings": []}
BASE = "https://tamanhhospital.vn"
LICENSE = "Bệnh viện Đa khoa Tâm Anh - chỉ học tập / nghiên cứu"
LANG = "vi"

NOISE = ("script, style, noscript, nav, footer, header, form, button, iframe, svg, figure, figcaption, "
         "#ftwp-container-outer, .detail_post_cgia, .boxbs_dungten, .content_insert, .div_over, "
         ".click_share, .navbar-form, .div_breadcrumb, .div_tool, aside.div_ggnews")
JUNK_LINE = re.compile(r"^(Chia sẻ:|Xem thêm:|Hotline:|HỆ THỐNG BỆNH VIỆN|Fanpage:|Website:).*$", re.I)


def page_url(path: str) -> str:
    path = path.strip("/")
    return f"{BASE}/{path}/"


def page_id(path: str) -> str:
    return f"{NAME}-{slugify(path)}"


def parse(html: str, skip_headings=()) -> dict:
    """HTML một bài viết -> {"title", "sections"}."""
    soup = BeautifulSoup(html, "lxml")
    main = (soup.select_one("#ftwp-postcontent")
            or soup.select_one(".box_detail_post")
            or soup.find("article")
            or soup.find("main")
            or soup.body)
    if main is None:
        raise ValueError("trang không có nội dung (không thấy vùng chứa bài viết hoặc <body>)")
    for tag in main.select(NOISE):
        tag.decompose()

    h1 = soup.select_one("h1.cl_seoyc") or soup.find("h1")
    title = clean(h1.get_text(" ")) if h1 else ""
    skip = {h.lower() for h in skip_headings}

    sections = [{"heading": title, "level": 1, "text": ""}]
    skipping = False
    for el in main.find_all(["h2", "h3", "h4", "p", "li"]):
        if el.name in ("h2", "h3", "h4"):
            heading = clean(el.get_text(" "))
            skipping = heading.lower() in skip
            if not skipping:
                sections.append({"heading": heading, "level": int(el.name[1]), "text": ""})
            continue

        if skipping or (el.name == "p" and el.find_parent("li")):
            continue
        txt = clean(el.get_text(" "))
        if not txt:
            continue
        cur = sections[-1]
        cur["text"] = (cur["text"] + "\n" + ("- " if el.name == "li" else "") + txt).strip()

    return {"title": title, "sections": [s for s in sections if s["text"] or s["level"] == 1]}


def clean_text(text: str) -> str:
    """Bước process: làm sạch riêng của nguồn."""
    return "\n".join(ln for ln in text.split("\n") if not JUNK_LINE.match(ln))


def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help=f"tải lại cả trang đã có HTML trong data/raw/{NAME}")
    p.add_argument("--ignore-missing-robots", action="store_true")


def run(args, topic) -> Path:
    pages = config_list(topic, NAME, CONFIG_KEY)
    skip_headings = config_option(topic, NAME, OPTIONS, "skip_headings")
    print(f"[plan] {topic.id}: {len(pages)} trang {NAME}")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots)
    raw = raw_dir(NAME)
    docs = []
    for i, path in enumerate(pages, 1):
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
                             topics=[topic.id], sections=p["sections"]))
        print(f"[{i}/{len(pages)}] {p['title']}")
    return save_docs(topic, NAME, docs)
