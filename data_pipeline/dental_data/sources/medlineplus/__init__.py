"""
MedlinePlus (NLM, Mỹ): các chủ đề sức khỏe (health topics) khai báo trong config/sources/medlineplus.toml (mỗi nhóm một mục, theo title).

Dùng file XML toàn bộ chủ đề mà MedlinePlus công bố hằng ngày (https://medlineplus.gov/xml.html), giấy phép ODbL 1.0,
không cần đăng ký. Nội dung lấy là phần tóm tắt (full-summary) của mỗi chủ đề.
"""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from bs4 import BeautifulSoup

from ...http import make_session
from ...schema import make_doc
from ...settings import raw_dir
from ...text import clean
from ..base import CrawlError, config_list, save_docs
from .lists import list_item_lines

NAME = "medlineplus"
HELP = "MedlinePlus health topics (en): các chủ đề khai báo trong config/sources/medlineplus.toml"
CONFIG_KEY = "topics"
GROUP = "en-web"
LABEL = "MedlinePlus"
INDEX_URL = "https://medlineplus.gov/xml.html"
XML_RE = re.compile(r"https://medlineplus\.gov/xml/mplus_topics_(\d{4}-\d\d-\d\d)\.xml")
LICENSE = "ODbL 1.0 (MedlinePlus, U.S. National Library of Medicine)"
# dòng ghi cơ quan nguồn cuối bài: "NIH: National Cancer Institute"
CREDIT_LINE = re.compile(r"^(NIH\b.*|Centers for Disease Control and Prevention)$")


def clean_text(text: str) -> str:
    """Bước process: bỏ dòng ghi cơ quan nguồn."""
    return "\n".join(ln for ln in text.split("\n") if not CREDIT_LINE.match(ln))


def summary_sections(html: str) -> list[dict]:
    """full-summary là HTML (<p>, <ul>, <h3>) -> các mục. Danh sách lồng nhau giữ cấp ý ("+ "); dòng ghi cơ quan nguồn
    cuối bài bị bỏ ngay ở đây."""
    soup = BeautifulSoup(html or "", "lxml")
    sections = [{"heading": "Summary", "level": 2, "text": ""}]
    for el in soup.find_all(["h2", "h3", "h4", "p", "li"]):
        if el.name in ("p", "li") and el.find_parent("li"):
            continue
        if el.name in ("h2", "h3", "h4"):
            head = clean(el.get_text(" "))
            if head:
                sections.append({"heading": head, "level": 2, "text": ""})
            continue
        lines = list_item_lines(el) if el.name == "li" else [clean(el.get_text(" "))]
        lines = [ln for ln in lines if ln and not CREDIT_LINE.match(ln)]
        if lines:
            s = sections[-1]
            s["text"] = "\n".join([s["text"], *lines]).strip()
    return [s for s in sections if s["text"]]


def topic_record(t: ET.Element, topic_ids: list[str], date: str) -> dict:
    title = t.get("title", "")
    sections = [{"heading": title, "level": 1, "text": ""}] + summary_sections(t.findtext("full-summary"))
    return make_doc(
        id=f"medlineplus-{t.get('id')}", source=NAME, url=t.get("url", ""), title=title, lang="en", license=LICENSE,
        topics=topic_ids, sections=sections,
        also_called=[a.text for a in t.findall("also-called") if a.text],
        groups=[g.text for g in t.findall("group") if g.text],
        mesh_terms=[d.text for d in t.findall("mesh-heading/descriptor") if d.text],
        related_topics=[x.text for x in t.findall("related-topic") if x.text],
        meta_description=t.get("meta-desc", ""),
        xml_date=date,
    )


def latest_xml(session, raw: Path) -> tuple[Path, str]:
    """Tải (hoặc dùng cache) file mplus_topics_<ngày>.xml mới nhất."""
    r = session.get(INDEX_URL, timeout=60)
    r.raise_for_status()
    found = sorted(set(XML_RE.findall(r.text)))
    if not found:
        raise CrawlError("không thấy link mplus_topics_*.xml trên trang index - cấu trúc trang đã đổi?")
    date = found[-1]
    path = raw / f"mplus_topics_{date}.xml"
    if path.exists():
        print(f"[cache] dùng {path}")
    else:
        url = f"https://medlineplus.gov/xml/mplus_topics_{date}.xml"
        print(f"[download] {url}")
        r = session.get(url, timeout=600)
        r.raise_for_status()
        raw.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    return path, date


def add_arguments(p):
    pass


def run(args, topic) -> Path:
    titles = config_list(topic, NAME, "topics")
    xml_path, date = latest_xml(make_session(), raw_dir(NAME))
    by_title = {t.get("title"): t for t in ET.parse(xml_path).getroot().findall("health-topic")
                if t.get("language") == "English"}
    docs = []
    for title in titles:
        t = by_title.get(title)
        if t is None:
            print(f"[warn] không có chủ đề tiếng Anh '{title}' trong XML ngày {date} "
                  f"(kiểm tra config/sources/{NAME}.toml [{topic.id}])")
            continue
        docs.append(topic_record(t, [topic.id], date))
        print(f"[keep] {title}")
    return save_docs(topic, NAME, docs)
