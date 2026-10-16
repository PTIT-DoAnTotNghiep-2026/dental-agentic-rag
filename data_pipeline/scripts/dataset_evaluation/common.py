"""Shared loaders and lexicons for the read-only dataset evaluation (no file in the dataset is written)."""
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict

TOPICS = ["sau-rang", "viem-loi", "viem-quanh-rang", "e-buot", "hoi-mieng"]
CODE = {"sau-rang": "D1", "viem-loi": "D2", "viem-quanh-rang": "D3", "e-buot": "D4", "hoi-mieng": "D5"}
GROUPS = ["D1", "D2", "D3", "D4", "D5"]
TOPIC_OF = {v: k for k, v in CODE.items()}

F = re.I | re.U


def rx(parts):
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", F)


# ---------------------------------------------------------------- group lexicons (independent of pipeline config)
CORE = {
    "D1": rx([r"sâu răng", r"răng (?:bị )?sâu", r"lỗ sâu", r"sâu (?:men|ngà|cement|chân răng|răng sữa)", r"sún răng",
              r"(?<!non-)(?<!non )caries", r"(?<!non-)(?<!non )(?<!non)carious", r"tooth decay", r"dental decay", r"(?:dental|tooth) cavit(?:y|ies)",
              r"cavities"]),
    "D2": rx([r"viêm lợi(?! trùm)", r"viêm nướu(?! trùm)", r"chảy máu (?:chân răng|lợi|nướu)",
              r"(?:lợi|nướu) (?:bị )?(?:sưng|chảy máu|viêm)", r"sưng (?:lợi|nướu)",
              r"gingivitis", r"gingival (?:inflammation|bleeding)", r"bleeding gums?", r"gums? bleed\w*",
              r"gum inflammation"]),
    "D3": rx([r"viêm quanh răng", r"viêm nha chu", r"nha chu viêm", r"túi (?:quanh răng|nha chu)", r"mất bám dính",
              r"tiêu xương ổ răng", r"(?<!apical )(?<!periapical )(?<!peri-apical )periodontitis",
              r"periodontal pockets?", r"(?:clinical )?attachment loss", r"alveolar bone loss",
              r"scaling and root planing"]),
    "D4": rx([r"ê buốt", r"buốt răng", r"ê răng", r"răng (?:bị )?ê", r"nhạy cảm ngà", r"quá cảm ngà",
              r"(?:răng|ngà(?: răng)?) (?:bị )?nhạy cảm", r"dentine? hypersensitivity", r"dentinal hypersensitivity",
              r"(?:tooth|teeth|dental|dentine?|dentinal|cervical) (?:hyper)?sensitivity", r"sensitive teeth",
              r"desensiti[sz]\w*", r"(?:hyper)?sensitive dentine?"]),
    "D5": rx([r"hôi miệng", r"hơi thở (?:hôi|có mùi|nặng mùi)", r"miệng (?:có mùi|hôi)",
              r"mùi hôi (?:từ |trong |của )?miệng", r"halitosis", r"bad breath", r"(?:oral|breath) malodou?r",
              r"malodorous breath", r"breath odou?r", r"volatile sulfur compounds?", r"VSCs?"]),
}
# umbrella / related buckets: never create a primary label on their own
UMBRELLA_PD = rx([r"bệnh (?:lý )?(?:nha chu|quanh răng|nướu(?: răng)?)", r"(?<!viêm )(?<!túi )nha chu(?! viêm)",
                  r"periodontal diseases?", r"gum diseases?", r"periodontal (?:health|status|therapy|treatment)"])
