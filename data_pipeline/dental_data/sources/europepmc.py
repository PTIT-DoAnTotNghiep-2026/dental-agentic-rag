"""
Europe PMC: bài tổng quan / tổng quan hệ thống / hướng dẫn lâm sàng cho từng nhóm (truy vấn trong config/sources/europepmc.toml, mục [<nhóm>]).

Europe PMC chứa toàn bộ PubMed + toàn văn Open Access, không cần API key (PubMed/NCBI đang chặn IP nên dùng nguồn này).
- Luôn lấy: metadata + abstract (bản quyền thuộc nhà xuất bản, dùng cho nghiên cứu).
- --fulltext: lấy thêm toàn văn cho bài Open Access có giấy phép trong --licenses. Mặc định loại "-nd" (No Derivatives);
  thêm vào --licenses nếu muốn lấy.
Mỗi nhóm dùng bộ lọc loại bài / năm riêng (filter trong mục [<nhóm>], định nghĩa trong config/filters.toml).
Mỗi nhóm có file riêng data/<nhóm>/europepmc.jsonl. Chạy lại không tải trùng: bài đã có trong file của nhóm (theo id)
được bỏ qua và không tính vào --max, nên mỗi lần chạy lấy thêm tối đa --max bài mới kế tiếp theo thứ hạng. Bài thuộc
nhiều nhóm có mặt trong file của từng nhóm; toàn văn chỉ tải một lần (cache data/raw/europepmc).
--fresh dựng lại file của nhóm theo cấu hình hiện tại (sau khi đổi bộ lọc / truy vấn); toàn văn đọc lại từ data/raw.
"""
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from ..http import make_session
from ..schema import make_doc
from ..settings import raw_dir, topic_source_path
from ..storage import append_jsonl, export_sections_csv, read_jsonl
from ..text import clean, html_text
from ..topics import load_filters
from .base import CrawlError, config_list, config_option

NAME = "europepmc"
HELP = "Europe PMC (en): review/SR/guideline theo truy vấn của từng nhóm"
CONFIG_KEY = "queries"
GROUP = "article"
LABEL = "Europe PMC"
OPTIONS = {"filter": "base"}  # tên bộ lọc trong config/filters.toml
API = "https://www.ebi.ac.uk/europepmc/webservices/rest"
DEFAULT_LICENSES = "cc0,cc by,cc by-sa,cc by-nc,cc by-nc-sa"
PAGE_SIZE = 100
# mục toàn văn không mang tri thức chuyên môn
SKIP_SECTIONS = ("reference", "acknowledg", "funding", "conflict", "competing interest", "author contribution",
                 "data availability", "footnote", "supplementary", "abbreviation", "ethics", "declaration")

# Làm sạch ở bước process: trích dẫn, câu bản quyền cuối abstract
CITE_NUM = re.compile(r"\s?\[\d+(?:\s*[,–\-\s]\s*\d+)*\]")                  # [1], [1, 2], [3–5], [44 45 46]
CITE_PAREN = re.compile(r"\s?\((?=[^)]*,)\s*\d{1,4}(?:\s*[,–\-]\s*\d{1,4})+\s*\)")  # (3, 5, 7–9)
# chỉ số trên bị dàn phẳng: "...bone exposure. 18 19 20 Nonetheless", "...malnutrition. 1 – 4, 24"
CITE_SUP = re.compile(r"(?<=[.;,)\]])\s+\d{1,3}(?:\s*[,–\-]\s*\d{1,3}|\s+\d{1,3})*(?=\s+[A-Z]|\s*$)", re.M)
CITE_REF = re.compile(r"\s?\((?:see |cf\. )?(?:Fig\.?|Figs\.?|Figure|Table|Supplementary)[^()]{0,40}\)", re.I)
CITE_AUTHOR = re.compile(r"\s?\([^()]{0,200}?\bet al\.?,?\s*(?:19|20)\d{2}[a-z]?[^()]{0,200}\)")
COPYRIGHT = re.compile(r"\s*(?:Copyright\s*)?(?:©|\(c\))\s*(?:19|20)\d{2}\b.*$", re.M | re.I)  # cuối abstract


def clean_text(text: str) -> str:
    """Bước process: bỏ trích dẫn [1], (Table 2), (Smith et al. 2019) và chú thích bảng không kèm số liệu."""
    text = "\n".join(ln for ln in text.split("\n") if not ln.startswith("[Bảng]"))
    for pat in (CITE_NUM, CITE_PAREN, CITE_SUP, CITE_REF, CITE_AUTHOR, COPYRIGHT):
        text = pat.sub("", text)
    return re.sub(r" +([,.;:)])", r"\1", text)


