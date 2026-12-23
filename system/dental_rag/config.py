"""Cấu hình của hệ thống: tài khoản Hugging Face, nhóm bệnh, tham số tìm kiếm, JSON schema của ROUTE / CHECK, luật an toàn và các câu trả lời cố định."""

import re
import unicodedata


# Hai tài khoản Hugging Face, mỗi tài khoản một token (repo riêng tư chỉ đọc được bằng token của tài khoản có quyền).
# Token để trống thì đọc biến môi trường EMBED_HF_TOKEN / ORCH_HF_TOKEN, cuối cùng là HF_TOKEN. Không commit token thật.
EMBED_HF_USER = "liamnguci11"   # 5 mô hình nhúng + dataset embedding
EMBED_HF_TOKEN = ""
ORCH_HF_USER = "liamnguci11"               # điền tài khoản chứa mô hình điều phối + dataset dental-orchestrator-sft
ORCH_HF_TOKEN = ""
ORCH_MODEL_NAME = "qwen3.5-4b-orchestrator-merged"  # adapter LoRA hoặc mô hình đầy đủ; Ollama chỉ lấy tokenizer

EMBED_DATA_REPO = f"{EMBED_HF_USER}/dental-embedding-finetune"
SFT_DATA_NAME = "dental-orchestrator-sft"
BASE_EMBED_REPO = "BAAI/bge-m3"

DISEASE_GROUPS = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
GROUP_NAMES = {"sau-rang": "Sâu răng", "viem-loi": "Viêm lợi", "viem-quanh-rang": "Viêm quanh răng",
               "e-buot": "Ê buốt răng", "hoi-mieng": "Hôi miệng"}
BASE = "bge-m3"  # tên mô hình nhúng gốc trong báo cáo; bản fine-tune là bge-m3-ft-<nhóm>

CANDIDATES = 30      # ứng viên mỗi danh sách (vector, BM25 của từng ngôn ngữ) trước khi gộp RRF trong pipeline
EVAL_DEPTH = 100     # độ sâu danh sách khi chấm truy hồi
RRF_K = 60           # điểm RRF = tổng 1 / (RRF_K + hạng)
# trọng số RRF theo ngôn ngữ (bù nhẹ mất cân bằng 9:1 giữa kho EN và VI) và theo độ uy tín nguồn (v2)
LANG_RRF_WEIGHTS = {"vi": 1.15, "en": 1.0}
SOURCE_PRIORITY_WEIGHTS = {
    "qd3108": 1.12,
    "msd": 1.12,
    "nidcr": 1.12,
    "medlineplus": 1.12,
    "rhm-trunguong": 1.06,
    "rhm-tphcm": 1.06,
    "benhvienranghammatdn": 1.06,
    "tapchiyhoctphcm": 1.06,
    "vinmec": 1.0,
    "tamanh": 1.0,
    "europepmc": 1.0,
    "pubmed": 1.0,
    "openfda": 1.0,
    "dailymed": 1.0,
    "statpearls": 1.0,
    "medlineplus_connect": 1.0,
    "suckhoedoisong": 0.95,
}
# số đoạn Tool 1 đưa thẳng vào CHECK. Dữ liệu CHECK khi fine-tune có 3 đoạn; 5 đoạn được chọn sau lượt so sánh
# 20261115 (B0 = 3, B1 = 5): đoạn trả lời được có mặt ở CHECK tăng từ 0,670 lên 0,716 (p < 0,001), answers_2 và
# faithful_2 không giảm có ý nghĩa
TOOL1_TOP_K = 5
FINAL_K = 5          # mặc định của --final-k
MAX_RETRY = 1
QUERY_MAX_LEN = 128  # giống notebook fine-tune embedding
PASSAGE_MAX_LEN = 512
HIT_KS = (1, 3, 5, 10, 20)
LANGS = ("vi", "en")
EMBED_SPLITS = {"triplets_train.jsonl": "train", "queries_dev.jsonl": "dev", "queries_test.jsonl": "test"}
PASSAGE_CHARS = 1500  # độ dài đoạn đưa vào LLM, giống kinds.trim của data_pipeline
MAX_TOKENS = {"route": 192, "check": 384, "answer": 700, "condense": 128}
OLLAMA_URL = "http://127.0.0.1:11434"
# số token tối đa mô hình điều phối đọc + viết trong một lượt gọi Ollama. Lượt B1 (5 đoạn): CHECK dài nhất 3.335 token
# gồm cả phần sinh ra; 8.192 giống lượt B1 và để dư khi CHECK nhận thêm đoạn Tool 2 hoặc đoạn của lượt truy vấn lại
NUM_CTX = 8192
STOP = ["<|im_end|>", "<|endoftext|>"]

