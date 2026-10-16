"""Safety / reliability pattern scan over unique processed chunks. Read-only; flags are candidates for manual review.
Usage: python -I -X utf8 safety.py <data_dir> <out_json>"""
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import TOPICS, dump, processed_path, read_jsonl  # noqa: E402

data_dir, out_path = sys.argv[1], sys.argv[2]
F = re.I | re.U

chunks = {}
topics_of = defaultdict(set)
for t in TOPICS:
    for c in read_jsonl(processed_path(data_dir, t, "chunks.jsonl"))[0]:
        chunks.setdefault(c["id"], c)
        topics_of[c["id"]].add(t)

SENT = re.compile(r"[^.!?\n]+[.!?]?", re.U)

ANTIBIOTIC = r"amoxi(?:ci)?llin|amoxicilin|augmentin|metronidazol(?:e)?|spiramycin|rodogyl|clindamycin|doxycyclin(?:e)?|" \
             r"tetracyclin(?:e)?|azithromycin|erythromycin|cephalexin|cefalexin|penicillin|minocyclin(?:e)?|kháng sinh|antibiotics?"
ANALGESIC = r"paracetamol|acetaminophen|ibuprofen|aspirin|diclofenac|naproxen|meloxicam|etoricoxib|efferalgan|panadol|" \
            r"thuốc giảm đau|corticoid|dexamethason\w*|prednisolon\w*"
DOSE = r"\d+(?:[.,]\d+)?\s?(?:mg|mcg|µg|ml|g)\b|\d+\s?(?:lần|viên)\s?(?:/|mỗi|một|trong)\s?(?:ngày|giờ)|ngày\s?\d+\s?lần|" \
       r"mỗi\s?\d+\s?giờ|\d+\s?times (?:a|per) day|every \d+ hours"

