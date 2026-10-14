"""
Làm sạch văn bản Europe PMC ở bước process: bỏ trích dẫn còn sót, câu bản quyền cuối abstract, chú thích bảng không kèm
số liệu. Toàn văn JATS đã bỏ trích dẫn dạng <xref ref-type="bibr"> từ lúc crawl (jats.py); các mẫu dưới đây chủ yếu cho
abstract và toàn văn tải bằng phiên bản crawler cũ.
"""
import re

CITE_NUM = re.compile(r"\s?\[\d+(?:\s*[,–\-\s]\s*\d+)*\]")                  # [1], [1, 2], [3–5], [44 45 46]
CITE_PAREN = re.compile(r"\s?\((?=[^)]*,)\s*\d{1,4}(?:\s*[,–\-]\s*\d{1,4})+\s*\)")  # (3, 5, 7–9)
# chỉ số trên bị dàn phẳng: "...bone exposure. 18 19 20 Nonetheless", "...malnutrition. 1 – 4, 24"
CITE_SUP = re.compile(r"(?<=[.;,)\]])\s+\d{1,3}(?:\s*[,–\-]\s*\d{1,3}|\s+\d{1,3})*(?=\s+[A-Z]|\s*$)", re.M)
CITE_REF = re.compile(r"\s?\((?:see |cf\. )?(?:Fig\.?|Figs\.?|Figure|Table|Supplementary)[^()]{0,40}\)", re.I)
CITE_AUTHOR = re.compile(r"\s?\([^()]{0,200}?\bet al\.?,?\s*(?:19|20)\d{2}[a-z]?[^()]{0,200}\)")
COPYRIGHT = re.compile(r"\s*(?:Copyright\s*)?(?:©|\(c\))\s*(?:19|20)\d{2}\b.*$", re.M | re.I)  # cuối abstract
AUTHOR_EMAIL = re.compile(r"^.{1,80}, Email: \S+@\S+$")  # "Xiu-Xin Liu, Email: x@va.gov." (thông tin liên hệ tác giả)


def clean_text(text: str) -> str:
    """Bước process: bỏ trích dẫn [1], (Table 2), (Smith et al. 2019), chú thích bảng không kèm số liệu và dòng email
    tác giả."""
    text = "\n".join(ln for ln in text.split("\n") if not ln.startswith("[Bảng]") and not AUTHOR_EMAIL.match(ln))
    for pat in (CITE_NUM, CITE_PAREN, CITE_SUP, CITE_REF, CITE_AUTHOR, COPYRIGHT):
        text = pat.sub("", text)
    return re.sub(r" +([,.;:)])", r"\1", text)
