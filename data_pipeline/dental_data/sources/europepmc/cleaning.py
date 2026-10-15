"""
Làm sạch văn bản Europe PMC ở bước process: bỏ trích dẫn còn sót, câu bản quyền cuối abstract, chú thích bảng không kèm
số liệu, câu khuôn mẫu của nhà xuất bản; tách chữ bị dính giữa các mục abstract. Toàn văn JATS đã bỏ trích dẫn dạng
<xref ref-type="bibr"> từ lúc crawl (jats.py); các mẫu dưới đây chủ yếu cho abstract và toàn văn tải bằng phiên bản
crawler cũ.

PROCESS_SKIP_HEADINGS, PROCESS_METHOD_HEADINGS: hook của nguồn cho bước process (pipeline/process/clean.py), bổ sung cho mẫu chung các
biến thể tiêu đề mục hành chính / phương pháp của Europe PMC (so với từng cấp heading, chữ thường).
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
# câu khuôn mẫu của nhà xuất bản (Cureus, Frontiers...) và dòng ORCID: cả dòng
PUBLISHER_LINE = re.compile(
    r"^(The content published in Cureus is|All claims expressed in this article are solely"
    r"|The authors?(\(s\))? (declared?|confirm|verify)\b.{0,40}generative AI|Any alternative text \(alt text\)"
    r"|(Publisher.?s note|Generative AI statement|Orcid)$)|orcid\.org/", re.I)
# mục abstract dính vào câu trước khi API bỏ thẻ không chèn khoảng trắng: "inconsistent.Low-certainty",
# "meta-analysisMethods The search"
GLUED_SENTENCE = re.compile(r"(?<=[a-z]{2}[.!?])(?=[A-Z][a-z])")
GLUED_HEADING = re.compile(
    r"(?<=[a-z]{3})(?=(?:Background|Objectives?|Aims?|Purpose|Design|Setting|Participants|Interventions?|Methods?"
    r"|Materials?|Results?|Conclusions?|Data|Selection|Search|Main|Authors?|Limitations?|Low|Moderate|High|Very)"
    r"(?:[\s\-:,.]|$))")
URLISH = re.compile(r"@|://|www\.", re.I)  # email / URL: không tách ("Ryan.Quock@uth.edu", "www.ClinicalTrials.gov")


def _unglue(text: str) -> str:
    def fix(m):
        token = m.group(0)
        return token if URLISH.search(token) else GLUED_HEADING.sub(" ", GLUED_SENTENCE.sub(" ", token))
    return re.sub(r"\S+", fix, text)

# biến thể tiêu đề mục hành chính chưa có trong mẫu chung ("Authors’ contributions" với dấu nháy cong...)
PROCESS_SKIP_HEADINGS = re.compile(
    r"author.{0,3}contribution|^contributors?$|^author information$|availability of (data|materials|supporting)"
    r"|^((data|code|sample|materials?)( and materials?)? )?availability( statement)?$|consent for publication"
    r"|^patient consent|trial registration|^registration( and protocol)?$|publisher.?s note|generative ai statement"
    r"|^(ai |authorship )?disclosures?( statement)?$|^orcid$|financial support|sponsorship|^disclaimer$")
# biến thể tiêu đề mục phương pháp (Cochrane: "Data collection and analysis", "Selection of studies", "Types of ...")
PROCESS_METHOD_HEADINGS = re.compile(
    r"^(\d+(\.\d+)*\.?\s*)?(data collection and analysis|selection of studies|methods? and materials?"
    r"|methods?, materials?|study design|statistical analyses|search methods for identification of studies"
    r"|types of (studies|participants|interventions|outcome measures)|methods? and design|method of the review\b.*)$")


def clean_text(text: str) -> str:
    """Bước process: bỏ trích dẫn [1], (Table 2), (Smith et al. 2019), chú thích bảng không kèm số liệu, dòng email
    tác giả, câu khuôn mẫu của nhà xuất bản, dòng ORCID; tách chữ dính giữa các mục abstract."""
    text = "\n".join(ln for ln in text.split("\n") if not ln.startswith("[Bảng]") and not AUTHOR_EMAIL.match(ln)
                     and not PUBLISHER_LINE.search(ln))
    text = _unglue(text)
    for pat in (CITE_NUM, CITE_PAREN, CITE_SUP, CITE_REF, CITE_AUTHOR, COPYRIGHT):
        text = pat.sub("", text)
    return re.sub(r" +([,.;:)])", r"\1", text)
