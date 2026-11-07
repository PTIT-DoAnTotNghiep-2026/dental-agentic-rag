"""
Tạp chí Y học Thành phố Hồ Chí Minh (Đại học Y Dược TP.HCM, https://tapchiyhoctphcm.vn), bài báo khoa học tiếng Việt.

Trang không có công cụ tìm kiếm riêng (chỉ Google), nên crawler dựng chỉ mục từ mục lục của mọi số:
1. /so-da-xuat-ban: danh sách các số (/issues/<id>), tải lại mỗi lần chạy để thấy số mới;
2. /issues/<id>: mục lục một số (tiêu đề, link /articles/<id>), cache trong data/raw/tapchiyhoctphcm/issues/ (lần đầu
   khoảng 460 trang; --refresh-index để tải lại);
3. chọn bài có tiêu đề khớp một regex trong title_patterns của nhóm (không phân biệt hoa thường, có ranh giới từ) và
   không khớp exclude_patterns;
4. /articles/<id>: trang bài, lấy tóm tắt tiếng Việt (và tiếng Anh nếu english_abstract = true) cùng thông tin trích dẫn
   (meta citation_*);
5. loại bài lạc đề: bài phải có bằng chứng về nhóm trong tiêu đề / tóm tắt (relevance.py, min_hits, evidence_patterns);
6. --fulltext hoặc fulltext = true trong config: tải PDF (pdf.py) và thay phần thân bằng toàn văn. Chỉ khoảng một phần tư bài
   còn PDF tải được (số 2016 trở đi); bài không có PDF hoặc PDF lỗi giữ tóm tắt (has_fulltext = false).

Làm sạch ở bước process (clean_text): ghép lại chữ có dấu bị tách trong tóm tắt HTML (spacing.py).
Mã riêng của nguồn nằm trong thư mục này (pdf.py, relevance.py, spacing.py, build_syllables.py), không sửa file dùng chung.

Giấy phép: CC BY 4.0 (https://tapchiyhoctphcm.vn/chinh-sach-truy-cap-mo); khi dùng phải ghi tác giả, tiêu đề, tên tạp chí,
năm, DOI.
"""
import re
import unicodedata
from pathlib import Path

from bs4 import BeautifulSoup

from ...schema import make_doc
from ...settings import raw_dir
from ...text import clean
from ..base import CrawlError, WebFetcher, config_list, config_option, save_docs
from .pdf import fetch_fulltext
from .relevance import evidence
from .spacing import fix_split_diacritics

NAME = "tapchiyhoctphcm"
HELP = "Tạp chí Y học TP.HCM (vi): tóm tắt các bài có tiêu đề khớp title_patterns trong config/sources/tapchiyhoctphcm.toml"
LABEL = "Tạp chí Y học TP.HCM"
CONFIG_KEY = "title_patterns"
GROUP = "article"
OPTIONS = {"exclude_patterns": [], "english_abstract": False, "fulltext": False, "evidence_patterns": [],
           "min_hits": 2}
BASE = "https://tapchiyhoctphcm.vn"
LICENSE = "CC BY 4.0"
LANG = "vi"

ISSUE_HREF = re.compile(r"^/issues/(\d+)$")
ARTICLE_HREF = re.compile(r"^/articles/(\d+)$")
# dòng từ khóa cuối tóm tắt: "Từ khoá: NOX4, stress oxy hóa" / "Key words: ..."
KEYWORDS_LINE = re.compile(r"^(Từ kho[áa]|Key ?words?)\s*:\s*", re.IGNORECASE)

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


def article_url(aid: str) -> str:
    return f"{BASE}/articles/{aid}"


def article_id(aid: str) -> str:
    return f"{NAME}-{aid}"


def parse_issue_list(html: str) -> list[str]:
    """Trang /so-da-xuat-ban -> id các số, không trùng, theo thứ tự trên trang."""
    soup = BeautifulSoup(html, "lxml")
    ids = [m.group(1) for a in soup.find_all("a", href=True) if (m := ISSUE_HREF.match(a["href"]))]
    return list(dict.fromkeys(ids))


def parse_issue(html: str) -> dict:
    """Mục lục một số -> {"label", "articles": [{"id", "title"}]}. Tiêu đề bài là <h5> cùng khối với link HTML."""
    soup = BeautifulSoup(html, "lxml")
    h3 = soup.find("h3")
    articles, seen = [], set()
    for a in soup.find_all("a", href=ARTICLE_HREF):
        aid = ARTICLE_HREF.match(a["href"]).group(1)
        if aid in seen:
            continue
        box = a.find_parent(lambda t: t.name == "div" and t.find("h5"))
        h5 = box.find("h5") if box else None
        if h5 is None:
            continue
        seen.add(aid)
        articles.append({"id": aid, "title": nfc(clean(h5.get_text(" ")))})
    # số không có phụ đề: "Năm 2026 • Tập. 29 Số. 12 -" -> bỏ dấu "-" cuối
    return {"label": clean(h3.get_text(" ")).rstrip(" -") if h3 else "", "articles": articles}


