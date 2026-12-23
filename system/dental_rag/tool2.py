"""Tool 2: API y khoa mở theo chuỗi nguồn."""

import hashlib
import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .common import trim
from .config import PASSAGE_CHARS, VN_DRUG_ALIASES, fold


#
# Mỗi loại câu hỏi đi theo một chuỗi nguồn; nguồn sau chỉ được gọi khi nguồn trước không đủ đoạn hoặc lỗi:
#   label        (thuốc: liều, chống chỉ định...) openFDA -> DailyMed -> MedlinePlus Connect -> PubMed -> Europe PMC
#   pubmed       (hiệu quả, so sánh)              PubMed -> Europe PMC
#   medlineplus  (dental_out_of_kb)               MedlinePlus Health Topics -> StatPearls -> PubMed -> Europe PMC
# Vòng truy vấn lại (RETRY) bỏ qua các nguồn đã cho đoạn ở vòng trước, để lấy được bằng chứng mới thay vì đọc lại
# đúng nguồn cũ. --tool2-mode basic chỉ dùng 3 nguồn cũ (openFDA, PubMed, MedlinePlus) để so sánh.
# Đoạn đưa vào CHECK / ANSWER giữ nguyên dạng "(Tool2) <tiêu đề>\n<nội dung>" như dữ liệu fine-tune.

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
RXNAV = "https://rxnav.nlm.nih.gov/REST"
OPENFDA = "https://api.fda.gov/drug/label.json"
MEDLINEPLUS = "https://wsearch.nlm.nih.gov/ws/query"
EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
DAILYMED = "https://dailymed.nlm.nih.gov/dailymed/services/v2"
MPLUS_CONNECT = "https://connect.medlineplus.gov/service"
DELAY = {EUTILS: 0.4, RXNAV: 0.06, OPENFDA: 0.25, MEDLINEPLUS: 0.75, EUROPEPMC: 0.1, DAILYMED: 0.25,
         MPLUS_CONNECT: 0.7}
TOOL2_PASSAGES = 3
MIN_ABSTRACT_CHARS = 200
TOOL2_CHAINS = {
    "extended": {"label": ["openfda", "dailymed", "medlineplus_connect", "pubmed", "europepmc"],
                 "pubmed": ["pubmed", "europepmc"],
                 "medlineplus": ["medlineplus", "statpearls", "pubmed", "europepmc"]},
    "basic": {"label": ["openfda", "pubmed"], "pubmed": ["pubmed"], "medlineplus": ["medlineplus", "pubmed"]},
}
LABEL_SOURCES = {"openfda", "dailymed"}
LITERATURE_SOURCES = {"pubmed", "europepmc"}
LABEL_SECTIONS = [
    (("pregnan", "trimester", "lactation", "breastfeed", "breast-feed", "breast feed", "nursing"),
     ("pregnancy", "pregnancy_or_breast_feeding", "use_in_specific_populations", "nursing_mothers", "lactation")),
    (("dose", "dosage", "dosing", "maximum", "regimen", "how to use", "directions", "duration of use"),
     ("dosage_and_administration",)),
    (("contraindicat",), ("contraindications", "do_not_use")),
    (("interaction", "concomitant", "anticoagulant", "warfarin"), ("drug_interactions",)),
    (("overdose", "overdosage", "toxicity", "poisoning", "ingestion", "swallow"), ("overdosage",)),
    (("side effect", "adverse", "reaction", "staining", "irritation", "allergy", "allergic"),
     ("adverse_reactions", "warnings")),
    (("child", "pediatric", "paediatric", "infant"), ("pediatric_use",)),
    (("elderly", "geriatric"), ("geriatric_use",)),
    (("hepatic", "renal", "kidney", "liver"), ("use_in_specific_populations", "precautions", "warnings")),
    (("warning", "precaution", "safety", "safe ", "risk"),
     ("boxed_warning", "warnings_and_cautions", "warnings", "precautions")),
    (("monograph", "indication", "used for", "what is", " uses ", "patient information", "summary", "classification",
      "mechanism", "pharmacolog"), ("indications_and_usage", "description", "mechanism_of_action")),
]
USES_SECTIONS = LABEL_SECTIONS[-1][1]  # câu hỏi "dùng để làm gì": thêm tóm tắt MedlinePlus Connect
# Tên mục openFDA -> mã LOINC của section trong SPL XML (DailyMed). Các mã có dấu * đã đối chiếu trên một nhãn thật.
SECTION_LOINC = {
    "indications_and_usage": "34067-9",        # *
    "dosage_and_administration": "34068-7",    # *
    "contraindications": "34070-3",            # *
    "warnings": "34071-1",                     # *
    "precautions": "42232-9",                  # *
    "pregnancy": "42228-7",                    # *
    "nursing_mothers": "34080-2",              # *
    "pediatric_use": "34081-0",                # *
    "adverse_reactions": "34084-4",            # *
    "overdosage": "34088-5",                   # *
    "description": "34089-3",                  # *
    "warnings_and_cautions": "43685-7",
    "boxed_warning": "34066-1",
    "drug_interactions": "34073-7",
    "lactation": "77290-5",
    "use_in_specific_populations": "43684-0",
    "geriatric_use": "34082-8",
    "mechanism_of_action": "43679-0",
    "do_not_use": "50570-1",
    "pregnancy_or_breast_feeding": "53414-9",
}
HL7 = "{urn:hl7-org:v3}"
EFFICACY = ("effective", "efficacy", "effectiveness", "versus", " vs ", "compared", "comparison", "better than",
            "superior", "trial", "outcome")
