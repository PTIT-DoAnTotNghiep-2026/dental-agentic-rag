"""
Làm sạch văn bản Vinmec ở bước process: bỏ quảng cáo / đặt lịch khám, khối quảng cáo thực phẩm bảo vệ sức khỏe, danh sách
link "tìm hiểu thêm", tên bác sĩ tư vấn, lời chào và lời kết khuôn mẫu, và với bài hỏi đáp thì bỏ dòng tên - năm sinh của
người hỏi.
"""
import re

# đoạn quảng cáo / đặt lịch khám, bỏ khi đọc trang và ở bước process
JUNK_LINE = re.compile(
    r"^(-\s*)?(Để đặt lịch khám|Để được tư vấn|Quý khách (có thể|vui lòng)|Tải và đặt lịch khám|Đăng ký khám|"
    r"Bệnh viện Đa khoa Quốc tế Vinmec là|Bài viết (này )?(được|có) tham vấn|Bài viết này được viết cho|"
    r"Theo dõi website Bệnh viện|Hotline|Bấm số HOTLINE|Mời Quý khách|Khách hàng có thể (trực tiếp )?đến hệ thống|"
    r"\((?:ĐT|E)\))", re.IGNORECASE)  # "(ĐT) 1800 6091; (E) info@..." liên hệ nhà tài trợ
# đoạn có số điện thoại liên hệ ở bất kỳ vị trí nào: "... Hà Nội Tel: 04 6664 6868/ Fax: ... Hotline: ..."
CONTACT_LINE = re.compile(r"\b(Tel|Fax|Hotline|ĐT|SĐT|Điện thoại)\s*:\s*[(+]?\d", re.IGNORECASE)
# dòng khuôn mẫu của bài tư vấn / hỏi đáp: tên bác sĩ, lời chào, lời kết, mời đến Vinmec; chỉ bỏ ở bước process
BOILERPLATE_LINE = re.compile(
    r"^(Bài viết được (tư vấn chuyên môn|viết) bởi|Được giải đáp bởi|Chào (bạn|bác sĩ)\b[,!. ]*$|"
    r"Với câu hỏi .*(giải đáp|trả lời) như sau|Nếu bạn còn thắc mắc .*Vinmec|Cảm ơn bạn đã tin tưởng|"
    r"Trân trọng!?$|Chúc bạn có)", re.IGNORECASE)
# lời mời / link còn sót: "Để đăng ký khám và điều trị...", "Nếu như bạn cần được tư vấn ... đặt hẹn", ">>> <tên bài>"
PROMO_LINE = re.compile(
    r"^(Để đăng ký khám|Hãy thường xuyên truy cập website|Nếu (như )?bạn cần (được )?tư vấn.*(đặt hẹn|đặt lịch|liên hệ)"
    r"|>>>)", re.IGNORECASE)
# khối quảng cáo sản phẩm tài trợ: "Thực Phẩm bảo vệ sức khỏe LAMINKID I:" ... "Chịu trách nhiệm về chất lượng sản phẩm:"
# rồi các dòng "- <công ty / địa chỉ / liên hệ>"
PRODUCT_START = re.compile(r"^Thực phẩm bảo vệ sức khỏe\b", re.IGNORECASE)
PRODUCT_END = re.compile(r"^Chịu trách nhiệm về chất lượng sản phẩm", re.IGNORECASE)
PRODUCT_MAX_LINES = 12
# "Cha mẹ có thể tìm hiểu thêm:" rồi các dòng tên bài liên quan (ngắn, không kết thúc bằng dấu chấm)
SEE_ALSO = re.compile(r"tìm hiểu thêm:$", re.IGNORECASE)


def _drop_product_blocks(lines: list[str]) -> list[str]:
    """Bỏ khối quảng cáo sản phẩm; không thấy dòng "Chịu trách nhiệm..." trong PRODUCT_MAX_LINES dòng thì chỉ bỏ dòng mở."""
    out, i = [], 0
    while i < len(lines):
        if not PRODUCT_START.match(lines[i]):
            out.append(lines[i])
            i += 1
            continue
        end = next((j for j in range(i + 1, min(i + PRODUCT_MAX_LINES, len(lines))) if PRODUCT_END.match(lines[j])),
                   None)
        if end is None:
            i += 1
            continue
        i = end + 1
        while i < len(lines) and lines[i].startswith("-"):
            i += 1
    return out


def _drop_see_also(lines: list[str]) -> list[str]:
    out, in_list = [], False
    for ln in lines:
        if SEE_ALSO.search(ln):
            in_list = True
            continue
        if in_list and len(ln) <= 120 and not ln.endswith("."):
            continue
        in_list = False
        out.append(ln)
    return out


def clean_text(text: str) -> str:
    """Bước process: bỏ dòng quảng cáo / đặt lịch khám còn sót, đoạn có số điện thoại liên hệ, khối quảng cáo sản phẩm,
    danh sách link "tìm hiểu thêm", tên bác sĩ tư vấn, lời chào / lời kết khuôn mẫu, và với bài hỏi đáp thì bỏ dòng tên -
    năm sinh của người hỏi (dòng ngay trước "Trả lời")."""
    lines = text.split("\n")
    if lines and lines[0] == "Hỏi" and "Trả lời" in lines:
        del lines[lines.index("Trả lời") - 1]
    lines = _drop_see_also(_drop_product_blocks(lines))
    return "\n".join(ln for ln in lines if not JUNK_LINE.match(ln) and not BOILERPLATE_LINE.match(ln)
                     and not PROMO_LINE.match(ln) and not CONTACT_LINE.search(ln))