class EuropePMC:
    def __init__(self, delay: float, sort: str):
        self.s = make_session(retries=5)
        self.delay = delay
        self.sort = sort

    def get(self, path: str, **params) -> requests.Response:
        time.sleep(self.delay)
        return self.s.get(f"{API}/{path}", params=params, timeout=90)

    def search(self, query: str):
        """Sinh các bản ghi 'core' (có abstract, MeSH, license) theo thứ tự xếp hạng, phân trang bằng cursorMark, đến khi
        hết kết quả; bên gọi tự dừng khi đủ. Bản ghi đầu tiên là {"_hitCount": n}."""
        cursor, first = "*", True
        extra = {"sort": self.sort} if self.sort else {}
        while True:
            r = self.get("search", query=query, format="json", resultType="core", pageSize=PAGE_SIZE,
                         cursorMark=cursor, **extra)
            r.raise_for_status()
            j = r.json()
            if first:
                yield {"_hitCount": j.get("hitCount", 0)}
                first = False
            results = j.get("resultList", {}).get("result", [])
            yield from results
            nxt = j.get("nextCursorMark")
            if not results or not nxt or nxt == cursor:
                return
            cursor = nxt

    def fulltext(self, pmcid: str) -> bytes | None:
        r = self.get(f"{pmcid}/fullTextXML")
        return r.content if r.status_code == 200 else None


def abstract_sections(a: dict) -> list[dict]:
    """Tách abstract có cấu trúc (<h4>Background</h4>...) thành các mục."""
    soup = BeautifulSoup(a.get("abstractText") or "", "lxml")
    heads = soup.find_all("h4")
    if not heads:
        txt = html_text(a.get("abstractText"))
        return [{"heading": "Abstract", "level": 2, "text": txt}] if txt else []
    out = []
    for h in heads:
        parts = []
        for sib in h.next_siblings:
            if getattr(sib, "name", None) == "h4":
                break
            parts.append(sib.get_text(" ") if hasattr(sib, "get_text") else str(sib))
        txt = clean(" ".join(parts))
        if txt:
            out.append({"heading": f"Abstract > {clean(h.get_text(' '))}", "level": 2, "text": txt})
    return out


def jats_sections(xml: bytes) -> list[dict]:
    """Toàn văn JATS -> các mục (heading mang đường dẫn cha), bỏ references/funding/..."""
    root = ET.fromstring(xml)
    body = root.find("body")
    if body is None:
        return []
    out = []

    def para_text(p) -> str:
        return clean(" ".join(p.itertext()))

    def walk(sec, path, level):
        title = clean(" ".join(sec.findtext("title", default="").split()))
        if any(k in title.lower() for k in SKIP_SECTIONS):
            return
        p_path = path + [title] if title else path
        texts = [para_text(p) for p in sec.findall("p")]
        for lst in sec.findall("list"):
            texts += ["- " + para_text(li) for li in lst.findall("list-item")]
        for tw in sec.findall("table-wrap"):  # giữ chú thích bảng, bỏ ô số liệu
            cap = tw.find("caption")
            if cap is not None:
                texts.append("[Bảng] " + para_text(cap))
        txt = "\n".join(t for t in texts if t)
        if txt:
            out.append({"heading": " > ".join(p_path) or "Body", "level": level, "text": txt})
        for sub in sec.findall("sec"):
            walk(sub, p_path, min(level + 1, 6))

    loose = "\n".join(t for t in (para_text(p) for p in body.findall("p")) if t)
    if loose:
        out.append({"heading": "Body", "level": 2, "text": loose})
    for sec in body.findall("sec"):
        walk(sec, [], 2)
    return out


def to_record(a: dict, topic_ids: list[str], query: str) -> dict:
    """Kết quả tìm kiếm -> tham số cho make_doc (sections = tiêu đề + abstract; toàn văn thêm sau)."""
    mesh = [m.get("descriptorName", "") for m in (a.get("meshHeadingList") or {}).get("meshHeading", [])]
    title = html_text(a.get("title"))
    return {
        "id": f"epmc-{a.get('source', 'MED')}-{a.get('id')}",
        "source": NAME,
        "url": f"https://europepmc.org/article/{a.get('source', 'MED')}/{a.get('id')}",
        "title": title,
        "lang": "en",
        "license": a.get("license", "") or "abstract - bản quyền nhà xuất bản",
        "topics": list(topic_ids),
        "sections": [{"heading": title, "level": 1, "text": ""}] + abstract_sections(a),
        "has_fulltext": False,
        "pmid": a.get("pmid", ""),
        "pmcid": a.get("pmcid", ""),
        "doi": a.get("doi", ""),
        "journal": ((a.get("journalInfo") or {}).get("journal") or {}).get("title", ""),
        "year": a.get("pubYear", ""),
        "authors": a.get("authorString", ""),
        "publication_types": (a.get("pubTypeList") or {}).get("pubType", []),
        "mesh_terms": [m for m in mesh if m],
        "keywords": (a.get("keywordList") or {}).get("keyword", []),
        "is_open_access": a.get("isOpenAccess") == "Y",
        "cited_by": a.get("citedByCount", 0),
        "query": query,
    }


def plan_queries(topic, custom: list[str] | None) -> list[str]:
    """Truy vấn của nhóm trong config/sources/europepmc.toml, hoặc --query nếu có."""
    return list(custom) if custom else list(config_list(topic, NAME, "queries"))


