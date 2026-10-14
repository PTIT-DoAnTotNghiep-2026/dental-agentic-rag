"""
Kiểm tra bài có thật sự nói về nhóm bệnh đang crawl, sau khi đã chọn bài theo tiêu đề.

title_patterns của nguồn này rộng (để không sót bài), nên có bài khớp tiêu đề nhưng lạc đề: "chải răng" khớp bài video âm
nhạc cho học sinh, "fluor" khớp bài đo nồng độ fluor trong nước uống. Một bài được giữ khi có bằng chứng về chính nhóm này:
tiêu đề khớp từ khóa của nhóm, hoặc tóm tắt nhắc nhóm ít nhất `min_hits` lần, hoặc từ khóa tác giả khớp và tóm tắt nhắc
nhóm ít nhất một lần. "Từ khóa của nhóm" là từ khóa trong config/topics/<nhóm>.toml cộng evidence_patterns của nhóm trong
config/sources/tapchiyhoctphcm.toml (cho cụm mà nhóm chưa có từ khóa, vd. "kiểm soát mảng bám" của nhóm viêm lợi).
"""
import re
import unicodedata

from ...topics import count_hits


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")


def evidence(topic, extra: re.Pattern | None, title: str, abstract: str, keywords: list[str], min_hits: int):
    """(True, "") nếu bài có bằng chứng về nhóm, không thì (False, lý do)."""
    def hits(text: str) -> int:
        return count_hits(text, topic) + (len(extra.findall(_nfc(text))) if extra else 0)

    def matches(text: str) -> bool:
        return bool(topic.pattern.search(_nfc(text)) or (extra and extra.search(_nfc(text))))

    n = hits(abstract)
    if matches(title) or n >= min_hits or (n and matches(" | ".join(keywords))):
        return True, ""
    return False, f"tiêu đề không khớp nhóm {topic.id}, tóm tắt {n} từ khóa"
