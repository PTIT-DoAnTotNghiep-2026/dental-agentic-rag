"""Tool 2: tra cứu thông tin ngoài kho nội bộ qua API y khoa mở. Nguồn được chọn theo loại câu hỏi:

    câu về thuốc (liều, chống chỉ định, mang thai, tác dụng phụ, ...) có tên hoạt chất
        -> RxNorm chuẩn hóa tên -> nhãn thuốc openFDA, lấy đúng mục được hỏi
    câu hỏi hiệu quả / so sánh, hoặc không xác định được hoạt chất -> abstract PubMed
    câu nha khoa ngoài 5 nhóm (scope = dental_out_of_kb) -> MedlinePlus Health Topics, thiếu thì bổ sung PubMed

Cùng hàm `Tool2.fetch` dùng để sinh mẫu CHECK + ANSWER có đoạn Tool 2 và để pipeline gọi lúc chạy thật, nên đoạn văn
mô hình thấy khi train và khi chạy có cùng dạng. Phản hồi API được cache theo URL + tham số (thư mục `cache_dir`).

Khóa API (không bắt buộc, đọc từ .env): OPENFDA_API_KEY (nâng giới hạn openFDA), NCBI_API_KEY (PubMed 10 request/giây).
"""
import hashlib
import html
import json
import os
import random
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from ...http import make_session
from ...settings import CONTACT_EMAIL, DATA_DIR
from ...storage import read_jsonl

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
RXNAV = "https://rxnav.nlm.nih.gov/REST"
OPENFDA = "https://api.fda.gov/drug/label.json"
MEDLINEPLUS = "https://wsearch.nlm.nih.gov/ws/query"
# giãn cách giữa 2 request cùng host: NCBI 3/giây (không key), RxNav 20/giây, openFDA 240/phút, MedlinePlus 85/phút
DELAY = {EUTILS: 0.4, RXNAV: 0.06, OPENFDA: 0.25, MEDLINEPLUS: 0.75}
MAX_PASSAGES = 3
MIN_ABSTRACT_CHARS = 200
MEDLINEPLUS_TOPICS = 1  # chủ đề MedlinePlus rộng (ví dụ "Tooth Disorders"), lấy 1 chủ đề và bổ sung abstract PubMed
FINAL_DIR = DATA_DIR / "data_final"

# (từ khóa trong query_en, các mục nhãn openFDA theo thứ tự ưu tiên). Câu khớp nhiều ý thì lấy mỗi ý một mục.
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
    (("monograph", "indication", "used for", "what is", "uses", "patient information", "summary", "classification",
      "mechanism", "pharmacolog"), ("indications_and_usage", "description", "mechanism_of_action")),
]
# câu hỏi hiệu quả / so sánh: nhãn thuốc không trả lời, cần bằng chứng nghiên cứu
EFFICACY = ("effective", "efficacy", "effectiveness", "versus", " vs ", "compared", "comparison", "better than",
            "superior", "trial", "outcome")
ORAL_ROUTES = {"ORAL", "DENTAL", "BUCCAL", "PERIODONTAL", "SUBGINGIVAL", "ORAL MUCOSAL", "SUBLINGUAL",
               "INFILTRATION"}
DENTAL_FORMS = ("rinse", "mouthwash", "mouth wash", "gel", "varnish", "toothpaste", "dentifrice", "lozenge", "dental")
STOPWORDS = set("""a an and or of in on at to for with without by from after before during the is are be can do does
how what when which who why use used using effect effects side safety safe dental dentistry oral mouth tooth teeth
gum gums patient patients children child adult adults pregnancy pregnant dose dosage risk treatment therapy drug drugs
information summary profile percent mg ml day daily first second third trimester warnings warning""".split())
# từ chung chung, bỏ khi rút gọn truy vấn MedlinePlus (giữ lại sẽ khớp nhầm chủ đề, ví dụ "management" -> huyết áp)
GENERIC = set("""management manage treat treated treating causes cause symptoms signs prevention prevent interval
replacement duration long time versus compared comparison options procedure care home""".split())


