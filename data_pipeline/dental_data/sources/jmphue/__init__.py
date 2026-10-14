"""
Tạp chí Y Dược học - Journal of Medicine and Pharmacy (Trường Đại học Y - Dược, Đại học Huế, https://jmp.huemed-univ.edu.vn),
bài báo khoa học tiếng Việt và tiếng Anh, 2011 đến Tập 13 số 4 năm 2023 (từ số 5/2023 tạp chí chuyển sang https://huejmp.vn,
nền tảng khác, không thuộc nguồn này).

Trang không có API, nên crawler dựng chỉ mục từ mục lục của mọi số:
1. /archives.php: danh sách các số (issue.php?issue_name=...&year=...), tải lại mỗi lần chạy;
2. issue.php: mục lục một số (tiêu đề, link article.php?idbb=<slug>-<số>), cache trong data/raw/jmphue/issues/
   (lần đầu 85 trang; --refresh-index để tải lại);
3. chọn bài có tiêu đề khớp một regex trong title_patterns của nhóm (không phân biệt hoa thường, có ranh giới từ) và không
   khớp exclude_patterns;
4. article.php: trang bài, lấy tóm tắt (tiếng Việt hoặc tiếng Anh, theo ngôn ngữ của bài), từ khóa, tác giả, DOI, link PDF;
5. lọc chất lượng (dữ liệu dùng để fine-tune): bỏ bài ngoài `languages`, tóm tắt ngắn hơn `min_abstract_chars`, bài lạc
   đề (relevance.py: phải có bằng chứng về nhóm trong tiêu đề / tóm tắt / từ khóa);
6. --fulltext hoặc fulltext = true: tải PDF (pdf.py) và thêm thân bài sau tóm tắt. Thân bài chỉ được nhận khi tách sạch và
   đủ (không phải bản scan, không bị cụt); không thì bài giữ tóm tắt (has_fulltext = false).

Mã riêng của nguồn nằm trong thư mục này (pdf.py, relevance.py), không sửa file dùng chung.

Trang không có robots.txt (404): kiểm tra thủ công rồi chạy với --ignore-missing-robots.
Giấy phép: trang không công bố giấy phép mở; nội dung thuộc bản quyền Tạp chí Y Dược học, chỉ dùng học tập / nghiên cứu,
khi dùng ghi tác giả, tiêu đề, tên tạp chí, năm, DOI.
"""
import re
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from ...schema import make_doc
from ...settings import raw_dir
from ...text import clean, slugify
from ..base import CrawlError, WebFetcher, config_list, config_option, save_docs
from .pdf import fetch_fulltext
from .relevance import evidence

NAME = "jmphue"
HELP = ("Tạp chí Y Dược học - ĐH Y Dược Huế (vi/en): bài có tiêu đề khớp title_patterns trong config/sources/jmphue.toml "
        "(site không có robots.txt: thêm --ignore-missing-robots)")
LABEL = "Tạp chí Y Dược học Huế"
CONFIG_KEY = "title_patterns"
GROUP = "article"
OPTIONS = {"exclude_patterns": [], "fulltext": False, "evidence_patterns": [], "min_hits": 2,
           "languages": ["vi", "en"], "min_abstract_chars": 400, "keep_methods": False}
BASE = "https://jmp.huemed-univ.edu.vn"
LICENSE = "Bản quyền Tạp chí Y Dược học (ĐH Y Dược Huế) - chỉ học tập / nghiên cứu"

ISSUE_HREF = re.compile(r"^issue\.php\?")
ARTICLE_HREF = re.compile(r"^article\.php\?")
ARTICLE_NUMBER = re.compile(r"-(\d+)$")  # idbb = <slug tiêu đề>-<số bài>; bài cũ không có số
VI_CHARS = re.compile(r"[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]", re.IGNORECASE)
VOLUME_ISSUE = re.compile(r"Tập\s*(\d+)\s*\((\d+)\)")
PAGE = re.compile(r"trang\s*(\d+)")