REL = {
    "D4": rx([r"mòn (?:cổ )?răng", r"mòn men", r"tổn thương cổ răng", r"tụt (?:lợi|nướu)", r"(?:dental|tooth|enamel) erosion",
              r"erosive tooth wear", r"tooth wear", r"abfraction", r"non-?carious cervical lesions?", r"NCCLs?",
              r"gingival recession", r"post-?operative (?:tooth |dental )?sensitivity"]),
    "D5": rx([r"khô miệng", r"xerostomia", r"dry mouth", r"tongue coating", r"lưỡi (?:bẩn|trắng)", r"cạo lưỡi",
              r"tongue scrap\w*", r"tongue clean\w*"]),
    "D1": rx([r"fluor(?:ide)?", r"\bflo\b", r"trám bít hố rãnh", r"sealants?", r"tái khoáng\w*", r"reminerali[sz]\w*",
              r"demineraliz\w*", r"streptococcus mutans", r"s\. mutans", r"trám răng", r"restoration\w*"]),
    "D2D3": rx([r"cao răng", r"vôi răng", r"mảng bám", r"dental plaque", r"plaque", r"calculus", r"lấy cao răng",
                r"cạo vôi", r"scaling"]),
}
DENTAL = rx([r"răng", r"nha khoa", r"nha sĩ", r"nướu", r"lợi(?! ích)(?! khuẩn)(?! thế)", r"tủy", r"men răng", r"ngà",
             r"miệng", r"dental", r"tooth", r"teeth", r"oral", r"dentist\w*", r"gingiv\w*", r"periodont\w*",
             r"enamel", r"dentin\w*", r"pulp\w*", r"mouth", r"orthodont\w*", r"endodont\w*", r"caries",
             r"(?:peri-?)?implant\w*", r"mucositis", r"restorat\w*", r"composite", r"bleach\w*", r"dentures?",
             r"hàm giả", r"resin", r"adhesive"])

# ---------------------------------------------------------------- aspects (heading + text cues)
ASPECTS = {
    "khai_niem": rx([r"là gì", r"định nghĩa", r"tổng quan", r"khái niệm", r"đại cương", r"what is", r"what are",
                     r"definitions?", r"overview", r"introduction", r"background"]),
    "nguyen_nhan": rx([r"nguyên nhân", r"căn nguyên", r"do đâu", r"tại sao", r"vì sao", r"cơ chế", r"bệnh sinh",
                       r"sinh lý bệnh", r"causes?", r"caused by", r"etiology", r"aetiology", r"pathogenesis",
                       r"mechanisms?"]),
    "yeu_to_nguy_co": rx([r"yếu tố nguy cơ", r"nguy cơ", r"đối tượng (?:dễ|có nguy cơ)", r"ai dễ (?:mắc|bị)",
                          r"risk factors?", r"risk indicators?", r"at risk", r"predispos\w+"]),
    "trieu_chung": rx([r"triệu chứng", r"dấu hiệu", r"biểu hiện", r"nhận biết", r"symptoms?", r"signs?",
                       r"clinical (?:features|presentation|manifestations?)"]),
    "chan_doan": rx([r"chẩn đoán", r"xét nghiệm", r"phân loại", r"diagnos\w+", r"classification", r"examination"]),
    "dieu_tri": rx([r"điều trị", r"chữa", r"phác đồ", r"treatments?", r"therap(?:y|ies)", r"management",
                    r"interventions?"]),
    "phong_ngua": rx([r"phòng ngừa", r"phòng tránh", r"dự phòng", r"ngăn ngừa", r"phòng bệnh", r"prevent\w*",
                      r"prophyla\w+"]),
    "cham_soc_ve_sinh": rx([r"chăm sóc", r"vệ sinh răng miệng", r"chải răng", r"đánh răng", r"chỉ nha khoa",
                            r"nước súc miệng", r"súc miệng", r"oral hygiene", r"tooth ?brush\w*", r"floss\w*",
                            r"mouth ?wash\w*", r"mouth ?rinses?", r"home care", r"self-care"]),
    "bien_chung": rx([r"biến chứng", r"tác hại", r"hậu quả", r"complications?", r"consequences?", r"sequelae"]),
    "khi_nao_kham": rx([r"khi nào (?:cần|nên) (?:đi )?(?:khám|gặp)", r"nên đi khám", r"cần đi khám",
                        r"(?:đi )?gặp (?:nha sĩ|bác sĩ)", r"đến (?:gặp )?(?:nha sĩ|bác sĩ|cơ sở|bệnh viện|phòng khám)",
                        r"khám (?:răng )?định kỳ", r"see (?:a|your) dentist", r"when to (?:see|call|contact)",
                        r"consult (?:a|your) (?:dentist|doctor)", r"regular (?:dental )?check-?ups?",
                        r"seek (?:dental|professional|medical) (?:care|help|advice|attention)"]),
    "phan_biet": rx([r"phân biệt", r"khác nhau", r"khác biệt", r"differential", r"distinguish\w*",
                     r"differ(?:s|ence|ences)? (?:from|between)"]),
}
ASPECT_VI = {
    "khai_niem": "Khái niệm / tổng quan", "nguyen_nhan": "Nguyên nhân / cơ chế", "yeu_to_nguy_co": "Yếu tố nguy cơ",
    "trieu_chung": "Dấu hiệu / triệu chứng", "chan_doan": "Chẩn đoán / phân loại", "dieu_tri": "Điều trị",
    "phong_ngua": "Phòng ngừa", "cham_soc_ve_sinh": "Chăm sóc / vệ sinh răng miệng", "bien_chung": "Biến chứng",
    "khi_nao_kham": "Khi nào cần khám", "phan_biet": "Phân biệt / so sánh",
}