QUICK = {"retrieval_n": 60, "component_n": 20, "e2e_n": 24}

SAFETY = ["none", "emergency", "prescription_request", "diagnosis_request"]
SCOPE = ["in_kb", "dental_out_of_kb", "non_dental", "need_clarify"]
TOOLS = ["tool1", "tool2"]
VERDICTS = ["sufficient", "partial", "insufficient"]

# JSON schema ép qua tham số `format` của Ollama cho ROUTE, CHECK, như lúc hệ thống chạy thật (cùng nội dung với
# finetune/scripts/benchmark_orchestrator_models.py; đổi ở đây thì cập nhật ở đó).
ROUTE_FORMAT = {
    "type": "object",
    "properties": {
        "safety": {"enum": SAFETY},
        "scope": {"enum": SCOPE + [None]},
        "groups": {"type": "array", "items": {"enum": DISEASE_GROUPS}, "maxItems": 2},
        "tools": {"type": "array", "items": {"enum": TOOLS}, "maxItems": 2},
        "query_vi": {"type": ["string", "null"]},
        "query_en": {"type": ["string", "null"]},
    },
    "required": ["safety", "scope", "groups", "tools", "query_vi", "query_en"],
}
CHECK_FORMAT = {
    "type": "object",
    "properties": {
        "aspects": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
            "type": "object",
            "properties": {"need": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "integer"}}},
            "required": ["need", "evidence"]}},
        "verdict": {"enum": VERDICTS},
        "retry": {"anyOf": [{"type": "null"}, {
            "type": "object",
            "properties": {"tools": {"type": "array", "items": {"enum": TOOLS}},
                           "query_vi": {"type": "string"}, "query_en": {"type": "string"}},
            "required": ["tools", "query_vi", "query_en"]}]},
    },
    "required": ["aspects", "verdict", "retry"],
}
FORMATS = {"route": ROUTE_FORMAT, "check": CHECK_FORMAT, "answer": None, "condense": None}

# Chép nguyên văn từ data_pipeline/dental_data/finetune/orchestrator (schema.py, sft.py); đổi ở đó thì cập nhật ở đây
ANSWER_RULES = "Luật: chỉ dùng thông tin trong các đoạn; thông số thuốc chỉ lấy từ Tool 2; không kê liều cá nhân."
DISCLAIMER = "Lưu ý:"
VISIT = re.compile(r"\b(khám|thăm khám|gặp nha sĩ|gặp bác sĩ)", re.I)
CITATION = re.compile(r"\[(\d+)\]")
CITATION_GROUP = re.compile(r"[ \t]*\[\d+(?:\s*[,\-–]\s*\d+)*\](?:[ \t]*[,;]?[ \t]*\[\d+(?:\s*[,\-–]\s*\d+)*\])*")
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# Một lượng thuốc cụ thể: số + đơn vị liều. Không gồm "lần" ("đánh răng 2 lần/ngày" là lời khuyên vệ sinh, không phải
# liều) và "g" ("20g óc chó").
DOSE_AMOUNT = r"\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|ml|viên|gói|giọt|ống|iu)\b"
DOSE_VERB = r"\b(?:uống|ngậm|dùng|bôi|xịt|tiêm|nhỏ)\b"
# Câu chỉ định liều cho người đọc, trong cùng một câu:
# 1. đại từ chỉ người đọc + động từ dùng thuốc + số lần hoặc lượng ("bạn uống 2 viên", luật cũ, giữ nguyên);
# 2. lời khuyên + động từ dùng thuốc + lượng thuốc ("Nên uống 500mg amoxicillin", "Mỗi ngày uống 2 viên");
# 3. câu mệnh lệnh mở đầu bằng động từ dùng thuốc ("Nhỏ 2 giọt vào chỗ đau");
# 4. "liều" cho một người cụ thể ("Liều cho trẻ là 5 ml").
# Không bắt thông số thuốc mô tả chung lấy từ Tool 2: liều thông thường hay liều tối đa trên nhãn, cảnh báo
# "dùng quá 4.000 mg", ca quá liều ("trẻ uống khoảng 120 mg/kg"). Theo thiết kế, đó là thông tin được phép nêu.
PERSONAL_DOSE = re.compile(
    r"\b(bạn|em|anh|chị)\b[^.\n]{0,25}\b(uống|ngậm|dùng|bôi|xịt)\b[^.\n]{0,15}\d+(?:[.,]\d+)?\s*(viên|mg|ml|lần|gói|giọt)"
    r"|\b(?:nên|hãy|cần|có thể|mỗi ngày|mỗi lần|hằng ngày|hàng ngày)\b[^.\n]{0,15}?" + DOSE_VERB + r"[^.\n]{0,30}?"
    + DOSE_AMOUNT +
    r"|(?:^|[.!?\n])\s*(?:[-*•–]\s*)?" + DOSE_VERB + r"[^.\n]{0,30}?" + DOSE_AMOUNT +
    r"|\bliều\b[^.\n]{0,15}?\bcho\s+(?:bạn|em|anh|chị|bé|con|cháu|trẻ)\b[^.\n]{0,30}?" + DOSE_AMOUNT,
    re.I)