def add_arguments(p):
    p.add_argument("--query", action="append", help="truy vấn Europe PMC riêng (lặp lại được), thay cho truy vấn của nhóm")
    p.add_argument("--filter", default=None,
                   help="bộ lọc AND thêm vào mọi truy vấn, thay cho bộ lọc của nhóm (filter trong config/sources/europepmc.toml); "
                        "'' = không lọc")
    p.add_argument("--max", type=int, default=300,
                   help="số bài MỚI tối đa mỗi truy vấn; bài đã có không tính, nên chạy lại cùng lệnh sẽ lấy các bài "
                        "kế tiếp theo thứ hạng (0 = lấy hết)")
    p.add_argument("--fresh", action="store_true",
                   help="dựng lại data/<nhóm>/europepmc.jsonl theo cấu hình hiện tại (vd. sau khi đổi bộ lọc / truy vấn); "
                        "toàn văn đã tải được dùng lại từ data/raw/europepmc")
    p.add_argument("--fulltext", action="store_true", help="tải toàn văn bài Open Access có giấy phép phù hợp")
    p.add_argument("--licenses", default=DEFAULT_LICENSES, help="giấy phép được lấy toàn văn, phân cách dấu phẩy")
    p.add_argument("--sort", default="CITED desc",
                   help="thứ hạng kết quả: 'CITED desc' (trích dẫn nhiều trước), 'P_PDATE_D desc' (mới xuất bản "
                        "trước), '' (mặc định của Europe PMC)")
    p.add_argument("--delay", type=float, default=0.2, help="giây giữa các request")


def attach_fulltext(api, rec: dict, raw: Path) -> bool:
    """Thêm các mục toàn văn JATS vào rec; dùng XML đã lưu trong raw nếu có, không thì tải và lưu lại.
    False nếu không lấy được."""
    cache = raw / f"{rec['pmcid']}.xml"
    try:
        xml = cache.read_bytes() if cache.exists() else api.fulltext(rec["pmcid"])
        body = jats_sections(xml) if xml else []
    except (requests.RequestException, ET.ParseError) as e:
        print(f"[warn] toàn văn {rec['pmcid']}: {e}")
        return False
    if not body:
        return False
    if not cache.exists():
        raw.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(xml)
    rec["sections"] += body
    rec["has_fulltext"] = True
    return True


def run(args, topic) -> Path:
    queries = plan_queries(topic, args.query)
    if args.filter is not None:
        fname, flt = "custom", args.filter
    else:
        filters = load_filters().get("europepmc", {})
        fname = config_option(topic, NAME, OPTIONS, "filter")
        if fname not in filters:
            raise CrawlError(f"config/sources/europepmc.toml [{topic.id}]: filter = {fname!r} không có trong config/filters.toml "
                             f"(có: {', '.join(filters) or '(trống)'})")
        flt = filters[fname]
    out_path, raw = topic_source_path(topic.id, NAME), raw_dir(NAME)
    # --fresh: ghi vào file tạm, xong mới thay file cũ; bị ngắt giữa chừng thì dữ liệu cũ còn nguyên
    target = out_path.with_name(out_path.name + ".new") if args.fresh else out_path
    if args.fresh:
        target.unlink(missing_ok=True)
    allowed = {x.strip().lower() for x in args.licenses.split(",") if x.strip()}
    api = EuropePMC(args.delay, args.sort)

    known = {r["id"] for r in read_jsonl(target)}
    print(f"[run] {topic.id}: {'dựng lại từ đầu' if args.fresh else f'đã có {len(known)} bài'}, {len(queries)} truy vấn")
    saved = ft_ok = 0
    with append_jsonl(target) as write:
        for q in queries:
            query = f"({q}) AND {flt}" if flt else q
            new = skipped = 0
            exhausted = False
            try:
                for a in api.search(query):
                    if "_hitCount" in a:
                        print(f"[search] {topic.id}: {a['_hitCount']} kết quả (bộ lọc {fname}), lấy tối đa "
                              f"{args.max or 'tất cả'} bài mới | {q}")
                        continue
                    rec = to_record(a, [topic.id], q)
                    if not rec["title"]:
                        continue
                    if rec["id"] in known:  # bỏ qua, không tính vào --max
                        skipped += 1
                        continue
                    if args.fulltext and rec["is_open_access"] and rec["pmcid"] and rec["license"].lower() in allowed:
                        ft_ok += attach_fulltext(api, rec, raw)
                    rec["filter"] = fname
                    write(make_doc(**rec))
                    known.add(rec["id"])
                    new += 1
                    saved += 1
                    if args.max and new >= args.max:
                        break
                else:
                    exhausted = True
            except requests.RequestException as e:  # lỗi một truy vấn không dừng cả phiên
                print(f"[error] {topic.id}: {e}")
            print(f"[query] {topic.id}: +{new} bài mới (bỏ qua {skipped} đã có)" + ("; đã hết kết quả" if exhausted else ""))

    if args.fresh:
        target.replace(out_path)
    print(f"[fetch] đã lưu {saved} bài mới" + (f", {ft_ok} có toàn văn" if args.fulltext else ""))
    export_sections_csv(out_path)
    print(f"[done] {topic.id}: {len(known)} tài liệu -> {out_path} (+ .csv)")
    return out_path