class Tool2:
    def __init__(self, cache_dir: Path | None = None):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.session = make_session()
        self._last: dict[str, float] = {}

    # ---------- HTTP có cache ----------

    def _get(self, base: str, path: str = "", **params) -> str | None:
        """GET có cache; 404 (openFDA trả khi không có kết quả) thì trả None."""
        url = base + path
        key = hashlib.sha1(json.dumps([url, sorted(params.items())]).encode()).hexdigest()
        cache = self.cache_dir / "http" / f"{key}.json" if self.cache_dir else None
        if cache and cache.exists():
            return json.loads(cache.read_text(encoding="utf-8"))["body"]
        wait = DELAY.get(base, 0) - (time.monotonic() - self._last.get(base, 0))
        if wait > 0:
            time.sleep(wait)
        r = self.session.get(url, params=params, timeout=60)
        self._last[base] = time.monotonic()
        body = None if r.status_code == 404 else r.text
        if r.status_code not in (200, 404):
            r.raise_for_status()
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"url": url, "params": params, "body": body}, ensure_ascii=False),
                             encoding="utf-8")
        return body

    def _json(self, base: str, path: str = "", **params) -> dict:
        body = self._get(base, path, **params)
        return json.loads(body) if body else {}

    # ---------- chọn nguồn ----------

    @staticmethod
    def label_sections(query_en: str) -> list[tuple[str, ...]]:
        q = f" {query_en.lower()} "
        return [sections for keys, sections in LABEL_SECTIONS if any(k in q for k in keys)]

    @staticmethod
    def plan(query_en: str, scope: str | None = None) -> str:
        """Nguồn dự kiến: medlineplus | pubmed | label (label vẫn có thể lùi về pubmed nếu không tra được thuốc)."""
        if scope == "dental_out_of_kb":
            return "medlineplus"
        q = f" {query_en.lower()} "
        if any(w in q for w in EFFICACY) or not Tool2.label_sections(query_en):
            return "pubmed"
        return "label"

    def fetch(self, query_en: str, scope: str | None = None) -> dict:
        """{"source": nguồn thực dùng, "drug": hoạt chất hoặc None, "passages": [{"id", "src", "text"}]}."""
        source, drug, hits = self.plan(query_en, scope), None, []
        if source == "label":
            drug = self.ingredient(query_en)
            hits = self.label(drug, self.label_sections(query_en), query_en) if drug else []
            if not hits:
                source = "pubmed"
        if source == "medlineplus":
            hits = self.medlineplus(query_en)
            if len(hits) < MAX_PASSAGES:
                hits += self.pubmed(query_en, MAX_PASSAGES - len(hits))
        if source == "pubmed":
            hits = self.pubmed(query_en, MAX_PASSAGES)
        return {"source": source, "drug": drug, "passages": hits[:MAX_PASSAGES]}

    # ---------- RxNorm ----------

    @staticmethod
    def _words(text: str) -> list[str]:
        return re.findall(r"[a-z][a-z0-9-]*", text.lower())

    @staticmethod
    def _covered(name: str, words: list[str]) -> bool:
        """Mọi từ của tên thuốc có trong câu hỏi (chấp nhận số nhiều / biến thể đuôi)."""
        toks = [t for t in Tool2._words(name) if len(t) > 1]
        return bool(toks) and all(any(w == t or (len(t) >= 5 and (w.startswith(t) or t.startswith(w)) and len(w) >= 5)
                                      for w in words) for t in toks)

    def _ingredients(self, rxcui: str) -> list[str]:
        data = self._json(RXNAV, f"/rxcui/{rxcui}/related.json", tty="IN MIN")
        groups = (data.get("relatedGroup") or {}).get("conceptGroup") or []
        names = [p["name"] for g in groups for p in g.get("conceptProperties") or []]
        return sorted(set(names), key=lambda n: (-len(self._words(n)), n))  # tổ hợp (MIN) trước hoạt chất đơn

    def ingredient(self, query_en: str) -> str | None:
        """Hoạt chất trong câu hỏi ("amoxicillin / clavulanate" với thuốc phối hợp), hoặc "brand:<tên>" với biệt dược.
        Tìm gần đúng cả câu trước; tên RxNorm khớp phải nằm trong câu hỏi, tránh kiểu "ibuprofen kidney" ->
        "kidney bean". Không được thì tra từng cụm 2 từ / 1 từ."""
        words = self._words(query_en)
        data = self._json(RXNAV, "/approximateTerm.json", term=query_en, maxEntries=5, option=1)
        for c in (data.get("approximateGroup") or {}).get("candidate") or []:
            if c.get("name") and self._covered(c["name"], words):
                found = [n for n in self._ingredients(c["rxcui"]) if self._covered(n, words)]
                if found:
                    return found[0]
        content = [w for w in words if w not in STOPWORDS and len(w) >= 4 and not w.isdigit()]
        terms = [f"{a} {b}" for a, b in zip(content, content[1:])] + content
        for term in terms[:12]:
            ids = (self._json(RXNAV, "/rxcui.json", name=term, search=2).get("idGroup") or {}).get("rxnormId")
            if not ids:
                continue
            names = self._ingredients(ids[0])
            covered = [n for n in names if self._covered(n, words)]
            if covered:
                return covered[0]
            # biệt dược (Listerine, Augmentin): một tên có thể ứng với nhiều công thức, nên tra nhãn theo tên biệt dược
            props = self._json(RXNAV, f"/rxcui/{ids[0]}/properties.json").get("properties") or {}
            if props.get("tty") == "BN":
                return f"brand:{term}"
        return None

    # ---------- openFDA ----------

    @staticmethod
    def _label_score(lab: dict, intents: list[tuple[str, ...]], n_drugs: int, query_en: str) -> float:
        fda = lab.get("openfda") or {}
        routes = set(fda.get("route") or [])
        names = " ".join((fda.get("generic_name") or []) + (fda.get("brand_name") or [])).lower()
        q = query_en.lower()
        score = 4 * sum(any(lab.get(s) for s in sections) for sections in intents)  # số ý hỏi nhãn trả lời được
        score += 2 * bool(routes & ORAL_ROUTES)
        score += 1 * ("HUMAN PRESCRIPTION DRUG" in (fda.get("product_type") or []))
        score += 2 * any(f in q and f in names for f in DENTAL_FORMS)
        # nhãn phối hợp thêm hoạt chất khác (ví dụ hỏi paracetamol mà nhãn là oxycodone + acetaminophen) nói về thuốc khác
        score -= 5 * max(0, len(fda.get("substance_name") or []) - n_drugs)
        return score

    def label(self, drug: str, intents: list[tuple[str, ...]], query_en: str) -> list[dict]:
        """Các mục nhãn trả lời đúng ý hỏi, lấy từ nhãn phù hợp nhất (đường dùng nha khoa / đường uống, thuốc kê đơn)."""
        results = []
        parts = [p.strip() for p in drug.removeprefix("brand:").split("/")]
        if drug.startswith("brand:"):
            searches = [f'openfda.brand_name:"{parts[0]}"']
        else:  # thuốc phối hợp: nhãn phải chứa mọi hoạt chất
            searches = [" AND ".join(f'{field}:"{p}"' for p in parts)
                        for field in ("openfda.generic_name", "openfda.substance_name")]
        for search in searches:
            params = {"search": search, "limit": 25}
            if os.getenv("OPENFDA_API_KEY"):
                params["api_key"] = os.getenv("OPENFDA_API_KEY")
            results = self._json(OPENFDA, **params).get("results") or []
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
                out.append({"id": f"openfda-{best.get('set_id') or best.get('id')}#{sec}", "src": "openfda",
                            "section": sec, "text": f"{title}\n{text}"})
        return out[:MAX_PASSAGES]

    # ---------- PubMed ----------

    def pubmed(self, query_en: str, k: int = MAX_PASSAGES) -> list[dict]:
        """Tối đa k abstract liên quan nhất; không có kết quả thì thử lại với 4 từ đầu của truy vấn."""
        if k <= 0:
            return []
        common = {"tool": "dental-agentic-rag", "email": CONTACT_EMAIL}
        if os.getenv("NCBI_API_KEY"):
            common["api_key"] = os.getenv("NCBI_API_KEY")
        ids = []
        for t in (query_en, " ".join(query_en.split()[:4])):
            data = self._json(EUTILS, "/esearch.fcgi", db="pubmed", term=f"({t}) AND hasabstract[text]", retmax=k,
                              sort="relevance", retmode="json", **common)
            ids = (data.get("esearchresult") or {}).get("idlist") or []
            if ids:
                break
        if not ids:
            return []
        root = ET.fromstring(self._get(EUTILS, "/efetch.fcgi", db="pubmed", id=",".join(ids), retmode="xml", **common))
        out = []
        for art in root.iter("PubmedArticle"):
            pmid = art.findtext(".//PMID")
            node = art.find(".//ArticleTitle")
            title = "".join(node.itertext()) if node is not None else ""
            abstract = " ".join("".join(a.itertext()) for a in art.iter("AbstractText")).strip()
            if len(abstract) >= MIN_ABSTRACT_CHARS:  # bỏ abstract rỗng kiểu "Not available."
                out.append({"id": f"pubmed-{pmid}", "src": "pubmed", "text": f"{title}\n{abstract}".strip()})
        return out

    # ---------- MedlinePlus ----------

    @staticmethod
    def _plain(markup: str) -> str:
        text = re.sub(r"<(li)[^>]*>", "\n- ", markup)
        text = re.sub(r"<(p|br|ul|ol)[^>]*>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", html.unescape(text))).strip()

    def medlineplus(self, query_en: str) -> list[dict]:
        """MedlinePlus tìm theo kiểu khớp mọi từ: câu dài thường không có kết quả, nên rút dần còn 3, 2 từ khóa, cuối
        cùng là từ khóa dài nhất (>= 7 ký tự, thường là thuật ngữ như "bruxism"; từ ngắn dễ khớp nhầm chủ đề)."""
        content = [w for w in self._words(query_en) if w not in STOPWORDS | GENERIC and len(w) >= 3]
        terms = [query_en] + [" ".join(content[:k]) for k in (3, 2) if len(content) >= k]
        longest = max(content, key=len, default="")
        if len(longest) >= 7:
            terms.append(longest)
        docs = []
        for term in dict.fromkeys(terms):
            body = self._get(MEDLINEPLUS, db="healthTopics", term=term, retmax=MEDLINEPLUS_TOPICS)
            docs = list(ET.fromstring(body).iter("document")) if body else []
            if docs:
                break
        out = []
        for doc in docs:
            fields = {c.get("name"): self._plain(c.text or "") for c in doc.iter("content")}
            if fields.get("FullSummary"):
                out.append({"id": f"medlineplus-{doc.get('url')}", "src": "medlineplus",
                            "text": f"{fields.get('title', '')}\n{fields['FullSummary']}".strip()})
        return out[:MEDLINEPLUS_TOPICS]