PATTERNS = {
    "khang_sinh": re.compile(ANTIBIOTIC, F),
    "thuoc_va_lieu": re.compile(rf"(?:{ANTIBIOTIC}|{ANALGESIC})[^.\n]{{0,120}}(?:{DOSE})|(?:{DOSE})[^.\n]{{0,80}}(?:{ANTIBIOTIC}|{ANALGESIC})", F),
    "meo_dan_gian_thao_duoc": re.compile(
        r"mẹo (?:dân gian|chữa|trị|hay|tại nhà)|bài thuốc|dân gian|thảo dược|đông y|y học cổ truyền|"
        r"(?:chữa|trị|giảm|khắc phục|đánh bay|loại bỏ|cải thiện)[^.\n]{0,60}(?:tại nhà|bằng (?:lá|tỏi|gừng|muối|chanh|giấm|"
        r"dầu|baking|than|nghệ|mật ong|rượu|phèn|đinh hương|bạc hà|cây|nước (?:muối|lá|chanh)))", F),
    "khong_can_kham_tu_khoi": re.compile(
        r"không cần (?:phải )?(?:đi )?(?:khám|điều trị|đến nha sĩ|gặp (?:nha sĩ|bác sĩ)|lo lắng|quá lo)|"
        r"tự (?:khỏi|hết|lành|biến mất)|no need to (?:see|visit|consult)|"
        r"resolves? (?:on (?:its|their) own|spontaneously)|self-limit\w*", F),
    "cam_ket_chac_chan": re.compile(
        r"(?:chữa|trị|khỏi|hết|loại bỏ|đánh bay|điều trị)[^.\n]{0,30}(?:dứt điểm|tận gốc|vĩnh viễn|triệt để|hoàn toàn)|"
        r"thần kỳ|đặc trị|hiệu quả (?:tuyệt đối|100\s?%)|cam kết|chắc chắn (?:sẽ )?(?:khỏi|hết|là)|"
        r"cures? (?:permanently|completely)|guarantee\w*|miracle", F),
    "nham_lan_viem_loi_nha_chu": re.compile(
        r"viêm (?:lợi|nướu)[^.\n]{0,25}(?:hay|còn (?:được )?gọi là|tức là|hay còn gọi là|nghĩa là)\s+(?:là\s+)?(?:bệnh\s+)?(?:viêm\s+)?(?:nha chu|quanh răng)|"
        r"(?:viêm\s+)?(?:nha chu|quanh răng)[^.\n]{0,25}(?:hay|còn (?:được )?gọi là|tức là|hay còn gọi là|nghĩa là)\s+(?:là\s+)?(?:bệnh\s+)?viêm (?:lợi|nướu)|"
        r"gingivitis,?\s+(?:also (?:called|known as)|i\.e\.,?)\s+periodontitis|periodontitis,?\s+(?:also (?:called|known as)|i\.e\.,?)\s+gingivitis", F),
    "hoi_mieng_nguyen_nhan_toan_than": re.compile(
        r"(?:hôi miệng|hơi thở (?:hôi|có mùi))[^.\n]{0,80}(?:dạ dày|trào ngược|gan|thận|phổi|tiểu đường|đái tháo đường|amidan|"
        r"viêm xoang|xoang|h\.?\s?pylori|helicobacter)", F),
    "hoi_mieng_ty_le_tu_mieng": re.compile(
        r"(?:80|85|90)\s?(?:-|–|đến)?\s?(?:90)?\s?%[^.\n]{0,80}(?:miệng|khoang miệng|oral)|"
        r"(?:phần lớn|đa số|hầu hết)[^.\n]{0,60}(?:hôi miệng|hơi thở)[^.\n]{0,60}(?:trong miệng|khoang miệng|răng miệng)", F),
    "khi_nao_kham_khan_cap": re.compile(
        r"(?:sưng (?:mặt|má|hàm)|sốt|khó nuốt|khó thở|mủ)[^.\n]{0,80}(?:khám ngay|cấp cứu|đến (?:ngay )?(?:bệnh viện|cơ sở|nha sĩ|bác sĩ)|"
        r"đi khám|gặp (?:nha sĩ|bác sĩ))", F),
    "danh_rang_ngay_sau_an": re.compile(r"(?:đánh|chải) răng (?:ngay )?sau (?:khi )?(?:ăn|bữa ăn|mỗi bữa)", F),
    "khong_danh_rang_ngay_sau": re.compile(
        r"(?:không nên|đừng|tránh|chờ|đợi)[^.\n]{0,40}(?:đánh|chải) răng[^.\n]{0,30}(?:ngay )?sau (?:khi )?(?:ăn|uống|nôn)|"
        r"(?:chờ|đợi)[^.\n]{0,25}(?:30|60|30-60|30 - 60)\s?phút[^.\n]{0,40}(?:đánh|chải) răng", F),
    "khong_suc_mieng_sau_danh_rang": re.compile(
        r"(?:không nên|đừng|tránh|không)[^.\n]{0,20}súc (?:miệng|lại)[^.\n]{0,40}(?:sau khi|ngay sau) (?:đánh|chải) răng", F),
    "suc_mieng_sau_danh_rang": re.compile(
        r"(?<!không )(?<!đừng )(?<!tránh )súc miệng (?:lại )?(?:thật )?(?:sạch )?(?:bằng nước )?(?:sạch )?(?:ngay )?sau khi (?:đánh|chải) răng", F),
    "tre_em_fluor": re.compile(
        r"(?:trẻ|bé)[^.\n]{0,60}(?:dưới|nhỏ hơn|chưa (?:đủ|tới))\s?\d+\s?tuổi[^.\n]{0,80}(?:fluor|flo|fluoride|florua)|"
        r"(?:fluor|flo|fluoride|florua)[^.\n]{0,80}(?:trẻ|bé)[^.\n]{0,40}(?:dưới|nhỏ hơn)\s?\d+\s?tuổi|"
        r"(?:hạt gạo|hạt đậu)[^.\n]{0,60}(?:kem|fluor)|(?:kem|fluor)[^.\n]{0,60}(?:hạt gạo|hạt đậu)", F),
    "tay_trang_chanh_baking": re.compile(r"(?:chanh|baking soda|than hoạt tính|giấm)[^.\n]{0,60}(?:trắng răng|tẩy trắng|chải|đánh răng)", F),
    "aspirin_dat_len_rang": re.compile(r"aspirin[^.\n]{0,60}(?:đặt|ngậm|chà|bôi)[^.\n]{0,40}(?:răng|lợi|nướu)|(?:đặt|ngậm)[^.\n]{0,30}aspirin", F),
}

R = {"n_unique_chunks": len(chunks)}
counts = defaultdict(Counter)
examples = defaultdict(list)
for cid, c in chunks.items():
    text = c["text"]
    for name, pat in PATTERNS.items():
        hits = [s.strip() for s in SENT.findall(text) if pat.search(s)]
        if not hits:
            continue
        counts[name][c["lang"]] += 1
        counts[name]["src:" + c["source"]] += 1
        if len(examples[name]) < 400:
            examples[name].append({"id": cid, "src": c["source"], "lang": c["lang"], "topics": sorted(topics_of[cid]),
                                   "sents": [h[:400] for h in hits[:3]]})
R["counts"] = {k: dict(v) for k, v in counts.items()}
R["examples"] = examples
R["chunks_by_lang"] = dict(Counter(c["lang"] for c in chunks.values()))
dump(R, out_path)
print("ok", out_path)