def _meta(soup, name: str) -> list[str]:
    return [clean(m["content"]) for m in soup.find_all("meta", attrs={"name": name}) if m.get("content", "").strip()]


def _block(h5) -> tuple[list[str], list[str]]:
    """Các đoạn sau một <h5> đến <h5> kế tiếp -> (dòng nội dung, từ khóa)."""
    lines, keywords = [], []
    for el in h5.find_next_siblings():
        if el.name == "h5":
            break
        txt = nfc(clean(el.get_text(" ")))
        if not txt:
            continue
        if KEYWORDS_LINE.match(txt):
            keywords += [k.strip(" .") for k in re.split(r"[;,]", KEYWORDS_LINE.sub("", txt)) if k.strip(" .")]
            continue
        lines.append(txt)
    return lines, keywords


def parse_article(html: str, english_abstract: bool = False) -> dict:
    """Trang bài -> tiêu đề, tóm tắt (mục "Tóm tắt", có thể thêm "Abstract") và thông tin trích dẫn."""
    soup = BeautifulSoup(html, "lxml")
    title = nfc((_meta(soup, "citation_title") or [""])[0])
    h5s = {clean(h.get_text(" ")).lower(): h for h in soup.find_all("h5")}
    if "tóm tắt" not in h5s:
        raise ValueError("không thấy mục 'Tóm tắt', trang đổi cấu trúc?")
    vi_lines, keywords = _block(h5s["tóm tắt"])
    sections = [{"heading": title, "level": 1, "text": ""}, {"heading": "Tóm tắt", "level": 2,
                                                             "text": "\n".join(vi_lines)}]
    en_lines, en_keywords = _block(h5s["abstract"]) if "abstract" in h5s else ([], [])
    if english_abstract and en_lines:
        sections.append({"heading": "Abstract", "level": 2, "text": "\n".join(en_lines)})
    h4s = [clean(h.get_text(" ")) for h in h5s["tóm tắt"].parent.find_all("h4")]
    title_en = h4s[1] if len(h4s) > 1 else ""
    year = (_meta(soup, "citation_publication_date") or [""])[0][:4]
    # bài không có PDF để meta là link trang chủ
    pdf_url = (_meta(soup, "citation_pdf_url") or [""])[0]
    pdf_url = pdf_url if pdf_url.lower().endswith(".pdf") else ""
    return {
        "title": title, "title_en": title_en,
        "sections": [s for s in sections if s["text"] or s["level"] == 1],
        "authors": _meta(soup, "citation_author"), "keywords": keywords, "keywords_en": en_keywords,
        "year": int(year) if year.isdigit() else None,
        "volume": (_meta(soup, "citation_volume") or [""])[0], "issue": (_meta(soup, "citation_issue") or [""])[0],
        "doi": (_meta(soup, "citation_doi") or [""])[0], "pdf_url": pdf_url,
    }


def load_index(web, raw: Path, refresh: bool) -> list[dict]:
    """Mọi bài trong mọi số: [{"id", "title", "issue_id", "issue_label"}]. Mục lục từng số được cache."""
    html = web.get(f"{BASE}/so-da-xuat-ban")
    if html is None:
        raise CrawlError(f"không tải được {BASE}/so-da-xuat-ban")
    issues = parse_issue_list(html)
    if not issues:
        raise CrawlError(f"{BASE}/so-da-xuat-ban không có link /issues/<id>, trang đổi cấu trúc?")
    print(f"[index] {len(issues)} số")
    out = []
    for i, iid in enumerate(issues, 1):
        path = raw / "issues" / f"{iid}.html"
        if refresh or not path.exists():
            print(f"[index] tải mục lục số {iid} ({i}/{len(issues)})")
        html = web.cached(f"{BASE}/issues/{iid}", path, refresh)
        if html is None:
            print(f"[warn] bỏ qua số {iid}: không tải được")
            continue
        issue = parse_issue(html)
        out += [{**a, "issue_id": iid, "issue_label": issue["label"]} for a in issue["articles"]]
    return out


def add_arguments(p):
    p.add_argument("--delay", type=float, default=1.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help=f"tải lại cả bài đã có HTML trong data/raw/{NAME}/articles")
    p.add_argument("--fulltext", action="store_true",
                   help=f"tải PDF (data/raw/{NAME}/pdf) và lấy toàn văn; bài không có PDF hoặc PDF lỗi giữ tóm tắt")
    p.add_argument("--refresh-index", action="store_true", help="tải lại mục lục mọi số (mặc định chỉ tải số mới)")
    p.add_argument("--ignore-missing-robots", action="store_true")


