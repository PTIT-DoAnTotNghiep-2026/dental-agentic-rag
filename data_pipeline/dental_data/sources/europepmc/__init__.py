"""
Europe PMC (en): bài tổng quan / tổng quan hệ thống / hướng dẫn lâm sàng (và thử nghiệm lâm sàng nếu nhóm chọn) theo truy
vấn của từng nhóm trong config/sources/europepmc.toml. Europe PMC chứa toàn bộ PubMed và toàn văn Open Access, không cần
API key.

Ưu tiên chất lượng hơn số lượng: mọi bài phải qua kiểm tra đúng nhóm và sàng lọc chất lượng trước khi được lưu; bài bị
loại không tính vào giới hạn. Mỗi truy vấn của một nhóm:
1. ghép với bộ lọc của nhóm (query.py): loại bài pub_types, năm year_from-year_to, tiếng Anh, có abstract, không phải bài
   đã bị rút lại;
2. lượt 1: lấy tối đa --max bài MỚI theo thứ hạng --sort (mặc định số trích dẫn); lượt 2: thêm tối đa `recent` bài mới
   nhất, vì sắp theo trích dẫn gần như bỏ sót bài vài năm gần đây (bài cũ có nhiều thời gian được trích dẫn hơn). Bài mới
   chưa có trích dẫn để chứng tỏ giá trị, nên lượt 2 chỉ lấy loại bài có mức bằng chứng cao (recent_pub_types);
3. loại bài mà nhóm không phải chủ đề chính (relevance.py, min_hits) và bài kém giá trị lâm sàng (quality.py: nghiên cứu
   cơ bản / phòng thí nghiệm / trên động vật theo exclude_title và MeSH, bài cũ ít trích dẫn theo min_citations), trước
   khi tải toàn văn;
4. bài Open Access có giấy phép trong --licenses: tải toàn văn JATS (jats.py), cache data/raw/europepmc/<PMCID>.xml.
   Mặc định loại giấy phép "-nd" (No Derivatives). Abstract của mọi bài thuộc bản quyền nhà xuất bản, chỉ dùng nghiên cứu.

Chạy lại không tải trùng: bài đã có trong data/<nhóm>/europepmc.jsonl (theo id) được bỏ qua và không tính vào giới hạn,
nên mỗi lần chạy lấy thêm các bài kế tiếp theo thứ hạng; bài đã có mà chưa có toàn văn được bổ sung toàn văn khi bật
--fulltext. --fresh dựng lại file của nhóm theo cấu hình hiện tại (toàn văn đọc lại từ cache). Bài thuộc nhiều nhóm có mặt
trong file của từng nhóm; toàn văn chỉ tải một lần.

Làm sạch ở bước process (clean_text, cleaning.py): bỏ trích dẫn còn sót, câu bản quyền, chú thích bảng.
"""
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import requests

from ...schema import make_doc
from ...settings import raw_dir, topic_source_path
from ...storage import append_jsonl, export_sections_csv, read_jsonl, write_jsonl
from ...text import join_sections
from ..base import CrawlError, config_list, config_option
from .api import EuropePMC
from .cleaning import PROCESS_METHOD_HEADINGS, PROCESS_SKIP_HEADINGS, clean_text  # noqa: F401  (hook của nguồn cho bước process)
from .jats import jats_sections
from .quality import compile_patterns, screen
from .query import build_filter, full_query
from .records import abstract_sections, to_record  # noqa: F401
from .relevance import evidence

NAME = "europepmc"
HELP = "Europe PMC (en): review/SR/guideline theo truy vấn của từng nhóm trong config/sources/europepmc.toml"
LABEL = "Europe PMC"
CONFIG_KEY = "queries"
GROUP = "article"
OPTIONS = {
    "pub_types": ["review", "systematic-review", "practice-guideline"],  # loại bài (PUB_TYPE của Europe PMC)
    "year_from": 2010,
    "year_to": 2026,
    "recent": 50,      # số bài mới nhất lấy thêm mỗi truy vấn (0 = không)
    # loại bài của lượt bài mới nhất: bài mới chưa có trích dẫn, chỉ lấy loại có mức bằng chứng cao
    "recent_pub_types": ["systematic-review", "meta-analysis", "practice-guideline"],
    "min_hits": 3,     # số lần abstract phải nhắc nhóm khi tiêu đề không khớp (0 = không kiểm tra lạc đề)
    "min_citations": 0,  # bài cũ hơn quality.CITATION_GRACE năm có ít trích dẫn hơn thì loại (0 = không xét)
    "exclude_title": [],  # regex: tiêu đề khớp thì loại (nghiên cứu cơ bản, phòng thí nghiệm, động vật...)
    "fulltext": False,  # tải toàn văn bài OA, như --fulltext
}
DEFAULT_LICENSES = "cc0,cc by,cc by-sa,cc by-nc,cc by-nc-sa"
RECENT_SORT = "P_PDATE_D desc"