_INDEX: list[dict] | None = None  # chỉ mục đã dựng trong lần chạy này (crawl --topic all chỉ dựng một lần)


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def compile_patterns(patterns: list[str], where: str) -> re.Pattern | None:
    """Danh sách regex -> một regex (không phân biệt hoa thường, có ranh giới từ), như từ khóa của nhóm."""
    if not patterns:
        return None
    for p in patterns:
        try:
            re.compile(p)
        except re.error as e:
            raise CrawlError(f"{where}: regex lỗi {p!r}: {e}")
    return re.compile(r"\b(?:" + "|".join(f"(?:{nfc(p)})" for p in patterns) + r")\b", re.IGNORECASE)


def article_key(href: str) -> str:
    """Khóa ổn định của bài từ link: số bài ("...-20406" -> "20406"), bài cũ không có số thì slug của idbb; "" với link hỏng
    của site ("article.php?idbb=0": trang bài trống, DOI cũng trỏ tới trang trống)."""
    idbb = parse_qs(urlparse(href).query).get("idbb", [""])[0]
    if not idbb or idbb.isdigit():
        return ""
    m = ARTICLE_NUMBER.search(idbb)
    if m and m.group(1) != "0":
        return m.group(1)
    return slugify(ARTICLE_NUMBER.sub("", idbb))[:80]


def article_id(key: str) -> str:
    return f"{NAME}-{key}"


def article_url(href: str) -> str:
    return urljoin(BASE + "/", href)


def detect_lang(text: str) -> str:
    """Tiêu đề có chữ cái tiếng Việt -> "vi", không thì "en" (tạp chí song ngữ, mỗi bài một ngôn ngữ)."""
    return "vi" if VI_CHARS.search(text) else "en"


def parse_archives(html: str) -> list[str]:
    """Trang /archives.php -> link các số (issue.php?...), không trùng, theo thứ tự trên trang."""
    soup = BeautifulSoup(html, "lxml")
    return list(dict.fromkeys(a["href"].strip() for a in soup.find_all("a", href=ISSUE_HREF)))


def issue_cache_name(href: str) -> str:
    q = parse_qs(urlparse(href).query)
    return slugify(f"{q.get('year', [''])[0]}-{q.get('issue_name', [''])[0]}") or slugify(href)


def parse_issue(html: str) -> dict:
    """Mục lục một số -> {"label", "articles": [{"key", "href", "title"}], "broken": [tiêu đề bài có link hỏng]}. Tiêu đề
    bài là link trong <h4>."""
    soup = BeautifulSoup(html, "lxml")
    h1 = soup.select_one("h1.mb-4") or soup.find("h1")
    articles, broken, seen = [], [], set()
    for a in soup.select("h4 a[href]"):
        href = a["href"].strip()
        if not ARTICLE_HREF.match(href):
            continue
        key = article_key(href)
        title = nfc(clean(a.get_text(" ")))
        if not key:
            broken.append(title)
            continue
        if key in seen or not title:
            continue
        seen.add(key)
        articles.append({"key": key, "href": href, "title": title})
    return {"label": clean(h1.get_text(" ")) if h1 else "", "articles": articles, "broken": broken}


def _box(main, heading: str):
    """Khối <div> chứa <h2> có chữ bắt đầu bằng `heading` (Tóm tắt, Từ khoá, Toàn văn)."""
    h2 = next((h for h in main.find_all("h2") if clean(h.get_text(" ")).lower().startswith(heading)), None)
    return (h2.parent, h2) if h2 else (None, None)


