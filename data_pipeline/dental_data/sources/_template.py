"""
FILE MẪU cho nguồn mới (trang web HTML). File này không được chạy vì tên bắt đầu bằng "_". Cách dùng:

1. Chép file này thành dental_data/sources/<tên_nguồn>.py (chữ thường, số, dấu _; không bắt đầu bằng "_").
2. Sửa NAME (phải trùng tên file, dấu _ thành -: file nha_khoa_abc.py -> NAME = "nha-khoa-abc"), HELP, LABEL, GROUP,
   BASE, LICENSE, LANG; sửa parse() cho hợp với cấu trúc HTML của trang, sửa clean_text() nếu trang có dòng rác riêng.
3. Tạo file cấu hình config/sources/<NAME>.toml, mỗi nhóm bệnh dùng nguồn này một mục [<id nhóm>], vd.:
       skip_headings = ["Bài viết liên quan"]             # (tùy chọn, xem OPTIONS) cấp gốc = mặc định cho mọi nhóm
       [sau-rang]
       pages = ["duong-dan/bai-1", "duong-dan/bai-2"]     # CONFIG_KEY: đường dẫn sau BASE
       [hoi-mieng]
       pages = ["duong-dan/bai-3"]
       skip_headings = []                                 # ghi đè riêng cho nhóm này
4. Chép tests/sources/test_template.py thành tests/sources/test_<tên_nguồn>.py, thay HTML mẫu bằng HTML thật của trang.
5. python -m pytest, rồi: python -m dental_data list  (nguồn mới hiện ở các nhóm đã khai báo, không có [warn])
                          python -m dental_data crawl <NAME> --topic all
Chương trình tự nhận ra file nguồn mới, không phải đăng ký ở đâu khác; bước xử lý, thống kê và test đọc thông tin của
nguồn từ các hằng số dưới đây; mỗi nguồn gồm ba file riêng (module, cấu hình, test).

Trước khi crawl một trang: đọc điều khoản sử dụng, ghi giấy phép vào LICENSE. WebFetcher tự đọc robots.txt, nghỉ --delay
giây giữa các request và lưu HTML vào data/raw/<NAME>/ để sửa parse() mà không phải tải lại.
"""
import re
from pathlib import Path

from bs4 import BeautifulSoup

from ..schema import make_doc
from ..settings import raw_dir
from ..text import clean, slugify
from .base import CrawlError, WebFetcher, config_list, config_option, save_docs

NAME = "template"  # = tên file (dấu _ thành -) = config/sources/template.toml = tên file kết quả data/<nhóm>/template.jsonl
HELP = "Nguồn mẫu (vi): các trang khai báo trong config/sources/template.toml"
LABEL = "Trang mẫu"  # tên hiển thị trên hình thống kê
CONFIG_KEY = "pages"  # khóa danh sách chính trong mỗi mục [<nhóm>] của config/sources/<NAME>.toml
GROUP = "vi"  # loại nguồn: "vi" (tiếng Việt), "en-web" (tiếng Anh phổ thông), "article" (bài báo khoa học)
# Tùy chọn đặt được trong config/sources/<NAME>.toml (cấp gốc hoặc mục [<nhóm>]), kèm giá trị mặc định (khóa khác bị
# báo lỗi)
OPTIONS = {"skip_headings": []}  # tiêu đề mục (h2-h4) bỏ qua, cùng các đoạn bên dưới
BASE = "https://example.com"
LICENSE = "Ghi giấy phép / điều khoản của trang ở đây"
LANG = "vi"  # "vi" hoặc "en"

# phần tử không mang nội dung, bỏ trước khi đọc chữ
NOISE = "script, style, noscript, nav, footer, header, form, button, iframe"
# dòng rác riêng của trang, bỏ ở bước process (clean_text)
JUNK_LINE = re.compile(r"^(Chia sẻ|Xem thêm:).*$")


def page_url(path: str) -> str:
    return f"{BASE}/{path.strip('/')}"


def page_id(path: str) -> str:
    """id tài liệu: duy nhất trong nguồn, ổn định giữa các lần chạy."""
    return f"{NAME}-{slugify(path)}"


def parse(html: str, skip_headings=()) -> dict:
    """HTML một bài -> {"title", "sections"}. Mỗi mục: heading, level (1 = tiêu đề bài, 2-4 = h2-h4), text."""
    soup = BeautifulSoup(html, "lxml")
    main = soup.find("article") or soup.find("main") or soup.body  # vùng chứa nội dung bài: sửa cho hợp với trang
    if main is None:
        raise ValueError("trang không có nội dung (không thấy <body>)")
    for tag in main.select(NOISE):
        tag.decompose()
    h1 = main.find("h1") or soup.find("h1")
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
        if skipping or (el.name == "p" and el.find_parent("li")):  # <p> trong <li> đã được đọc cùng <li>
            continue
        txt = clean(el.get_text(" "))
        if not txt:
            continue
        cur = sections[-1]
        cur["text"] = (cur["text"] + "\n" + ("- " if el.name == "li" else "") + txt).strip()
    return {"title": title, "sections": [s for s in sections if s["text"] or s["level"] == 1]}


def clean_text(text: str) -> str:
    """Bước process: làm sạch riêng của nguồn, chạy sau phần chuẩn hóa chung (Unicode, khoảng trắng, gạch đầu dòng).
    Không có gì riêng thì xóa hàm này."""
    return "\n".join(ln for ln in text.split("\n") if not JUNK_LINE.match(ln))


def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help=f"tải lại cả trang đã có HTML trong data/raw/{NAME}")
    p.add_argument("--ignore-missing-robots", action="store_true")


def run(args, topic) -> Path:
    pages = config_list(topic, NAME, CONFIG_KEY)  # danh sách trong mục [<nhóm>]; báo lỗi nếu viết nhầm thành chuỗi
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
        except Exception as e:  # một trang lỗi không làm dừng cả nguồn
            print(f"[error] {path}: {e}")
            continue
        if not p["title"]:
            print(f"[warn] bỏ qua {path}: không tìm thấy tiêu đề (<h1>), kiểm tra parse()")
            continue
        docs.append(make_doc(id=page_id(path), source=NAME, url=url, title=p["title"], lang=LANG, license=LICENSE,
                             topics=[topic.id], sections=p["sections"]))
        print(f"[{i}/{len(pages)}] {p['title']}")
    return save_docs(topic, NAME, docs)
