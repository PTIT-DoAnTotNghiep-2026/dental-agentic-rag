"""
Bệnh viện Đa khoa Tâm Anh (https://tamanhhospital.vn):
Các bài viết cẩm nang bệnh học, kiến thức chuyên khoa Răng Hàm Mặt theo khai báo trong config/sources/tamanh.toml.
"""
import re
from pathlib import Path

from bs4 import BeautifulSoup, Comment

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

NOISE = (
    "script, style, noscript, nav, footer, header, form, button, iframe, svg, figure, figcaption, "
    "#ftwp-container-outer, .detail_post_cgia, .boxbs_dungten, .content_insert, .div_over, "
    ".click_share, .navbar-form, .div_tool, aside.div_ggnews, "
    "aside, .sidebar, [class*='sidebar'], [class*='popup'], [class*='modal'], "
    "[class*='hotline'], [class*='zalo'], [class*='chat'], [class*='banner'], "
    "[class*='booking'], [class*='related'], [class*='share'], [class*='comment'], "
    ".bg_chat, .bg_chatfb, .ggnews_modal, .call_hotline, .call_zalo, .chat-widget, "
    ".div_related_bytag, .div_related_bycat, #commentform, .comment-respond, "
    ".wp-caption, .wp-caption-text"
)
JUNK_LINE = re.compile(
    r"^("
    r"Chia sẻ:?|Xem thêm:?|>>>\s*Xem thêm:?|Hotline:?|Tổng đài:?|Điện thoại:?|Địa chỉ:?|Cơ sở \d+:?|Phòng khám:?|Email:?|Website:?|Fanpage:?|Zalo:?|"
    r"HỆ THỐNG BỆNH VIỆN.*|"
    r"Nguồn:?|Nguồn ảnh:?|Ảnh:?|Ảnh minh họa:?|Hình \d+:?|Video:?|"
    r"Để đặt lịch|Đặt lịch khám|Đặt lịch hẹn|Đăng ký khám|Quý khách vui lòng|Để biết thêm thông tin|"
    r"Người bệnh có thể đến khám|Hãy liên hệ|Mọi thắc mắc xin vui lòng|Liên hệ ngay|"
    r"Bài viết được tư vấn|Mọi thông tin.*chỉ mang tính chất tham khảo|"
    r"Thông tin trong bài viết chỉ mang tính chất tham khảo|"
    r"Đến với chuyên khoa Răng Hàm Mặt.*|"
    r"(Lo ngại|Gặp khó khăn|Xua tan nỗi lo|Lo lắng|Khó chịu vì|Phát hiện .* và muốn|Muốn .* với|Lên lịch hẹn với nha sĩ nếu).*|"
    r".*Các (chuyên gia|bác sĩ) nha khoa tại Bệnh viện Tâm Anh.*|"
    r".*Đặt lịch khám tại Bệnh viện Tâm Anh.*|"
    r".*Tại Bệnh viện Tâm Anh.*(Đặt lịch khám|Liên hệ ngay|thăm khám với bác sĩ|bạn sẽ được|đội ngũ chuyên gia).*|"
    r".*Phục hồi men răng hiệu quả tại Bệnh viện Tâm Anh.*|"
    r".*Đặt lịch khám ngay.*|"
    r"Lý do nên .* tại (BVĐK|Bệnh viện) Tâm Anh.*|"
    r"Kiểm tra sức khỏe răng miệng định kỳ tại.*BVĐK Tâm Anh.*|"
    r"Chuyên khoa Răng Hàm Mặt, Bệnh viện Đa khoa Tâm Anh.*|"
    r"Chuyên khoa Răng Hàm Mặt BVĐK Tâm Anh.*|"
    r"Chuyên khoa Răng Hàm Mặt, BVĐK Tâm Anh.*|"
    r"Khoa Răng Hàm Mặt.*(hệ thống BVĐK Tâm Anh|BVĐK Tâm Anh|Bệnh viện Đa khoa Tâm Anh).*|"
    r"Các chuyên gia tại Bệnh viện Tâm Anh cung cấp.*|"
    r"Cần giải pháp .* để bảo vệ nụ cười\?.*|"
    r"Nếu bạn đang băn khoăn .* hãy chọn đến .* BVĐK Tâm Anh.*|"
    r"Nếu có nhu cầu .* bạn có thể đến ngay .* BVĐK Tâm Anh.*|"
    r"Bạn đang cần .* và muốn tìm một địa chỉ .* uy tín.*|"
    r"Đặt biệt, chuyên khoa Răng Hàm Mặt, BVĐK Tâm Anh.*|"
    r"Ngoài ra, chuyên khoa Răng Hàm Mặt còn liên tục cập nhật.*|"
    r"Phương pháp .* tại Bệnh viện Tâm Anh mang lại.*|"
    r"Nạo túi nha chu .* tại Bệnh viện Tâm Anh.*|"
    r"Kỹ thuật cạo vôi răng tại BVĐK Tâm Anh với thiết bị.*|"
    r"Bác sĩ tại BVĐK Tâm Anh đều có trình độ.*|"
    r"BVĐK Tâm Anh sở hữu hệ thống.*|"
    r"Vật liệu hàn tại BVĐK Tâm Anh.*|"
    r"Đội ngũ nhân viên tại BVĐK Tâm Anh.*|"
    r"BVĐK Tâm Anh cam kết.*|"
    r"Tại BVĐK Tâm Anh, chuyên khoa Răng Hàm Mặt.*|"
    r"Với những lý do trên, BVĐK Tâm Anh.*|"
    r"Chi phí dịch vụ .* tại BVĐK Tâm Anh.*|"
    r"-? ?(Thủ tục đơn giản|Cơ sở vật chất toàn diện|Đội ngũ nhân viên chăm sóc khách hàng|Chuyên gia, bác sĩ và kỹ thuật viên được đào tạo chuyên sâu|Chọn bác sĩ, đặt lịch khám|Hỗ trợ thanh toán BHYT|Tiến sĩ, Thạc sĩ, bác sĩ đầu ngành|Khu phòng nội trú, phòng khám chuẩn khách sạn|Dịch vụ chăm sóc tận tâm|Máy piezotome|Máy cạo vôi răng Pyon 2|Đèn quang trùng hợp công nghệ LED)"
    r").*$",
    re.I,
)

