"""
Làm sạch văn bản Vinmec ở bước process: bỏ quảng cáo / đặt lịch khám, tên bác sĩ tư vấn, lời chào và lời kết khuôn mẫu, và
với bài hỏi đáp thì bỏ dòng tên - năm sinh của người hỏi.
"""
import re

# đoạn quảng cáo / đặt lịch khám, bỏ khi đọc trang và ở bước process
JUNK_LINE = re.compile(
    r"^(-\s*)?(Để đặt lịch khám|Để được tư vấn|Quý khách (có thể|vui lòng)|Tải và đặt lịch khám|Đăng ký khám|"
    r"Bệnh viện Đa khoa Quốc tế Vinmec là|Bài viết (này )?(được|có) tham vấn|Bài viết này được viết cho|"
    r"Theo dõi website Bệnh viện|Hotline|Bấm số HOTLINE|Mời Quý khách|Khách hàng có thể (trực tiếp )?đến hệ thống|"
    r"\((?:ĐT|E)\))", re.IGNORECASE)  # "(ĐT) 1800 6091; (E) info@..." liên hệ nhà tài trợ
# dòng khuôn mẫu của bài tư vấn / hỏi đáp: tên bác sĩ, lời chào, lời kết, mời đến Vinmec; chỉ bỏ ở bước process
BOILERPLATE_LINE = re.compile(
    r"^(Bài viết được (tư vấn chuyên môn|viết) bởi|Được giải đáp bởi|Chào (bạn|bác sĩ)\b[,!. ]*$|"
    r"Với câu hỏi .*(giải đáp|trả lời) như sau|Nếu bạn còn thắc mắc .*Vinmec|Cảm ơn bạn đã tin tưởng|"
    r"Trân trọng!?$|Chúc bạn có)", re.IGNORECASE)


def clean_text(text: str) -> str:
    """Bước process: bỏ dòng quảng cáo / đặt lịch khám còn sót, tên bác sĩ tư vấn, lời chào / lời kết khuôn mẫu, và với
    bài hỏi đáp thì bỏ dòng tên - năm sinh của người hỏi (dòng ngay trước "Trả lời")."""
    lines = text.split("\n")
    if lines and lines[0] == "Hỏi" and "Trả lời" in lines:
        del lines[lines.index("Trả lời") - 1]
    return "\n".join(ln for ln in lines if not JUNK_LINE.match(ln) and not BOILERPLATE_LINE.match(ln))