def plan_queries(topic, custom: list[str] | None) -> list[str]:
    """Truy vấn của nhóm trong config/sources/europepmc.toml, hoặc --query nếu có."""
    return list(custom) if custom else list(config_list(topic, NAME, CONFIG_KEY))


def topic_filter(topic, types_key: str = "pub_types") -> str:
    """Bộ lọc của nhóm; types_key = "recent_pub_types" cho lượt bài mới nhất (nhận thêm bài có tiêu đề ghi loại bài, vì bài
    mới thường chưa được gắn loại)."""
    try:
        return build_filter(config_option(topic, NAME, OPTIONS, types_key),
                            config_option(topic, NAME, OPTIONS, "year_from"),
                            config_option(topic, NAME, OPTIONS, "year_to"), by_title=types_key == "recent_pub_types")
    except ValueError as e:
        raise CrawlError(f"config/sources/{NAME}.toml [{topic.id}] {types_key}: {e}") from e


def title_exclusions(topic) -> re.Pattern | None:
    try:
        return compile_patterns(config_option(topic, NAME, OPTIONS, "exclude_title"))
    except re.error as e:
        raise CrawlError(f"config/sources/{NAME}.toml [{topic.id}]: exclude_title có regex lỗi: {e}") from e


def add_arguments(p):
    p.add_argument("--query", action="append", help="truy vấn Europe PMC riêng (lặp lại được), thay cho truy vấn của nhóm")
    p.add_argument("--filter", default=None,
                   help="bộ lọc AND vào mọi truy vấn, thay cho bộ lọc dựng từ pub_types / year_from / year_to của nhóm; "
                        "'' = không lọc")
    p.add_argument("--max", type=int, default=300,
                   help="số bài MỚI tối đa mỗi truy vấn theo --sort; bài đã có không tính, nên chạy lại cùng lệnh sẽ lấy "
                        "các bài kế tiếp theo thứ hạng (0 = lấy hết)")
    p.add_argument("--recent", type=int, default=None,
                   help="số bài mới nhất lấy thêm mỗi truy vấn, thay cho `recent` của nhóm (0 = không)")
    p.add_argument("--fresh", action="store_true",
                   help="dựng lại data/<nhóm>/europepmc.jsonl theo cấu hình hiện tại (vd. sau khi sửa truy vấn / bộ lọc); "
                        "toàn văn đã tải được dùng lại từ data/raw/europepmc")
    p.add_argument("--fulltext", action="store_true",
                   help="tải toàn văn bài Open Access có giấy phép phù hợp (cũng bật bằng fulltext = true trong cấu hình)")
    p.add_argument("--licenses", default=DEFAULT_LICENSES, help="giấy phép được lấy toàn văn, phân cách dấu phẩy")
    p.add_argument("--sort", default="CITED desc",
                   help="thứ hạng của lượt chính: 'CITED desc' (trích dẫn nhiều trước), 'P_PDATE_D desc' (mới xuất bản "
                        "trước), '' (mặc định của Europe PMC)")
    p.add_argument("--delay", type=float, default=0.2, help="giây giữa các request")


def eligible(rec: dict, allowed: set[str]) -> bool:
    """Bài được lấy toàn văn: Open Access, có PMCID, giấy phép trong --licenses."""
    return bool(rec.get("is_open_access") and rec.get("pmcid") and rec.get("license", "").lower() in allowed)


def attach_fulltext(api, rec: dict, raw: Path) -> bool:
    """Thêm các mục toàn văn JATS vào rec; dùng XML đã lưu trong raw nếu có, không thì tải và lưu lại. Bài không có toàn
    văn trên Europe PMC được đánh dấu <PMCID>.missing để các nhóm khác không hỏi lại. False nếu không lấy được."""
    cache, missing = raw / f"{rec['pmcid']}.xml", raw / f"{rec['pmcid']}.missing"
    rec["fulltext_tried"] = True
    if missing.exists():
        return False
    try:
        xml = cache.read_bytes() if cache.exists() else api.fulltext(rec["pmcid"])
        body = jats_sections(xml) if xml else []
    except (requests.RequestException, ET.ParseError) as e:
        print(f"[warn] toàn văn {rec['pmcid']}: {e}")
        rec["fulltext_tried"] = False  # lỗi mạng / XML hỏng: lần sau thử lại
        return False
    raw.mkdir(parents=True, exist_ok=True)
    if not xml:
        missing.touch()
    elif not cache.exists():
        cache.write_bytes(xml)
    if not body:
        return False
    rec["sections"] += body
    rec["has_fulltext"] = True
    if "full_text" in rec:  # bản ghi đã tạo bằng make_doc (bổ sung toàn văn cho bài đã có)
        rec["full_text"] = join_sections(rec["sections"])
    return True