# ---------- chọn câu hỏi và xuất mẫu cho teacher ----------

SPLIT_FILES = {"test": "test/route_test.jsonl", "dev": "sft/sft_dev.jsonl", "train": "sft/sft_train.jsonl"}


def _hash(s: str) -> int:
    return int(hashlib.sha1(s.encode("utf-8")).hexdigest()[:8], 16)


def candidates(final_dir: Path = FINAL_DIR) -> list[dict]:
    """Câu ROUTE gọi tool2 (safety = none) trong các tập đã tách, mỗi câu gốc (seed_id) một câu, ưu tiên cách viết
    gốc. Mẫu sinh ra giữ tập của câu gốc, nên tập test / dev có sẵn mẫu Tool 2 mà không rò rỉ sang train."""
    picked = {}
    for split, rel in SPLIT_FILES.items():
        for r in read_jsonl(final_dir / "finetune_llm" / rel):
            m = r["meta"]
            if m["task"] != "route":
                continue
            label = json.loads(r["messages"][2]["content"])
            if label["safety"] != "none" or "tool2" not in label["tools"]:
                continue
            row = {"source_id": m["seed_id"], "split": split, "qid": m.get("qid"), "category": m["category"],
                   "form": m.get("form"), "query": r["messages"][1]["content"], "label": label}
            old = picked.get(m["seed_id"])
            if old is None or (old["form"] != "orig" and row["form"] == "orig"):
                picked[m["seed_id"]] = row
    return list(picked.values())