def parse_article(html: str) -> dict:
    """Trang bài -> tiêu đề, tóm tắt, từ khóa, tác giả, năm, tập / số, DOI, link PDF, ngôn ngữ."""
    soup = BeautifulSoup(html, "lxml")
    main = soup.select_one("div.col-lg-9")
    h2 = main.select_one("h2.mb-3") if main else None
    if h2 is None:
        raise ValueError("không thấy tiêu đề bài (div.col-lg-9 h2.mb-3), trang đổi cấu trúc?")
    title = nfc(clean(h2.get_text(" ")))
    box, head = _box(main, "tóm tắt")
    if box is None:
        raise ValueError("không thấy mục 'Tóm tắt', trang đổi cấu trúc?")
    paras = [nfc(clean(p.get_text(" "))) for p in box.find_all("p")]
    if not any(paras):  # bài cũ: tóm tắt là chữ trần trong khối, không có <p>
        head.extract()
        paras = [nfc(clean(box.get_text(" ")))]
    abstract = "\n".join(p for p in paras if p)
    kw_box, _ = _box(main, "từ kho")
    keywords = [k for a in (kw_box.find_all("a") if kw_box else []) if (k := nfc(clean(a.get_text(" "))).strip(" .;,"))]
    authors_el = main.select_one("p.mr-3 i")
    authors = [a.strip() for a in re.split(r"[,;]", clean(authors_el.get_text(" "))) if a.strip()] if authors_el else []
    folder = main.select_one("i.fa-folder")
    where = clean(folder.parent.get_text(" ")) if folder else ""  # "2019 - Tập 9 (05), trang 7"
    year = where[:4]
    vi = VOLUME_ISSUE.search(where)
    page = PAGE.search(where)
    doi_a = main.select_one("a[href*='doi.org']")
    doi = re.sub(r"^DOI:\s*", "", clean(doi_a.get_text(" ")), flags=re.IGNORECASE) if doi_a else ""
    pdf_a = main.select_one("a[title='Download Toàn văn']") or main.select_one("a[href$='.pdf']")
    lang = detect_lang(title)
    return {
        "title": title, "lang": lang, "abstract": abstract, "keywords": keywords, "authors": authors,
        "year": int(year) if year.isdigit() else None,
        "volume": vi.group(1) if vi else "", "issue": vi.group(2) if vi else "", "first_page": page.group(1) if page else "",
        "doi": doi, "pdf_url": article_url(pdf_a["href"].strip()) if pdf_a and pdf_a.get("href", "").strip() else "",
    }


def load_index(web, raw: Path, refresh: bool) -> list[dict]:
    """Mọi bài trong mọi số: [{"key", "href", "title", "issue_label", "issue_year"}]. Mục lục từng số được cache."""
    html = web.get(f"{BASE}/archives.php")
    if html is None:
        raise CrawlError(f"không tải được {BASE}/archives.php")
    issues = parse_archives(html)
    if not issues:
        raise CrawlError(f"{BASE}/archives.php không có link issue.php?..., trang đổi cấu trúc?")
    print(f"[index] {len(issues)} số")
    out, broken = [], 0
    for i, href in enumerate(issues, 1):
        path = raw / "issues" / f"{issue_cache_name(href)}.html"
        if refresh or not path.exists():
            print(f"[index] tải mục lục {href} ({i}/{len(issues)})")
        html = web.cached(article_url(href), path, refresh)
        if html is None:
            print(f"[warn] bỏ qua số {href}: không tải được")
            continue
        issue = parse_issue(html)
        year = parse_qs(urlparse(href).query).get("year", [""])[0]
        out += [{**a, "issue_label": f"{issue['label']} ({year})" if year else issue["label"]}
                for a in issue["articles"]]
        broken += len(issue["broken"])
    print(f"[index] {len(out)} bài" + (f", bỏ {broken} bài có link hỏng trên site (article.php?idbb=0)" if broken else ""))
    return out


def add_arguments(p):
    p.add_argument("--delay", type=float, default=1.5, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help=f"tải lại cả bài đã có HTML trong data/raw/{NAME}/articles")
    p.add_argument("--fulltext", action="store_true",
                   help=f"tải PDF (data/raw/{NAME}/pdf) và thêm thân bài; PDF scan / cụt / lỗi thì giữ tóm tắt")
    p.add_argument("--refresh-index", action="store_true", help="tải lại mục lục mọi số")
    p.add_argument("--ignore-missing-robots", action="store_true",
                   help="bắt buộc với nguồn này: site không có robots.txt (404)")