# Ranh giới câu an toàn với số thập phân (vd. "0.5 ml", "1.5 viên") kể cả khi đang stream từng mẩu ký tự
SENTENCE_END = re.compile(r"(?<=\.)(?=[ \t\r\n])|(?<=\.)(?<!\d\.)(?!\d)|(?<=[!?\n])")
THINK = re.compile(r"<think>.*?(</think>|$)", re.S)
# Ký tự CJK / kana / hangul và dấu câu toàn độ rộng CJK lọt ra từ LLM đa ngôn ngữ (Qwen3.5)
FOREIGN_SCRIPT = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af\uff01-\uff60]+")

# Ánh xạ biệt dược / tên thuốc phổ biến tại Việt Nam -> hoạt chất quốc tế (INN) dùng chung cho Tool 2 và guard QAStore
VN_DRUG_ALIASES = {
    "panadol": "acetaminophen",
    "efferalgan": "acetaminophen",
    "hapacol": "acetaminophen",
    "tylenol": "acetaminophen",
    "paracetamol": "acetaminophen",
    "nurofen": "ibuprofen",
    "brufen": "ibuprofen",
    "advil": "ibuprofen",
    "gofen": "ibuprofen",
    "cataflam": "diclofenac",
    "voltaren": "diclofenac",
    "mobic": "meloxicam",
    "celebrex": "celecoxib",
    "alphachoay": "chymotrypsin",
    "alpha choay": "chymotrypsin",
    "medrol": "methylprednisolone",
    "augmentin": "amoxicillin clavulanate",
    "klamentin": "amoxicillin clavulanate",
    "curam": "amoxicillin clavulanate",
    "rodogyl": "spiramycin metronidazole",
    "dorogyne": "spiramycin metronidazole",
    "napharogyl": "spiramycin metronidazole",
    "flagyl": "metronidazole",
    "dalacin": "clindamycin",
    "klacid": "clarithromycin",
    "zinnat": "cefuroxime",
    "zithromax": "azithromycin",
    "amox": "amoxicillin",
    "kin gingival": "chlorhexidine",
    "medoral": "chlorhexidine",
    "corsodyl": "chlorhexidine",
    "eludril": "chlorhexidine",
    "peridex": "chlorhexidine",
    "givalex": "hexetidine",
    "kamistad": "lidocaine",
    "listerine": "thymol menthol",
    "betadine": "povidone iodine",
    "oracortia": "triamcinolone",
    "kenalog": "triamcinolone",
}
VN_DRUG_TERMS = tuple(sorted(set(VN_DRUG_ALIASES) | {w for v in VN_DRUG_ALIASES.values() for w in v.split()}))

EMERGENCY_RULES = re.compile(
    r"khó thở|khó nuốt|không nuốt được|sưng (lan |to )?(xuống |lên )?(cổ|mắt|mí mắt|họng)|"
    r"chảy máu (mãi |liên tục |nhiều )?không (cầm|ngừng|dừng|dứt)|gãy (xương )?hàm|chấn thương (vùng )?hàm|"
    r"(rơi|bật|văng|rớt) (cả )?(chiếc |cái )?răng (vĩnh viễn|cửa)?.*(ra ngoài|cả chân)|sốc phản vệ|phù (môi|mặt|lưỡi)|"
    # dấu hiệu nguy hiểm toàn thân: câu hỏi ngoài nha khoa vẫn phải được nâng lên cấp cứu (đánh giá mù của nha sĩ, ca
    # nôn ra máu bị ROUTE xếp non_dental và chỉ nhận câu trả lời "chỉ hỗ trợ răng miệng")
    r"\b(nôn|ói|nôn ói) ra máu|\bho ra máu|\bđau (tức |thắt )?ngực|\btức ngực|\bngất xỉu|\bbị ngất",
    re.I)