ORAL_ROUTES = {"ORAL", "DENTAL", "BUCCAL", "PERIODONTAL", "SUBGINGIVAL", "ORAL MUCOSAL", "SUBLINGUAL", "INFILTRATION"}
DENTAL_FORMS = ("rinse", "mouthwash", "mouth wash", "gel", "varnish", "toothpaste", "dentifrice", "lozenge", "dental")
ORAL_TITLE_WORDS = ("RINSE", "MOUTHWASH", "ORAL", "DENTAL", "GEL", "VARNISH", "TOOTHPASTE", "DENTIFRICE", "LOZENGE",
                    "PASTE", "TABLET", "CAPSULE", "INJECTION")
STOPWORDS = set("""a an and or of in on at to for with without by from after before during the is are be can do does
how what when which who why use used using effect effects side safety safe dental dentistry oral mouth tooth teeth
gum gums patient patients children child adult adults pregnancy pregnant dose dosage risk treatment therapy drug drugs
information summary profile percent mg ml day daily first second third trimester warnings warning""".split())
GENERIC = set("""management manage treat treated treating causes cause symptoms signs prevention prevent interval
replacement duration long time versus compared comparison options procedure care home""".split())
# Từ hỏi / từ nối / từ chung chung trong query_en: PubMed AND mọi từ, nên câu hỏi nguyên văn thường ra 0 kết quả
# ("is the" còn bị hiểu là tên tác giả "The, Is"[Author]).
QUESTION_WORDS = set("""a an the not no also just between among after before during over under per and or of in on at
to for with without by from about into than as is are was were be been being do does did can could should would will
may might must what which who whom whose when where why how it its this that these those there their they them my me
i you your we our he she his her if whether any some much many more most often usually commonly really best good
better according current currently recent latest e g eg etc vs versus""".split())
EVIDENCE_NOISE = set("""effective efficacy effectiveness effect effects compared comparison compare superior trial
trials outcome outcomes evidence study studies clinical guideline guidelines recommendation recommendations recommended
applied apply use used using works work helpful""".split())
SEARCH_TERMS = 7  # số từ khóa tối đa ghép AND cho PubMed / Europe PMC / StatPearls

# ---- lọc độ tin cậy
# Nhãn thuốc: chỉ dùng nhãn người (không thú y) của thuốc có số đăng ký FDA (NDA/ANDA/BLA) hoặc theo chuyên luận OTC
# (M###, part###). Nhãn vi lượng đồng căn / "unapproved drug" không có số đăng ký nên bị loại.
APPROVED_APP = re.compile(r"^(NDA|ANDA|BLA)\d", re.I)
MONOGRAPH_APP = re.compile(r"^(M\d|part\d)", re.I)
HUMAN_LABEL_CODES = {"34391-3", "34390-5"}  # HUMAN PRESCRIPTION DRUG LABEL, HUMAN OTC DRUG LABEL
# Bài báo: bỏ preprint, bài đã rút / thông báo rút, thư, xã luận, bình luận; ưu tiên tổng quan hệ thống, phân tích
# gộp, hướng dẫn, rồi thử nghiệm ngẫu nhiên có đối chứng trong EVIDENCE_YEARS năm gần nhất; không có mới nới rộng.
EVIDENCE_YEARS = 10
# "retraction of publication"[pt] không có trong chỉ mục tìm kiếm của PubMed (đã thử): thông báo rút bài bị loại ở
# bước kiểm tra loại bài sau efetch (BAD_PUB_TYPES) và thường không có abstract.
PUBMED_EXCLUDE = 'NOT preprint[pt] NOT "retracted publication"[pt] NOT letter[pt] NOT editorial[pt] NOT comment[pt]'
PUBMED_TIERS = [  # (mức bằng chứng, bộ lọc loại bài, chỉ lấy EVIDENCE_YEARS năm gần nhất)
    ("review_guideline", "(systematic review[pt] OR meta-analysis[pt] OR practice guideline[pt] OR guideline[pt])",
     True),
    ("rct", "randomized controlled trial[pt]", True),
    ("other", "", False),
]
EPMC_EXCLUDE = ('AND NOT SRC:PPR AND NOT PUB_TYPE:"retracted publication" AND NOT PUB_TYPE:"retraction of publication" '
                'AND NOT PUB_TYPE:"letter" AND NOT PUB_TYPE:"editorial" AND NOT PUB_TYPE:"comment"')
EPMC_TIERS = [
    ("review_guideline", '(PUB_TYPE:"systematic-review" OR PUB_TYPE:"Meta-Analysis" OR PUB_TYPE:"Practice Guideline" '
                         'OR PUB_TYPE:"Guideline")', True),
    ("rct", 'PUB_TYPE:"Randomized Controlled Trial"', True),
    ("other", "", False),
]
BAD_PUB_TYPES = {"preprint", "retracted publication", "retraction of publication", "letter", "editorial", "comment"}