def run(args, topic) -> Path:
    global _INDEX
    where = f"config/sources/{NAME}.toml [{topic.id}]"
    include = compile_patterns(config_list(topic, NAME, CONFIG_KEY), where)
    exclude = compile_patterns(config_option(topic, NAME, OPTIONS, "exclude_patterns"), where)
    english = config_option(topic, NAME, OPTIONS, "english_abstract")
    evidence_extra = compile_patterns(config_option(topic, NAME, OPTIONS, "evidence_patterns"), where)
    min_hits = config_option(topic, NAME, OPTIONS, "min_hits")
    fulltext = args.fulltext or config_option(topic, NAME, OPTIONS, "fulltext")
    skipped = 0
    if include is None:
        raise CrawlError(f"{where}: {CONFIG_KEY} rỗng")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots)
    raw = raw_dir(NAME)
    if _INDEX is None:
        _INDEX = load_index(web, raw, args.refresh_index)
    index = _INDEX
    picked = {}
    for a in index:
        if include.search(a["title"]) and not (exclude and exclude.search(a["title"])):
            picked.setdefault(a["id"], a)
    print(f"[plan] {topic.id}: {len(picked)} bài khớp tiêu đề (trong {len(index)} bài)")
    docs = []
    for i, a in enumerate(picked.values(), 1):
        url = article_url(a["id"])
        try:
            html = web.cached(url, raw / "articles" / f"{a['id']}.html", args.refresh)
            if html is None:
                print(f"[warn] bỏ qua {url}: không tải được")
                continue
            p = parse_article(html, english)
        except CrawlError:
            raise
        except Exception as e:  # một bài lỗi không làm dừng cả nguồn
            print(f"[error] {url}: {e}")
            continue
        if len(p["sections"]) < 2:
            print(f"[warn] bỏ qua {url}: không có tóm tắt")
            continue
        title = p["title"] or a["title"]
        ok, why = evidence(topic, evidence_extra, title, p["sections"][1]["text"], p["keywords"], min_hits)
        if not ok:
            skipped += 1
            print(f"[skip] lạc đề ({why}): {title[:80]}")
            continue
        body = fetch_fulltext(web, raw, a["id"], p["pdf_url"], args.refresh) if fulltext else []
        p["sections"] += body
        p["sections"][0]["heading"] = title
        docs.append(make_doc(id=article_id(a["id"]), source=NAME, url=url, title=title, lang=LANG, license=LICENSE,
                             topics=[topic.id], sections=p["sections"], title_en=p["title_en"],
                             authors=p["authors"], keywords=p["keywords"], keywords_en=p["keywords_en"],
                             year=p["year"], volume=p["volume"], issue=p["issue"], issue_label=a["issue_label"],
                             doi=p["doi"], pdf_url=p["pdf_url"], has_fulltext=bool(body),
                             matched_pattern=include.search(a["title"]).group(0)))
        print(f"[{i}/{len(picked)}] {title[:100]}")
    if skipped:
        print(f"[plan] {topic.id}: loại {skipped} bài lạc đề")
    return save_docs(topic, NAME, docs)


# phần hành chính cuối toàn văn PDF, mỗi mục một dòng: "Lời cảm ơn ...", "ORCID <tên> https://orcid.org/..."
ADMIN_LINE = re.compile(
    r"^(ORCID|Lời cảm ơn|Nguồn tài trợ|Xung đột lợi ích|Đóng góp của (các )?tác giả|Chấp thuận của Hội đồng Đạo đức"
    r"|Tác giả liên (hệ|lạc)|Cung cấp dữ liệu)\b")
CITE_NUM = re.compile(r"\s?\[\d+(?:\s*[,–\-]\s*\d+)*\]")  # trích dẫn "[1,2,3]", "[4]"
# trích dẫn kiểu IEEE trong toàn văn PDF, viết liền sau chữ / dấu: "thế giới(10).", "Brunei(4,6)", "cs (2005)(17)".
# Có khoảng trắng phía trước ("Kết quả: (1): ...") là liệt kê, sau chữ số ("1,80(2)") là chú thích bảng: giữ nguyên.
CITE_PAREN = re.compile(r"(?:(?<=[^\W\d_])|(?<=[%).\]”\"]))\(\d{1,3}(?:\s*[,–\-]\s*\d{1,3})*\)")


def clean_text(text: str) -> str:
    """Bước process: ghép lại chữ có dấu bị tách trong tóm tắt HTML ("Đ á nh gi á" -> "Đánh giá"); bỏ phần hành chính
    cuối toàn văn (lời cảm ơn, tài trợ, xung đột lợi ích, ORCID, đóng góp tác giả) và trích dẫn [n], (n)."""
    text = "\n".join(ln for ln in text.split("\n") if not ADMIN_LINE.match(ln))
    return fix_split_diacritics(CITE_PAREN.sub("", CITE_NUM.sub("", text)))