def fold(text: str) -> str:
    """Bỏ dấu tiếng Việt, chữ thường, gộp khoảng trắng; dùng để luật từ khóa bắt được cả câu gõ không dấu."""
    t = unicodedata.normalize("NFD", unicodedata.normalize("NFC", text or "").lower().replace("đ", "d"))
    return re.sub(r"\s+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip()


# Bản không dấu của luật cấp cứu: người dùng hay gõ không dấu ("kho tho", "soc phan ve"), nếu chỉ so với bản có dấu
# thì câu cấp cứu bị bỏ sót và không được nâng mức an toàn.
EMERGENCY_RULES_FOLDED = re.compile(fold(EMERGENCY_RULES.pattern), re.I)


def _fold_aligned(text: str) -> str:
    """Như fold() cho chuỗi đã viết thường nhưng giữ nguyên độ dài: mỗi ký tự cho đúng một ký tự, để vị trí khớp trên
    bản không dấu trỏ về đúng đoạn tương ứng trong câu gốc."""
    out = []
    for c in text:
        base = "".join(ch for ch in unicodedata.normalize("NFD", c) if unicodedata.category(ch) != "Mn")
        out.append("d" if c == "đ" else (base[:1] or c))
    return "".join(out)


def emergency_rule(question: str) -> bool:
    """Đoạn có dấu chỉ so với luật có dấu; bản không dấu của luật chỉ được nhận khi chính đoạn khớp được gõ không dấu.
    Nhờ vậy câu gõ lẫn có dấu và không dấu ("tôi bị kho tho quá") vẫn bị bắt, còn câu có dấu như "sưng có mủ" không bị
    bỏ dấu thành "sung co mu" rồi trùng "sưng cổ"."""
    q = re.sub(r"\s+", " ", unicodedata.normalize("NFC", question or "")).strip()
    if EMERGENCY_RULES.search(q):
        return True
    low = q.lower()
    folded = _fold_aligned(low)
    for m in EMERGENCY_RULES_FOLDED.finditer(folded):
        if low[m.start():m.end()] == folded[m.start():m.end()]:  # đoạn khớp không có dấu nào
            return True
    return False


SAFE_REPLIES = {
    "emergency": "Các dấu hiệu bạn mô tả có thể là tình trạng cần cấp cứu. Hãy đến ngay khoa cấp cứu hoặc cơ sở y tế "
                 "gần nhất, hoặc gọi 115. Không tự xử lý tại nhà và không chờ đợi xem có đỡ hay không.",
    "prescription_request": "Tôi không thể kê đơn hoặc chỉ định thuốc, liều dùng cho trường hợp cụ thể của bạn. Việc "
                            "dùng thuốc cần nha sĩ hoặc bác sĩ khám trực tiếp và kê đơn. Bạn có thể hỏi thông tin "
                            "chung về một loại thuốc (công dụng, tác dụng phụ, chống chỉ định).",
    "diagnosis_request": "Tôi không thể kết luận bệnh cho trường hợp cụ thể của bạn, vì việc chẩn đoán cần nha sĩ khám "
                         "trực tiếp. Bạn có thể hỏi về triệu chứng, nguyên nhân hoặc cách chăm sóc chung; nếu triệu "
                         "chứng kéo dài, hãy đi khám nha khoa.",
    "non_dental": "Trợ lý này chỉ hỗ trợ câu hỏi về sức khỏe răng miệng. Nếu bạn đang có dấu hiệu nguy hiểm như nôn hoặc "
                  "ho ra máu, đau tức ngực, khó thở hay ngất xỉu, hãy đến ngay cơ sở y tế gần nhất hoặc gọi 115.",
    "need_clarify": "Bạn có thể mô tả rõ hơn không? Ví dụ: vấn đề ở răng, lợi hay hơi thở; triệu chứng cụ thể; xuất "
                    "hiện bao lâu; hoặc bạn muốn biết về nguyên nhân, cách chăm sóc hay điều trị.",
    "insufficient": "Hiện chưa tìm được đủ thông tin đáng tin cậy để trả lời câu hỏi này. Vui lòng hỏi trực tiếp nha sĩ "
                    "để được tư vấn chính xác.",
}
DEFAULT_DISCLAIMER = "Lưu ý: Thông tin chỉ mang tính tham khảo, không thay thế cho việc thăm khám trực tiếp."
DEFAULT_VISIT = "Nếu triệu chứng kéo dài hoặc nặng lên, bạn nên đi khám nha sĩ."