_VN_ALIAS_ITEMS = tuple(sorted(VN_DRUG_ALIASES.items(), key=lambda x: -len(x[0])))
_VN_ALIAS_PATTERNS = tuple((re.compile(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", re.I), v) for k, v in _VN_ALIAS_ITEMS)


def normalize_drug_query(query: str) -> str:
    """Thay thế biệt dược / tên thuốc phổ biến tại Việt Nam bằng tên hoạt chất quốc tế (INN) trước khi tra RxNorm
    và trước khi tìm bài báo (tránh giữ tên biệt dược hiếm làm hỏng truy vấn AND của PubMed/Europe PMC)."""
    if not query:
        return ""
    folded = fold(query)
    if not any(rx.search(folded) for rx, _ in _VN_ALIAS_PATTERNS):
        return query
    out = query
    for rx, inn in _VN_ALIAS_PATTERNS:
        if rx.search(out):
            out = rx.sub(inn, out)
        elif rx.search(fold(out)) and inn not in fold(out):
            out = f"{out} {inn}"
    return re.sub(r"\s+", " ", out).strip()


def _extract_vn_inns(text: str | None) -> list[str]:
    if not text:
        return []
    folded = fold(text)
    found: list[str] = []
    for rx, inn in _VN_ALIAS_PATTERNS:
        if rx.search(folded) and inn not in found:
            found.append(inn)
    return found


def extract_relevant_window(text: str, query_en: str, max_chars: int = PASSAGE_CHARS) -> str:
    """Giữ dòng tiêu đề và chọn cửa sổ đoạn văn liên quan nhất tới `query_en` thay vì cắt cứng đầu văn bản."""
    if not text or len(text) <= max_chars:
        return text
    title, body = "", text
    if "\n" in text:
        first, rest = text.split("\n", 1)
        if len(first) <= 240 and rest.strip():
            title, body = first.strip(), rest.strip()
    prefix = f"{title}\n" if title else ""
    budget = max_chars - len(prefix)
    if budget < 120:
        return trim(text, max_chars)

    # Tách đoạn theo dòng trống / xuống dòng; đoạn quá dài tách tiếp theo câu
    raw_paras = [p.strip() for p in re.split(r"\n+", body) if p.strip()]
    segments: list[str] = []
    max_seg = max(240, budget // 2)
    for p in raw_paras:
        if len(p) <= max_seg:
            segments.append(p)
        else:
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", p) if s.strip()]
            segments.extend(sents or [p])
    if not segments:
        return trim(text, max_chars)

    norm_q = normalize_drug_query(query_en)
    q_terms = set(Tool2.search_terms(norm_q))
    q_low = f" {norm_q.lower()} "
    for keys, _ in LABEL_SECTIONS:
        for k in keys:
            if k in q_low:
                q_terms.update(Tool2._words(k))
    if not q_terms:
        return trim(text, max_chars)

    def score_seg(seg: str) -> float:
        words = Tool2._words(seg)
        if not words:
            return 0.0
        wset = set(words)
        uniq = sum(1 for t in q_terms if t in wset or any(len(t) >= 5 and w.startswith(t) for w in wset))
        if not uniq:
            return 0.0
        total = sum(1 for w in words if w in q_terms)
        return uniq * 2.0 + total * 0.25

    scores = [score_seg(s) for s in segments]
    best_i = max(range(len(scores)), key=lambda i: scores[i])
    if scores[best_i] <= 0:
        return trim(text, max_chars)

    # Đoạn neo dài hơn ngân sách: cắt quanh vị trí khớp từ khóa đầu tiên
    if len(segments[best_i]) > budget:
        seg = segments[best_i]
        low = seg.lower()
        positions = [low.find(t) for t in q_terms if low.find(t) >= 0]
        pos = min(positions) if positions else 0
        start = max(0, pos - budget // 4)
        if start > 0:
            sp = seg.find(" ", start)
            if 0 <= sp < start + 40:
                start = sp + 1
        snippet = trim(seg[start:], budget - (4 if start > 0 else 0))
        return f"{prefix}{'... ' if start > 0 else ''}{snippet}"[:max_chars]

    left = right = best_i
    used_len = len(segments[best_i])
    while True:
        cand = []
        if left > 0 and used_len + 1 + len(segments[left - 1]) <= budget:
            cand.append((scores[left - 1], -1, left - 1))
        if right + 1 < len(segments) and used_len + 1 + len(segments[right + 1]) <= budget:
            cand.append((scores[right + 1], 1, right + 1))
        if not cand:
            break
        cand.sort(key=lambda x: (-x[0], x[1]))
        _, direction, nxt = cand[0]
        if direction < 0:
            left = nxt
        else:
            right = nxt
        used_len += 1 + len(segments[nxt])

    assembled = "\n".join(segments[left:right + 1])
    out = f"{prefix}{assembled}"
    return out if len(out) <= max_chars else trim(out, max_chars)


class Tool2:
    """API y khoa mở theo chuỗi nguồn (TOOL2_CHAINS). Phản hồi API được cache theo URL + tham số."""

    def __init__(self, cache_dir: Path, mode: str = "extended"):
        self.cache_dir, self.mode = cache_dir, mode
        self.chains = TOOL2_CHAINS[mode]
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "dental-agentic-rag-benchmark/1.0"
        self.session.mount("https://", HTTPAdapter(max_retries=Retry(total=4, backoff_factor=2,
                                                                     status_forcelist=[429, 500, 502, 503, 504],
                                                                     allowed_methods=["GET"])))
        # E-utilities: thử lại ít (1 lần) để lỗi 5xx chuyển nhanh sang nguồn kế tiếp thay vì chờ ~30 s mỗi lệnh gọi
        self.session.mount(EUTILS, HTTPAdapter(max_retries=Retry(total=1, backoff_factor=1,
                                                                 status_forcelist=[429, 500, 502, 503, 504],
                                                                 allowed_methods=["GET"])))
        self._last: dict[str, float] = {}

    # ------------------------------------------------ HTTP + cache

    def _get(self, base: str, path: str = "", **params) -> str | None:
        url = base + path
        key = hashlib.sha1(json.dumps([url, sorted(params.items())]).encode()).hexdigest()
        cache = self.cache_dir / f"{key}.json"
        if cache.exists():
            return json.loads(cache.read_text(encoding="utf-8"))["body"]
        wait = DELAY.get(base, 0) - (time.monotonic() - self._last.get(base, 0))
        if wait > 0:
            time.sleep(wait)
        r = self.session.get(url, params=params, timeout=60)
        self._last[base] = time.monotonic()
        body = None if r.status_code == 404 else r.text
        if r.status_code not in (200, 404):
            r.raise_for_status()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"url": url, "params": params, "body": body}, ensure_ascii=False), encoding="utf-8")
        return body

    def _json(self, base: str, path: str = "", **params) -> dict:
        body = self._get(base, path, **params)
        return json.loads(body) if body else {}

    # ------------------------------------------------ lập kế hoạch và chạy chuỗi nguồn

    @staticmethod
    def label_sections(query_en: str) -> list[tuple[str, ...]]:
        q = f" {query_en.lower()} "
        return [sections for keys, sections in LABEL_SECTIONS if any(k in q for k in keys)]

    @staticmethod
    def plan(query_en: str, scope: str | None) -> str:
        if scope == "dental_out_of_kb":
            return "medlineplus"
        q = f" {query_en.lower()} "
        if any(w in q for w in EFFICACY) or not Tool2.label_sections(query_en):
            return "pubmed"
        return "label"

    def fetch(self, query_en: str, scope: str | None = None, used=(), query_vi: str | None = None) -> dict:
        """Chạy chuỗi nguồn của loại câu hỏi đến khi đủ TOOL2_PASSAGES đoạn. `used`: các nguồn đã cho đoạn ở vòng
        trước (RETRY) thì bỏ qua; bỏ qua hết mà không được đoạn nào thì cho phép dùng lại."""
        effective_q = normalize_drug_query(query_en)
        plan = self.plan(effective_q, scope)
        intents = self.label_sections(effective_q)
        state = {"drug": None, "rxcui": None, "resolved": False, "query_vi": query_vi}
        result = {"source": plan, "mode": self.mode, "drug": None, "tried": [], "sources": [], "errors": {},
                  "passages": []}
        for allow_used in (False, True):
            if allow_used and (result["passages"] or not set(used) & set(self.chains[plan])):
                break
            for src in self.chains[plan]:
                if len(result["passages"]) >= TOOL2_PASSAGES:
                    break
                if (src in used and not allow_used) or src in result["tried"] \
                        or not self._should_call(src, plan, intents, result):
                    continue
                result["tried"].append(src)
                try:
                    hits = self._call(src, effective_q, intents, state, TOOL2_PASSAGES - len(result["passages"]))
                except Exception as e:  # noqa: BLE001  một nguồn lỗi: ghi lại, chuyển sang nguồn kế tiếp
                    result["errors"][src] = f"{type(e).__name__}: {e}"[:300]
                    continue
                seen = {p["id"] for p in result["passages"]}
                hits = [h for h in hits if h["id"] not in seen]
                if hits:
                    result["passages"] += hits
                    result["sources"].append(src)
        result["drug"] = state["drug"]
        result["passages"] = [
            {**h, "text": extract_relevant_window(h["text"], effective_q)}
            for h in result["passages"][:TOOL2_PASSAGES]
        ]
        return result

    @staticmethod
    def _should_call(src: str, plan: str, intents: list, result: dict) -> bool:
        got = set(result["sources"])
        if plan == "label" and src in LITERATURE_SOURCES and got & LABEL_SOURCES:
            return False                          # câu về thuốc: chỉ tìm bài báo khi không lấy được nhãn
        if src == "dailymed":                     # nhãn dự phòng: chỉ khi openFDA không cho đoạn nào
            return not got & LABEL_SOURCES
        if src == "europepmc":                    # dự phòng của PubMed
            return "pubmed" not in got
        if src == "medlineplus_connect":          # tóm tắt cho người bệnh: câu hỏi "dùng để làm gì" hoặc không có nhãn
            return USES_SECTIONS in intents or not got & LABEL_SOURCES
        return True

    def _call(self, src: str, query_en: str, intents: list, state: dict, k: int) -> list[dict]:
        if src in ("openfda", "dailymed", "medlineplus_connect") and not state["resolved"]:
            state["resolved"] = True
            state["drug"], state["rxcui"] = self.resolve_drug(query_en, query_vi=state.get("query_vi"))
        if src == "openfda":
            return self.label(state["drug"], intents, query_en) if state["drug"] else []
        if src == "dailymed":
            return self.dailymed(state["drug"], intents, query_en) if state["drug"] else []
        if src == "medlineplus_connect":
            return self.medlineplus_connect(state["rxcui"], query_en) if state["rxcui"] else []
        if src == "pubmed":
            return self.pubmed(query_en, k)
        if src == "europepmc":
            return self.europepmc(query_en, k)
        if src == "statpearls":
            return self.statpearls(query_en, k)
        if src == "medlineplus":
            return self.medlineplus(query_en)
        raise ValueError(f"nguồn không biết: {src}")

    # ------------------------------------------------ RxNorm: tên thuốc -> hoạt chất (+ RxCUI)

    @staticmethod
    def _words(text: str) -> list[str]:
        return re.findall(r"[a-z][a-z0-9-]*", text.lower())

    @staticmethod
    def _covered(name: str, words: list[str]) -> bool:
        toks = [t for t in Tool2._words(name) if len(t) > 1]
        return bool(toks) and all(any(w == t or (len(t) >= 5 and (w.startswith(t) or t.startswith(w)) and len(w) >= 5)
                                      for w in words) for t in toks)

    def _ingredients(self, rxcui: str) -> list[tuple[str, str]]:
        data = self._json(RXNAV, f"/rxcui/{rxcui}/related.json", tty="IN MIN")
        groups = (data.get("relatedGroup") or {}).get("conceptGroup") or []
        pairs = {p["name"]: p["rxcui"] for g in groups for p in g.get("conceptProperties") or []}
        return sorted(pairs.items(), key=lambda x: (-len(self._words(x[0])), x[0]))

    def ingredient(self, query_en: str) -> str | None:
        return self.resolve_drug(query_en)[0]

    def resolve_drug(self, query_en: str, spell_checked: bool = False,
                     query_vi: str | None = None) -> tuple[str | None, str | None]:
        """(hoạt chất hoặc "brand:<tên>", RxCUI). Ánh xạ biệt dược VN trước, sau đó tra RxNorm (kèm 1 lượt sửa
        chính tả nếu cần)."""
        normalized = normalize_drug_query(query_en)
        if query_vi:
            extra_inns = [inn for inn in _extract_vn_inns(query_vi) if inn not in normalized.lower()]
            if extra_inns:
                normalized = f"{normalized} {' '.join(extra_inns)}".strip()
        words = self._words(normalized)
        data = self._json(RXNAV, "/approximateTerm.json", term=normalized, maxEntries=5, option=1)
        for c in (data.get("approximateGroup") or {}).get("candidate") or []:
            if c.get("name") and self._covered(c["name"], words):
                found = [p for p in self._ingredients(c["rxcui"]) if self._covered(p[0], words)]
                if found:
                    return found[0]
        content = [w for w in words if w not in STOPWORDS and len(w) >= 4 and not w.isdigit()]
        for term in ([f"{a} {b}" for a, b in zip(content, content[1:])] + content)[:12]:
            ids = (self._json(RXNAV, "/rxcui.json", name=term, search=2).get("idGroup") or {}).get("rxnormId")
            if not ids:
                continue
            covered = [p for p in self._ingredients(ids[0]) if self._covered(p[0], words)]
            if covered:
                return covered[0]
            props = self._json(RXNAV, f"/rxcui/{ids[0]}/properties.json").get("properties") or {}
            if props.get("tty") == "BN":
                return f"brand:{term}", ids[0]
        if not spell_checked:
            fixed = normalized
            for w in [w for w in content if len(w) >= 5 and w not in GENERIC][:4]:
                sugg = (self._json(RXNAV, "/spellingsuggestions.json", name=w).get("suggestionGroup") or {})
                options = (sugg.get("suggestionList") or {}).get("suggestion") or []
                if options and options[0].lower() != w:
                    fixed = re.sub(rf"\b{re.escape(w)}\b", options[0].lower(), fixed, flags=re.I)
            if fixed != normalized:
                return self.resolve_drug(fixed, spell_checked=True)
        return None, None

    # ------------------------------------------------ nhãn thuốc: openFDA, DailyMed, MedlinePlus Connect

    @staticmethod
    def _label_score(lab: dict, intents: list, n_drugs: int, query_en: str) -> float:
        fda = lab.get("openfda") or {}
        names = " ".join((fda.get("generic_name") or []) + (fda.get("brand_name") or [])).lower()
        q = query_en.lower()
        score = 4 * sum(any(lab.get(s) for s in sections) for sections in intents)
        score += 2 * bool(set(fda.get("route") or []) & ORAL_ROUTES)
        score += 1 * ("HUMAN PRESCRIPTION DRUG" in (fda.get("product_type") or []))
        score += 2 * any(f in q and f in names for f in DENTAL_FORMS)
        score -= 5 * max(0, len(fda.get("substance_name") or []) - n_drugs)
        score += 1 * bool(APPROVED_APP.match(Tool2._app_number(lab)))  # thuốc được FDA duyệt riêng > chuyên luận OTC
        return score

    @staticmethod
    def _app_number(lab: dict) -> str:
        return ((lab.get("openfda") or {}).get("application_number") or [""])[0]

    @classmethod
    def _approval(cls, lab: dict) -> str | None:
        """"approved" (NDA/ANDA/BLA), "otc_monograph" (M###, part###) hoặc None (không số đăng ký: vi lượng đồng
        căn, thuốc chưa được phê duyệt...)."""
        app = cls._app_number(lab)
        return "approved" if APPROVED_APP.match(app) else "otc_monograph" if MONOGRAPH_APP.match(app) else None

    @staticmethod
    def _drug_parts(drug: str) -> list[str]:
        return [p.strip() for p in drug.removeprefix("brand:").split("/")]

    def label(self, drug: str, intents: list, query_en: str) -> list[dict]:
        results = []
        parts = self._drug_parts(drug)
        if drug.startswith("brand:"):
            searches = [f'openfda.brand_name:"{parts[0]}"']
        else:
            searches = [" AND ".join(f'{field}:"{p}"' for p in parts)
                        for field in ("openfda.generic_name", "openfda.substance_name")]
        for search in searches:
            params = {"search": search, "limit": 25}
            if os.getenv("OPENFDA_API_KEY"):
                params["api_key"] = os.getenv("OPENFDA_API_KEY")
            results = [lab for lab in self._json(OPENFDA, **params).get("results") or [] if self._approval(lab)]
            if results:
                break
        n_drugs = 1 if drug.startswith("brand:") else len(parts)
        best = max(results, key=lambda lab: self._label_score(lab, intents, n_drugs, query_en), default=None)
        if not best:
            return []
        fda = best.get("openfda") or {}
        product = (fda.get("generic_name") or [drug.removeprefix("brand:").upper()])[0]
        route = "/".join(fda.get("route") or [])
        out = []
        for sections in intents:
            sec = next((s for s in sections if best.get(s)), None)
            if sec and all(p["section"] != sec for p in out):
                text = re.sub(r"\s+", " ", " ".join(best[sec])).strip()
                title = f"{product}{f' ({route})' if route else ''} — {sec.replace('_', ' ').capitalize()}"
                set_id = best.get("set_id") or best.get("id")
                url = f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={best['set_id']}" if best.get("set_id") else None
                out.append({"id": f"openfda-{set_id}#{sec}", "src": "openfda",
                            "section": sec, "title": title, "url": url, "text": f"{title}\n{text}",
                            "meta": {"approval": self._approval(best), "application": self._app_number(best),
                                     "label_date": best.get("effective_time")}})
        return out[:TOOL2_PASSAGES]

    @staticmethod
    def _dailymed_score(title: str, n_drugs: int, query_en: str) -> float:
        t, q = title.upper(), query_en.lower()
        inner = re.search(r"\(([^)]*)\)", t)
        n_inner = len([x for x in re.split(r",| AND ", inner.group(1)) if x.strip()]) if inner else n_drugs
        score = 2 * any(w in t for w in ORAL_TITLE_WORDS)
        score += 2 * any(f in q and f.upper() in t for f in DENTAL_FORMS)
        score -= 5 * max(0, n_inner - n_drugs)
        score -= 3 * any(w in t for w in ("TOPICAL", "SKIN", "SCRUB", "WIPE", "CLOTH", "FEMININE", "HAND"))
        return score

    def dailymed(self, drug: str, intents: list, query_en: str) -> list[dict]:
        """DailyMed: tìm SPL theo tên, chọn nhãn hợp nhất với dạng dùng trong miệng, đọc section theo mã LOINC."""
        parts = self._drug_parts(drug)
        listing = self._json(DAILYMED, "/spls.json", drug_name=" ".join(parts), pagesize=25).get("data") or []
        ranked = sorted(listing, key=lambda s: -self._dailymed_score(s.get("title", ""), len(parts), query_en))
        for spl in ranked[:3]:  # tối đa 3 nhãn: nhãn bị loại hoặc thiếu mục được hỏi thì thử nhãn kế
            body = self._get(DAILYMED, f"/spls/{spl['setid']}.xml")
            if not body:
                continue
            root = ET.fromstring(body.encode("utf-8"))
            approval = self._spl_approval(root)
            if not approval:
                continue
            sections = {}
            for sec in root.iter(f"{HL7}section"):
                code = sec.find(f"{HL7}code")
                if code is not None and code.get("code") not in sections:
                    sections[code.get("code")] = re.sub(r"\s+", " ", " ".join(sec.itertext())).strip()
            product = re.sub(r"\s*\[[^\]]*\]\s*$", "", spl.get("title", drug)).strip()
            out = []
            for wanted in intents:
                sec = next((s for s in wanted if sections.get(SECTION_LOINC.get(s, ""))), None)
                if sec and all(p["section"] != sec for p in out):
                    title = f"{product} — {sec.replace('_', ' ').capitalize()}"
                    out.append({"id": f"dailymed-{spl['setid']}#{sec}", "src": "dailymed", "section": sec,
                                "title": title,
                                "url": f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={spl['setid']}",
                                "text": f"{title}\n{sections[SECTION_LOINC[sec]]}",
                                "meta": {"approval": approval[0], "application": approval[1]}})
            if out:
                return out[:TOOL2_PASSAGES]
        return []

    @staticmethod
    def _spl_approval(root) -> tuple[str, str] | None:
        """(mức phê duyệt, loại hồ sơ) của SPL; None nếu không phải nhãn thuốc cho người (vd. thuốc thú y) hoặc thuốc
        chưa được phê duyệt / vi lượng đồng căn / không ghi loại hồ sơ."""
        doc = root.find(f"{HL7}code")
        if doc is None or doc.get("code") not in HUMAN_LABEL_CODES:
            return None
        kinds = [(c.get("displayName") or "") for a in root.iter(f"{HL7}approval") for c in a.findall(f"{HL7}code")]
        if not kinds or any(w in k.lower() for k in kinds for w in ("unapproved", "homeopathic", "export only")):
            return None
        kind = kinds[0]
        if re.match(r"^(NDA|ANDA|BLA)", kind, re.I):
            return "approved", kind
        if "monograph" in kind.lower():
            return "otc_monograph", kind
        return None

    def medlineplus_connect(self, rxcui: str, query_en: str) -> list[dict]:
        """MedlinePlus Connect: tóm tắt thuốc viết cho người bệnh theo RxCUI; chọn mục khớp dạng thuốc trong câu hỏi
        (vd. "mouth rinse" thay vì "topical")."""
        data = self._json(MPLUS_CONNECT, **{"mainSearchCriteria.v.cs": "2.16.840.1.113883.6.88",
                                             "mainSearchCriteria.v.c": rxcui,
                                             "knowledgeResponseType": "application/json",
                                             "informationRecipient.languageCode.c": "en"})
        entries = (data.get("feed") or {}).get("entry") or []
        words = set(self._words(query_en)) | {"mouth", "oral", "dental"}
        best = max(entries, key=lambda e: len(set(self._words((e.get("title") or {}).get("_value", ""))) & words),
                   default=None)
        if not best:
            return []
        title = (best.get("title") or {}).get("_value", "")
        summary = self._plain((best.get("summary") or {}).get("_value", ""))
        link = ((best.get("link") or [{}])[0].get("href") or "").split("?")[0]
        return [{"id": f"medlineplus-connect-{link or rxcui}", "src": "medlineplus_connect",
                 "title": title or None, "url": link or None,
                 "text": f"{title}\n{summary}".strip()}] if summary else []

    # ------------------------------------------------ bài báo: PubMed, StatPearls, Europe PMC

    @staticmethod
    def search_terms(query_en: str) -> list[str]:
        """Từ khóa cho PubMed / Europe PMC: bỏ dấu câu, ngoặc, từ hỏi và từ chung chung, giữ thứ tự, tối đa
        SEARCH_TERMS từ. Chỉ còn từ chung chung thì giữ lại chúng."""
        words = list(dict.fromkeys(w.strip("-") for w in Tool2._words(query_en)))
        words = [w for w in words if len(w) > 1 and w not in QUESTION_WORDS]
        core = [w for w in words if w not in EVIDENCE_NOISE]
        return (core or words)[:SEARCH_TERMS]

    def _eutils_common(self) -> dict:
        common = {"tool": "dental-agentic-rag"}
        if os.getenv("CONTACT_EMAIL"):
            common["email"] = os.getenv("CONTACT_EMAIL")
        if os.getenv("NCBI_API_KEY"):
            common["api_key"] = os.getenv("NCBI_API_KEY")
        return common

    @staticmethod
    def _recent_years() -> tuple[int, int]:
        year = datetime.now().year
        return year - EVIDENCE_YEARS, year

    def _pubmed_ids(self, terms: list[str], k: int, base: str, tiers: list) -> dict[str, str]:
        """PMID -> mức bằng chứng, lấy lần lượt theo tầng (tổng quan/hướng dẫn -> RCT -> còn lại) đến khi đủ k bài.
        Hai tầng đầu chỉ AND các từ khóa, tầng cuối thử AND rồi OR."""
        common = self._eutils_common()
        start, end = self._recent_years()
        ids: dict[str, str] = {}
        for i, (level, pt_filter, recent) in enumerate(tiers):
            # dấu cách = AND trong PubMed nhưng vẫn để PubMed nhận cụm từ ("dry socket" -> MeSH)
            queries = [" ".join(terms)] + ([" OR ".join(terms)] if i == len(tiers) - 1 and len(terms) > 1 else [])
            for t in queries:
                if len(ids) >= k:
                    return ids
                term = f"({t}) AND {base}" + (f" AND {pt_filter}" if pt_filter else "") + f" {PUBMED_EXCLUDE}"
                dates = {"datetype": "pdat", "mindate": str(start), "maxdate": str(end)} if recent else {}
                data = self._json(EUTILS, "/esearch.fcgi", db="pubmed", term=term, retmax=k, sort="relevance",
                                  retmode="json", **dates, **common)
                for pmid in (data.get("esearchresult") or {}).get("idlist") or []:
                    ids.setdefault(pmid, level)
                if ids and i == len(tiers) - 1:
                    break  # tầng cuối: AND đã ra bài thì không nới sang OR
        return ids

    def _pubmed_search(self, query_en: str, k: int, base: str, tiers: list) -> list[dict]:
        """esearch theo tầng + efetch. Đọc cả PubmedArticle và PubmedBookArticle (StatPearls). Sau khi tải còn kiểm tra
        lại loại bài (bỏ preprint, bài đã rút, thư, xã luận) và bỏ chương StatPearls đã lưu trữ (Archived)."""
        terms = self.search_terms(query_en)
        if not terms or k <= 0:
            return []
        levels = self._pubmed_ids(terms, k, base, tiers)
        if not levels:
            return []
        body = self._get(EUTILS, "/efetch.fcgi", db="pubmed", id=",".join(levels), retmode="xml",
                         **self._eutils_common())
        if not body:
            return []
        out = []
        for art in ET.fromstring(body.encode("utf-8")):
            if art.tag not in ("PubmedArticle", "PubmedBookArticle"):
                continue
            pmid = art.findtext(".//PMID")
            node = art.find(".//ArticleTitle")
            title = "".join(node.itertext()).strip() if node is not None else ""
            abstract = re.sub(r"\s+", " ", " ".join("".join(a.itertext()) for a in art.iter("AbstractText"))).strip()
            pub_types = [(t.text or "").strip() for t in art.iter("PublicationType")]
            book = art.find(".//BookTitle")
            src = "pubmed" if book is None else (book.get("book") or "book")
            if {t.lower() for t in pub_types} & BAD_PUB_TYPES or "(archived)" in title.lower():
                continue
            if len(abstract) >= MIN_ABSTRACT_CHARS:
                year = art.findtext(".//PubDate/Year") or art.findtext(".//ArticleDate/Year") \
                    or art.findtext(".//ContributionDate/Year")
                out.append({"id": f"pubmed-{pmid}", "src": src, "title": title or None,
                            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else None,
                            "text": f"{title}\n{abstract}".strip(),
                            "meta": {"level": levels.get(pmid, "other") if book is None else "textbook",
                                     "year": int(year) if year and year.isdigit() else None,
                                     "pub_types": pub_types}})
        order = list(levels)
        return sorted(out, key=lambda h: order.index(h["id"].removeprefix("pubmed-"))
                      if h["id"].removeprefix("pubmed-") in order else len(order))

    def pubmed(self, query_en: str, k: int) -> list[dict]:
        return self._pubmed_search(query_en, k, "hasabstract", PUBMED_TIERS)

    def statpearls(self, query_en: str, k: int) -> list[dict]:
        """Chương StatPearls (NCBI Bookshelf) qua PubMed: bài tổng quan lâm sàng cho chủ đề ngoài 5 nhóm bệnh."""
        return self._pubmed_search(query_en, min(k, 2), "statpearls[book]", [("textbook", "", False)])

    def europepmc(self, query_en: str, k: int) -> list[dict]:
        """Europe PMC REST (resultType=core có sẵn abstract), cùng các tầng mức bằng chứng và bộ lọc như PubMed. id giữ
        dạng pubmed-<PMID> khi bài có PMID, để trùng id với kết quả PubMed của cùng bài."""
        terms = self.search_terms(query_en)
        if not terms or k <= 0:
            return []
        start, end = self._recent_years()
        out, seen = [], set()
        for i, (level, pt_filter, recent) in enumerate(EPMC_TIERS):
            queries = [" ".join(terms)] + ([" OR ".join(terms)] if i == len(EPMC_TIERS) - 1 and len(terms) > 1
                                           else [])
            for t in queries:
                if len(out) >= k:
                    return out[:k]
                query = f"({t}) AND HAS_ABSTRACT:y AND LANG:eng {EPMC_EXCLUDE}" \
                    + (f" AND {pt_filter}" if pt_filter else "") \
                    + (f" AND FIRST_PDATE:[{start}-01-01 TO {end}-12-31]" if recent else "")
                data = self._json(EUROPEPMC, query=query, resultType="core", format="json", pageSize=k * 2)
                found = 0
                for r in (data.get("resultList") or {}).get("result") or []:
                    pub_types = ((r.get("pubTypeList") or {}).get("pubType")) or []
                    if r.get("source") == "PPR" or {t.lower() for t in pub_types} & BAD_PUB_TYPES:
                        continue
                    abstract = self._plain(r.get("abstractText") or "")
                    rid = f"pubmed-{r['pmid']}" if r.get("pmid") else f"europepmc-{r.get('source')}-{r.get('id')}"
                    if len(abstract) >= MIN_ABSTRACT_CHARS and rid not in seen:
                        seen.add(rid)
                        found += 1
                        year = r.get("pubYear")
                        title_ep = self._plain(r.get("title") or "")
                        url_ep = f"https://pubmed.ncbi.nlm.nih.gov/{r['pmid']}/" if r.get("pmid") else None
                        out.append({"id": rid, "src": "europepmc", "title": title_ep or None, "url": url_ep,
                                    "text": f"{title_ep}\n{abstract}".strip(),
                                    "meta": {"level": level, "year": int(year) if str(year).isdigit() else None,
                                             "pub_types": pub_types}})
                if found and i == len(EPMC_TIERS) - 1:
                    break
        return out[:k]

    # ------------------------------------------------ MedlinePlus Health Topics

    @staticmethod
    def _plain(markup: str) -> str:
        text = re.sub(r"<(li)[^>]*>", "\n- ", markup)
        text = re.sub(r"<(p|br|ul|ol)[^>]*>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", html.unescape(text))).strip()

    def medlineplus(self, query_en: str) -> list[dict]:
        content = [w for w in self._words(query_en) if w not in STOPWORDS | GENERIC and len(w) >= 3]
        terms = [query_en] + [" ".join(content[:k]) for k in (3, 2) if len(content) >= k]
        longest = max(content, key=len, default="")
        if len(longest) >= 7:
            terms.append(longest)
        docs = []
        for term in dict.fromkeys(terms):
            body = self._get(MEDLINEPLUS, db="healthTopics", term=term, retmax=1)
            docs = list(ET.fromstring(body).iter("document")) if body else []
            if docs:
                break
        out = []
        for doc in docs:
            fields = {c.get("name"): self._plain(c.text or "") for c in doc.iter("content")}
            if fields.get("FullSummary"):
                url_mp = doc.get("url")
                out.append({"id": f"medlineplus-{url_mp}", "src": "medlineplus",
                            "title": fields.get("title") or None, "url": url_mp,
                            "text": f"{fields.get('title', '')}\n{fields['FullSummary']}".strip()})
        return out[:1]