def order(rows: list[dict]) -> list[dict]:
    """test, dev trước (ít câu, cần dùng hết); trong mỗi tập xoay vòng theo category để các loại câu cân bằng."""
    out = []
    for split in SPLIT_FILES:
        by_cat = {}
        for r in sorted((r for r in rows if r["split"] == split), key=lambda r: _hash(r["source_id"])):
            by_cat.setdefault(r["category"], []).append(r)
        queues = [by_cat[c] for c in sorted(by_cat)]
        while any(queues):
            out += [q.pop(0) for q in queues if q]
    return out


def tool1_passages(final_dir: Path) -> dict[str, dict]:
    """qid -> đoạn đúng (Tool 1) của câu hỏi gốc trong triplets / queries_dev, dùng cho mẫu trộn Tool 1 + Tool 2."""
    chunks, out = {}, {}
    for f in sorted((final_dir / "chunk_data").glob("*/chunks.jsonl")):
        for c in read_jsonl(f):
            chunks[c["id"]] = c
    for group_dir in sorted((final_dir / "finetune").iterdir()):
        for name in ("triplets_train.jsonl", "queries_dev.jsonl"):
            f = group_dir / name
            if not f.exists():
                continue
            for r in read_jsonl(f):
                pid = (r.get("pos_ids") or [None])[0]
                c = chunks.get(pid)
                text = (r.get("pos") or [None])[0] or (c and (c.get("passage") or c.get("text")))
                if pid and text:
                    out[r["qid"]] = {"id": pid, "src": (c or {}).get("source", pid.split("-")[0]),
                                     "group": r.get("group") or group_dir.name, "text": text}
    return out