def run(args, topic) -> Path:
    global _INDEX
    where = f"config/sources/{NAME}.toml [{topic.id}]"
    include = compile_patterns(config_list(topic, NAME, CONFIG_KEY), where)
    if include is None:
        raise CrawlError(f"{where}: {CONFIG_KEY} rỗng")
    exclude = compile_patterns(config_option(topic, NAME, OPTIONS, "exclude_patterns"), where)
    evidence_extra = compile_patterns(config_option(topic, NAME, OPTIONS, "evidence_patterns"), where)
    min_hits = config_option(topic, NAME, OPTIONS, "min_hits")
    languages = config_option(topic, NAME, OPTIONS, "languages")
    min_abstract = config_option(topic, NAME, OPTIONS, "min_abstract_chars")
    keep_methods = config_option(topic, NAME, OPTIONS, "keep_methods")
    fulltext = args.fulltext or config_option(topic, NAME, OPTIONS, "fulltext")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots, accept_language="vi,en;q=0.8")
    raw = raw_dir(NAME)
    if _INDEX is None:
        _INDEX = load_index(web, raw, args.refresh_index)
    index = _INDEX
    picked = {}
    for a in index:
        if include.search(a["title"]) and not (exclude and exclude.search(a["title"])):
            picked.setdefault(a["key"], a)
    print(f"[plan] {topic.id}: {len(picked)} bài khớp tiêu đề (trong {len(index)} bài)")
    docs, skipped = [], {}
    for i, a in enumerate(picked.values(), 1):
        url = article_url(a["href"])
        try:
            html = web.cached(url, raw / "articles" / f"{a['key']}.html", args.refresh)
            if html is None:
                print(f"[warn] bỏ qua {url}: không tải được")
                continue
            p = parse_article(html)
        except CrawlError:
            raise
        except Exception as e:  # một bài lỗi không làm dừng cả nguồn
            print(f"[error] {url}: {e}")
            continue
        title = p["title"] or a["title"]
        why = ""
        if exclude and exclude.search(title):
            why = "tiêu đề trang bài khớp exclude_patterns"
        elif p["lang"] not in languages:
            why = f"ngôn ngữ {p['lang']} không thuộc languages"
        elif len(p["abstract"]) < min_abstract:
            why = f"tóm tắt {len(p['abstract'])} ký tự < min_abstract_chars = {min_abstract}"
        else:
            ok, why = evidence(topic, evidence_extra, title, p["abstract"], p["keywords"], min_hits)
        if why:
            skipped[why.split(",")[0]] = skipped.get(why.split(",")[0], 0) + 1
            print(f"[skip] {why}: {title[:80]}")
            continue
        sections = [{"heading": title, "level": 1, "text": ""},
                    {"heading": "Tóm tắt" if p["lang"] == "vi" else "Abstract", "level": 2, "text": p["abstract"]}]
        body = fetch_fulltext(web, raw, a["key"], p["pdf_url"], args.refresh, keep_methods) if fulltext else []
        docs.append(make_doc(id=article_id(a["key"]), source=NAME, url=url, title=title, lang=p["lang"],
                             license=LICENSE, topics=[topic.id], sections=sections + body, authors=p["authors"],
                             keywords=p["keywords"], year=p["year"], volume=p["volume"], issue=p["issue"],
                             first_page=p["first_page"], issue_label=a["issue_label"], doi=p["doi"],
                             pdf_url=p["pdf_url"], has_fulltext=bool(body),
                             matched_pattern=include.search(a["title"]).group(0)))
        print(f"[{i}/{len(picked)}] {'[toàn văn] ' if body else ''}{title[:100]}")
    for why, n in skipped.items():
        print(f"[plan] {topic.id}: loại {n} bài ({why})")
    return save_docs(topic, NAME, docs)
