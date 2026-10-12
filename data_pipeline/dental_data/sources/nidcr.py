"""
NIDCR (National Institute of Dental and Craniofacial Research, Mỹ): các trang /health-info khai báo trong config/sources/nidcr.toml.

Nội dung NIDCR phần lớn thuộc phạm vi công cộng (public domain), chỉ cần ghi nguồn (NIDCR, tên trang, URL, ngày truy cập).
Đường dẫn khai báo được đối chiếu với sitemap.xml trước khi tải.
"""
import re
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from ..schema import make_doc
from ..settings import raw_dir
from ..text import clean, table_to_text
from .base import CrawlError, WebFetcher, config_list, save_docs

NAME = "nidcr"
HELP = "NIDCR /health-info (en): các trang khai báo trong config/sources/nidcr.toml"
CONFIG_KEY = "pages"
GROUP = "en-web"
LABEL = "NIDCR"
BASE = "https://www.nidcr.nih.gov"
LICENSE = "Public domain (NIDCR, U.S. government) - ghi nguồn NIDCR"
# mục điều hướng / liên kết ngoài, không mang nội dung
SKIP_HEADINGS = ("on this page", "related publications", "additional resources", "research from nidcr",
                 "references", "related content", "share")
NOISE = ("script, style, noscript, nav, aside, form, button, svg, iframe, img, header, footer, .usa-sidenav, "
         ".usa-breadcrumb, [class*='breadcrumb'], [class*='share'], [class*='toc']")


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


def parse(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    # article#content chỉ chứa bài; <main> còn chứa menu bên (aside) "Publications, Clinical Trials..."
    main = soup.select_one("article#content") or soup.select_one("main") or soup.body
    if main is None:
        raise ValueError("trang không có nội dung")
    for tag in main.select(NOISE):
        tag.decompose()
    h1 = main.find("h1") or soup.find("h1")
    title = clean(h1.get_text(" ")) if h1 else clean(soup.title.get_text()) if soup.title else ""

    sections = [{"heading": title, "level": 1, "text": ""}]
    skip = False
    for el in main.find_all(["h2", "h3", "h4", "p", "li", "table"]):
        if el.name in ("p", "li") and el.find_parent(["li", "table"]):
            continue
        if el.name in ("h2", "h3", "h4"):
            head = clean(el.get_text(" "))
            if el.name == "h2":
                skip = any(k in head.lower() for k in SKIP_HEADINGS)
            if not skip and head:
                sections.append({"heading": head, "level": int(el.name[1]), "text": ""})
            continue
        if skip:
            continue
        txt = table_to_text(el) if el.name == "table" else clean(el.get_text(" "))
        if not txt:
            continue
        if el.name == "li":
            txt = "- " + txt
        s = sections[-1]
        s["text"] = (s["text"] + "\n" + txt).strip()
    meta = soup.find("meta", attrs={"name": "description"})
    return {
        "title": title,
        "sections": [s for s in sections if s["text"] or s["level"] == 1],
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
        docs.append(make_doc(id=page_id(path), source=NAME, url=url, title=p["title"], lang="en", license=LICENSE,
                             topics=[topic.id], sections=p["sections"], meta_description=p["meta_description"]))
        print(f"[{i}/{len(paths)}] {p['title']}")
    return save_docs(topic, NAME, docs)