def backfill_fulltext(api, path: Path, raw: Path, allowed: set[str], topic_id: str) -> int:
    """Bài đã có trong file mà chưa có toàn văn (crawl trước đó không bật --fulltext): tải toàn văn, ghi lại file."""
    docs = read_jsonl(path)
    todo = [r for r in docs if not r.get("has_fulltext") and not r.get("fulltext_tried") and eligible(r, allowed)]
    if not todo:
        return 0
    print(f"[fulltext] {topic_id}: bổ sung toàn văn cho {len(todo)} bài đã có")
    ok = sum(attach_fulltext(api, r, raw) for r in todo)
    tmp = path.with_name(path.name + ".tmp")
    write_jsonl(tmp, docs)
    tmp.replace(path)
    return ok


def run(args, topic) -> Path:
    queries = plan_queries(topic, args.query)
    custom = args.filter is not None
    flt = args.filter if custom else topic_filter(topic)
    recent = args.recent if args.recent is not None else config_option(topic, NAME, OPTIONS, "recent")
    min_hits = config_option(topic, NAME, OPTIONS, "min_hits")
    min_citations = config_option(topic, NAME, OPTIONS, "min_citations")
    exclude = title_exclusions(topic)
    fulltext = args.fulltext or config_option(topic, NAME, OPTIONS, "fulltext")
    allowed = {x.strip().lower() for x in args.licenses.split(",") if x.strip()}
    # lượt chính theo --sort, rồi lượt bài mới nhất (bỏ khi --max 0 đã lấy hết hoặc lượt chính đã sắp theo ngày)
    passes = [(args.sort, args.max, flt)]
    if recent > 0 and args.max > 0 and args.sort != RECENT_SORT:
        passes.append((RECENT_SORT, recent, flt if custom else topic_filter(topic, "recent_pub_types")))

    out_path, raw = topic_source_path(topic.id, NAME), raw_dir(NAME)
    # --fresh: ghi vào file tạm, xong mới thay file cũ; bị ngắt giữa chừng thì dữ liệu cũ còn nguyên
    target = out_path.with_name(out_path.name + ".new") if args.fresh else out_path
    if args.fresh:
        target.unlink(missing_ok=True)
    api = EuropePMC(args.delay)
    ft_ok = backfill_fulltext(api, target, raw, allowed, topic.id) if fulltext and not args.fresh else 0

    known = {r["id"] for r in read_jsonl(target)}
    print(f"[run] {topic.id}: {'dựng lại từ đầu' if args.fresh else f'đã có {len(known)} bài'}, {len(queries)} truy vấn"
          f" | bộ lọc: {flt or '(không)'}")
    saved = 0
    reported: set[str] = set()  # bài bị loại đã báo, không báo lại ở truy vấn / lượt sau
    dropped = Counter()  # lý do loại -> số bài (mỗi bài đếm một lần)
    with append_jsonl(target) as write:
        for q in queries:
            for sort, limit, pass_filter in passes:
                new = skipped = rejected = 0
                exhausted = False
                try:
                    for a in api.search(full_query(q, pass_filter), sort):
                        if "_hitCount" in a:
                            print(f"[search] {topic.id}: {a['_hitCount']} kết quả, sắp '{sort or 'mặc định'}', lấy "
                                  f"tối đa {limit or 'tất cả'} bài mới | {q}")
                            continue
                        rec = to_record(a, [topic.id], q)
                        if not rec["title"]:
                            continue
                        if rec["id"] in known:  # bỏ qua, không tính vào giới hạn
                            skipped += 1
                            continue
                        ok, why = evidence(topic, rec, min_hits)
                        reason = None if ok else f"lạc đề ({why})"
                        reason = reason or screen(a, rec, exclude, min_citations)
                        if reason:
                            rejected += 1
                            if rec["id"] not in reported:
                                reported.add(rec["id"])
                                dropped[reason.split(" (")[0]] += 1
                                print(f"[skip] {reason}: {rec['title'][:90]}")
                            continue
                        if fulltext and eligible(rec, allowed):
                            ft_ok += attach_fulltext(api, rec, raw)
                        rec["filter"], rec["ranking"] = pass_filter, sort
                        write(make_doc(**rec))
                        known.add(rec["id"])
                        new += 1
                        saved += 1
                        if limit and new >= limit:
                            break
                    else:
                        exhausted = True
                except requests.RequestException as e:  # lỗi một truy vấn không dừng cả phiên
                    print(f"[error] {topic.id}: {e}")
                print(f"[query] {topic.id}: +{new} bài mới (bỏ qua {skipped} đã có, loại {rejected})"
                      + ("; đã hết kết quả" if exhausted else ""))

    if args.fresh:
        target.replace(out_path)
    print(f"[fetch] đã lưu {saved} bài mới" + (f", {ft_ok} bài có thêm toàn văn" if fulltext else ""))
    if dropped:
        print(f"[filter] {topic.id}: loại {sum(dropped.values())} bài: "
              + ", ".join(f"{k} {n}" for k, n in dropped.most_common()))
    export_sections_csv(out_path)
    print(f"[done] {topic.id}: {len(known)} tài liệu -> {out_path} (+ .csv)")
    return out_path