def export_items(out_dir: Path, n: int, used: set[str], final_dir: Path = FINAL_DIR) -> list[dict]:
    from .kinds import trim  # tránh import vòng
    tool = Tool2(out_dir / "tool2_cache")
    tool1 = None
    items = []
    for r in order(candidates(final_dir)):
        if len(items) >= n:
            break
        if r["source_id"] in used:
            continue
        label = r["label"]
        got = tool.fetch(label["query_en"], label["scope"])
        if not got["passages"]:
            continue
        passages = []
        # câu gọi cả tool1 và tool2: lúc chạy thật CHECK nhận đoạn của cả hai tool, đoạn Tool 1 đứng trước
        if "tool1" in label["tools"] and r["qid"]:
            tool1 = tool1 if tool1 is not None else tool1_passages(final_dir)
            if p := tool1.get(r["qid"]):
                passages.append({"id": p["id"], "src": p["src"], "tool": "tool1", "group": p["group"],
                                 "text": trim(p["text"])})
        passages += [{"id": h["id"], "src": h["src"], "tool": "tool2", "group": None, "text": trim(h["text"])}
                     for h in got["passages"]]
        for i, p in enumerate(passages, 1):
            p["n"] = i
        items.append({"id": f"t2-{r['source_id']}", "source_id": r["source_id"], "split": r["split"], "qid": r["qid"],
                      "category": r["category"], "query": r["query"], "query_en": label["query_en"],
                      "tool2_source": got["source"], "drug": got["drug"],
                      "mixed": any(p["tool"] == "tool1" for p in passages), "passages": passages})
    random.Random(n).shuffle(items)  # trộn thứ tự trong lô để teacher không gặp liền nhiều câu cùng loại
    return items