VI_CHARS = re.compile(r"[ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ]", re.I)
LETTERS = re.compile(r"[^\W\d_]", re.U)


def vi_ratio(text: str) -> float:
    letters = len(LETTERS.findall(text))
    return len(VI_CHARS.findall(text)) / letters if letters else 0.0


def detect_lang(text: str) -> str:
    r = vi_ratio(text)
    return "vi" if r >= 0.04 else ("en" if r < 0.005 else "mixed")


def count(pattern, text: str) -> int:
    return len(pattern.findall(text)) if text else 0


def group_hits(text: str) -> dict:
    return {g: count(p, text) for g, p in CORE.items()}


def classify(title: str, body: str, min_chars: int = 300) -> dict:
    """Independent keyword-based scope classification of one document (or chunk)."""
    t = group_hits(title)
    b = group_hits(body)
    pd = count(UMBRELLA_PD, title + "\n" + body)
    rel = {g: count(p, title + "\n" + body) for g, p in REL.items()}
    dental = count(DENTAL, title + "\n" + body) + sum(rel.values()) + pd
    score = {g: 5 * t[g] + b[g] for g in GROUPS}
    total = sum(score.values())
    out = {"title_hits": t, "body_hits": b, "umbrella_pd": pd, "rel": rel, "dental": dental, "score": score}
    if len((title or "") + (body or "")) < min_chars and total == 0:
        out.update(status="insufficient", primary=None, groups=[])
        return out
    if dental == 0 and total == 0:
        out.update(status="out_of_scope", primary=None, groups=[])
        return out
    strong = sum(t.values()) > 0 or sum(b.values()) >= 3
    if not strong:
        if pd >= 2:  # only umbrella periodontal-disease terms
            out.update(status="multi", primary="D3", groups=["D2", "D3"], umbrella_only=True)
            return out
        out.update(status="supportive", primary=None, groups=[])
        return out
    ranked = sorted(GROUPS, key=lambda g: (-score[g], GROUPS.index(g)))
    top = ranked[0]
    groups = [top] + [g for g in ranked[1:]
                      if score[g] >= 0.3 * score[top] and (t[g] > 0 or b[g] >= 3)]
    out.update(status="single" if len(groups) == 1 else "multi", primary=top, groups=groups)
    return out


def read_jsonl(path):
    rows, errors = [], 0
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                errors += 1
    return rows, errors


def crawl_files(data_dir):
    out = []
    for t in TOPICS:
        d = os.path.join(data_dir, t)
        for name in sorted(os.listdir(d)):
            if name.endswith(".jsonl"):
                out.append((t, name[:-6], os.path.join(d, name)))
    return out


def processed_path(data_dir, topic, name):
    return os.path.join(data_dir, topic, "processed", name)


def pct(a, b, nd=1):
    return round(100 * a / b, nd) if b else 0.0


def quantiles(values, qs=(0, 5, 25, 50, 75, 95, 100)):
    if not values:
        return {}
    v = sorted(values)
    n = len(v)
    res = {}
    for q in qs:
        k = (n - 1) * q / 100
        lo, hi = int(k), min(int(k) + 1, n - 1)
        res[f"p{q}"] = round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)
    return res


def is_nfc(s: str) -> bool:
    return unicodedata.is_normalized("NFC", s)


def dump(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, default=lambda o: dict(o) if isinstance(o, Counter) else str(o))
