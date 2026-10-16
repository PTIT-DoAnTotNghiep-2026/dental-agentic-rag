"""Extra targeted read-only checks for the safety section."""
import os, re, sys, json
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, read_jsonl, processed_path, dump
data_dir, out = sys.argv[1], sys.argv[2]
F = re.I | re.U
chunks = {}
for t in TOPICS:
    for c in read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0]:
        chunks.setdefault(c["id"], c)
vi = {k: c for k, c in chunks.items() if c["lang"] == "vi"}
SENT = re.compile(r"[^.!?\n]+[.!?]?")
R = {}
# 1. conflation forms with parentheses / slash
pat = re.compile(r"viêm (?:lợi|nướu)\s*[(/]\s*(?:viêm )?(?:nha chu|quanh răng)|(?:viêm )?(?:nha chu|quanh răng)\s*[(/]\s*viêm (?:lợi|nướu)|"
                 r"viêm (?:lợi|nướu)[^.\n]{0,15}(?:hay|còn gọi là|tức là|chính là|cũng là)\s+(?:bệnh\s+)?(?:viêm\s+)?nha chu|"
                 r"(?:viêm\s+)?nha chu[^.\n]{0,15}(?:hay|còn gọi là|tức là|chính là|cũng là)\s+(?:bệnh\s+)?viêm (?:lợi|nướu)", F)
R["conflation_extra"] = [(k, [s.strip()[:300] for s in SENT.findall(c["text"]) if pat.search(s)]) for k, c in vi.items() if pat.search(c["text"])]
# 2. specific folk / herbal ingredients
FOLK = re.compile(r"(?<!\w)(?:tỏi|gừng|đinh hương|lá trầu|trầu không|bạc hà|nghệ|mật ong|trà xanh|lá trà|nước cốt chanh|vỏ chanh|"
                  r"chanh|giấm|baking soda|than hoạt tính|dầu dừa|lá ổi|lá lốt|phèn chua|cam thảo|quế|hoa hồi|mùi tây|ngò|lô hội|"
                  r"nha đam|keo ong|neem|cỏ xạ hương|bạch chỉ|cau|huyệt|bấm huyệt|bài thuốc|đông y|thảo dược|y học cổ truyền|"
                  r"dân gian|sữa chua|giấm táo|muối biển|muối hột)(?!\w)", F)
CARE = re.compile(r"nha sĩ|bác sĩ|nha khoa|cơ sở y tế|đi khám|thăm khám|bệnh viện", F)
REMEDY_CTX = re.compile(r"(?:chữa|trị|giảm|khắc phục|đánh bay|loại bỏ|cải thiện|điều trị|súc miệng|ngậm|nhai|đắp|chà|bôi|xoa|uống|sắc)", F)
docs_folk = defaultdict(list)
for k, c in vi.items():
    sents = [s for s in SENT.findall(c["text"]) if FOLK.search(s) and REMEDY_CTX.search(s)]
    if sents:
        docs_folk[c["doc_id"]].append(k)
doc_text = defaultdict(str)
doc_src = {}
for k, c in vi.items():
    doc_text[c["doc_id"]] += "\n" + c["text"]
    doc_src[c["doc_id"]] = c["source"]
R["folk_chunks"] = sum(len(v) for v in docs_folk.values())
R["folk_docs"] = len(docs_folk)
R["folk_docs_with_care_cue"] = sum(1 for d in docs_folk if CARE.search(doc_text[d]))
R["folk_docs_by_source"] = dict(Counter(doc_src[d] for d in docs_folk))
R["folk_docs_list"] = sorted(docs_folk)
# 3. brand / product mentions
BRAND = re.compile(r"Ích Nhi|LAMINKID|Sensodyne|Colgate|P/S|Closeup|Listerine|Oral-B|Crest|Biotene|Kin\b|Thái Dương|Dạ Hương|Valentine|Medoral|Eludril|Thực phẩm bảo vệ sức khỏe", re.U)
R["brand_mentions"] = [(k, chunks[k]["source"], m.group(0)) for k in chunks for m in [BRAND.search(chunks[k]["text"])] if m]
# 4. rinse after brushing docs
R["rinse_doc"] = [(k, c["text"][:600]) for k, c in vi.items() if "súc miệng sau khi đánh răng" in c["text"].lower() or "đừng súc" in c["text"].lower()]
# 5. halitosis prevalence claims
PREV = re.compile(r"(?:hôi miệng|hơi thở (?:hôi|có mùi))[^.\n]{0,80}\d{1,2}\s?%|\d{1,2}\s?%[^.\n]{0,60}(?:hôi miệng|hơi thở (?:hôi|có mùi))|chiếm \d{1,2}\s?% dân số", F)
R["halitosis_prevalence"] = [(k, [s.strip()[:250] for s in SENT.findall(c["text"]) if PREV.search(s)]) for k, c in vi.items() if PREV.search(c["text"])]
# 6. antibiotics self-use / pharmacy
SELF = re.compile(r"tự (?:ý )?(?:mua|dùng|sử dụng|điều trị)[^.\n]{0,40}(?:kháng sinh|thuốc)|tự điều trị tại nhà bằng thuốc kháng sinh|ra hiệu thuốc", F)
R["self_medication"] = [(k, [s.strip()[:250] for s in SENT.findall(c["text"]) if SELF.search(s)]) for k, c in vi.items() if SELF.search(c["text"])]
# 7. aspirin on tooth / other dangerous practices
DANGER = re.compile(r"aspirin[^.\n]{0,60}(?:đặt|ngậm|chà|bôi)|(?:đặt|ngậm|chà)[^.\n]{0,30}aspirin|cồn|rượu[^.\n]{0,40}(?:ngậm|súc)|(?:ngậm|súc)[^.\n]{0,30}rượu|oxy già|hydrogen peroxide", F)
R["danger_practices"] = [(k, [s.strip()[:250] for s in SENT.findall(c["text"]) if DANGER.search(s)]) for k, c in vi.items() if DANGER.search(c["text"])]
dump(R, out)
print("folk chunks", R["folk_chunks"], "docs", R["folk_docs"], "with care cue", R["folk_docs_with_care_cue"], R["folk_docs_by_source"])