# Loại bỏ các nội dung không cần thiết theo quy chuẩn y khoa:
# - Tuyển dụng, việc làm: không có giá trị kiến thức bệnh học
# - Ưu đãi, khuyến mãi, voucher: nội dung thương mại, biến động theo thời gian
# - Site thành viên bên ngoài (ivfta.com, tamri.vn...): chỉ tập trung domain chính tamanhhospital.vn
BLOCKED_PATTERNS = re.compile(
    r"(tuyen-dung|job|career|"
    r"uu-dai|khuyen-mai|voucher|giam-gia|"
    r"ivfta\.com|tamri\.vn)",
    re.I,
)


def page_url(path: str) -> str:
    path = path.strip("/")
    return f"{BASE}/{path}/"


def page_id(path: str) -> str:
    return f"{NAME}-{slugify(path)}"


SKIP_HEADING_PATTERNS = re.compile(
    r"^("
    r"đặt lịch khám|bài viết liên quan|bài viết khác|xem thêm|chuyên gia tư vấn|thông tin liên hệ|câu hỏi thường gặp|faq|"
    r"bảng giá.*|chi phí.*tại.*tâm anh.*|"
    r"(vì sao|lý do) nên.*tại.*tâm anh.*|"
    r"dịch vụ.*tại.*tâm anh.*|"
    r"(khám và )?điều trị.*tại.*tâm anh.*|"
    r"phẫu thuật.*an toàn tại.*tâm anh.*|"
    r"cạo vôi răng.*tại.*tâm anh.*|"
    r"nạo túi nha chu.*tại.*tâm anh.*|"
    r"phục hồi.*tại.*tâm anh.*"
    r")$",
    re.I,
)


def parse(html: str, skip_headings=()) -> dict:
    """HTML một bài viết -> {"title", "sections", "breadcrumbs"}."""
    soup = BeautifulSoup(html, "lxml")

    # 1. Trích xuất breadcrumbs (nếu có) làm metadata trước khi bóc tách nội dung
    breadcrumbs = []
    bc_el = soup.select_one(".div_breadcrumb, ol.breadcrumb, [class*='breadcrumb']")
    if bc_el:
        bc_items = [clean(a.get_text(" ")) for a in bc_el.find_all(["a", "span", "li"]) if a.get_text(strip=True)]
        breadcrumbs = list(dict.fromkeys([b for b in bc_items if b and b not in (">", "/", "»")]))

    # 2. Xóa sạch comment HTML (<!-- ... -->)
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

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
            skipping = (heading.lower() in skip) or bool(SKIP_HEADING_PATTERNS.match(heading))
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

    return {
        "title": title,
        "sections": [s for s in sections if s["text"] or s["level"] == 1],
        "breadcrumbs": breadcrumbs,
    }


# câu mời đặt lịch khám tại bệnh viện nằm giữa dòng nội dung; lời khuyên đi khám chung ("nên đặt lịch hẹn với nha sĩ")
# không nhắc Tâm Anh nên được giữ
BOOKING_SENTENCE = re.compile(r"[^.!?\n]*đặt lịch[^.!?\n]*Tâm Anh[^.!?\n]*[.!?]?", re.IGNORECASE)


def clean_text(text: str) -> str:
    """Bước process: bỏ dòng rác và câu mời đặt lịch khám tại Tâm Anh."""
    lines = (BOOKING_SENTENCE.sub("", ln).strip() for ln in text.split("\n") if not JUNK_LINE.match(ln))
    return "\n".join(ln for ln in lines if ln)


def add_arguments(p):
    p.add_argument("--delay", type=float, default=2.0, help="giây giữa các request")
    p.add_argument("--refresh", action="store_true", help=f"tải lại cả trang đã có HTML trong data/raw/{NAME}")
    p.add_argument("--ignore-missing-robots", action="store_true")


def run(args, topic) -> Path:
    pages = config_list(topic, NAME, CONFIG_KEY)
    skip_headings = config_option(topic, NAME, OPTIONS, "skip_headings")
    print(f"[plan] {topic.id}: {len(pages)} trang {NAME}")
    web = WebFetcher(BASE, args.delay, args.ignore_missing_robots)
    if hasattr(web, "session") and hasattr(web.session, "headers"):
        web.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        })
    raw = raw_dir(NAME)
    docs = []
    for i, path in enumerate(pages, 1):
        if BLOCKED_PATTERNS.search(path):
            print(f"[skip] loại bỏ {path}: thuộc danh sách loại trừ (tuyển dụng, ưu đãi, site thành viên)")
            continue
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
                             topics=[topic.id], sections=p["sections"], breadcrumbs=p.get("breadcrumbs", [])))
        print(f"[{i}/{len(pages)}] {p['title']}")
    return save_docs(topic, NAME, docs)

