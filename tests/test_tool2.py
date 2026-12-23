"""Unit test cho Tool 2: ánh xạ biệt dược VN, cắt đoạn theo câu hỏi, lọc độ tin cậy FDA/DailyMed/PubMed/Europe PMC,
và chuỗi dự phòng khi retry (chạy hoàn toàn offline với HTTP giả lập)."""

import json
from pathlib import Path

from dental_rag.tool2 import (
    DAILYMED,
    EUTILS,
    EUROPEPMC,
    MEDLINEPLUS,
    MPLUS_CONNECT,
    OPENFDA,
    RXNAV,
    Tool2,
    extract_relevant_window,
    normalize_drug_query,
)


def _mock_tool2(tmp_path: Path, responder):
    t2 = Tool2(tmp_path / "cache", mode="extended")
    t2._get = lambda base, path="", **params: responder(base, path, params)
    return t2


def test_plan_selection():
    assert Tool2.plan("wisdom tooth extraction care", "dental_out_of_kb") == "medlineplus"
    assert Tool2.plan("chlorhexidine vs salt water effectiveness", "in_kb") == "pubmed"
    assert Tool2.plan("amoxicillin side effects pregnancy", "in_kb") == "label"
    assert Tool2.plan("amoxicillin uses", "in_kb") == "label"
    assert Tool2.plan("tooth decay causes", "in_kb") == "pubmed"


def test_normalize_drug_query_maps_vn_brands_and_multiword_aliases():
    assert "acetaminophen" in normalize_drug_query("Panadol Extra side effects")
    assert "amoxicillin clavulanate" in normalize_drug_query("Klamentin 875mg pregnancy warning")
    assert "spiramycin metronidazole" in normalize_drug_query("Rodogyl adverse reactions")
    assert "chlorhexidine" in normalize_drug_query("Nước súc miệng Kin Gingival có gây ố răng không?")
    assert "lidocaine" in normalize_drug_query("Bôi gel Kamistad trị nhiệt miệng")
    assert "diclofenac" in normalize_drug_query("Cataflam contraindications")
    assert "hexetidine" in normalize_drug_query("Givalex mouthwash warnings")
    # Thay thế biệt dược hiếm bằng tên hoạt chất quốc tế để không làm hỏng truy vấn AND trên PubMed/Europe PMC
    norm_klam = normalize_drug_query("Klamentin 875mg pregnancy warning")
    assert "klamentin" not in Tool2.search_terms(norm_klam)
    assert "amoxicillin" in Tool2.search_terms(norm_klam)
    # không làm hỏng câu không có biệt dược VN
    assert normalize_drug_query("fluoride varnish efficacy") == "fluoride varnish efficacy"


def test_resolve_drug_uses_vn_brand_from_query_vi_fallback(tmp_path):
    calls = []

    def responder(base, path, params):
        calls.append((base, path, params))
        if base == RXNAV and path == "/approximateTerm.json":
            if "acetaminophen" in params.get("term", "").lower():
                return json.dumps({"approximateGroup": {"candidate": [{"name": "acetaminophen", "rxcui": "161"}]}})
            return json.dumps({})
        if base == RXNAV and path == "/rxcui/161/related.json":
            return json.dumps({
                "relatedGroup": {"conceptGroup": [{"conceptProperties": [{"name": "acetaminophen", "rxcui": "161"}]}]}
            })
        return json.dumps({})

    t2 = _mock_tool2(tmp_path, responder)
    drug, rxcui = t2.resolve_drug("painkiller pregnancy safety", query_vi="Bầu dùng Hapacol có an toàn không?")
    assert drug == "acetaminophen" and rxcui == "161"


def test_openfda_filters_unapproved_and_prefers_oral_approved_label(tmp_path):
    labels = [
        {
            "id": "homeo-1",
            "openfda": {"generic_name": ["IBUPROFEN"], "route": ["ORAL"], "application_number": []},
            "adverse_reactions": ["Homeopathic unapproved label."],
        },
        {
            "id": "topical-1",
            "openfda": {
                "generic_name": ["IBUPROFEN"], "substance_name": ["IBUPROFEN", "MENTHOL"],
                "route": ["TOPICAL"], "application_number": ["M013"],
            },
            "adverse_reactions": ["Skin irritation."],
        },
        {
            "set_id": "fda-oral-ok",
            "effective_time": "20250101",
            "openfda": {
                "generic_name": ["IBUPROFEN"], "substance_name": ["IBUPROFEN"],
                "route": ["ORAL"], "product_type": ["HUMAN PRESCRIPTION DRUG"],
                "application_number": ["ANDA074123"],
            },
            "adverse_reactions": ["Gastrointestinal bleeding risk and nausea."],
        },
    ]

    def responder(base, path, params):
        if base == OPENFDA:
            return json.dumps({"results": labels})
        return None

    t2 = _mock_tool2(tmp_path, responder)
    hits = t2.label("ibuprofen", Tool2.label_sections("ibuprofen side effects"), "ibuprofen side effects")
    assert len(hits) == 1
    assert hits[0]["id"] == "openfda-fda-oral-ok#adverse_reactions"
    assert hits[0]["meta"]["approval"] == "approved"
    assert "Gastrointestinal" in hits[0]["text"]


def test_dailymed_rejects_veterinary_and_unapproved_and_extracts_loinc(tmp_path):
    vet_xml = """<document xmlns="urn:hl7-org:v3"><code code="50578-4"/>
        <approval><code displayName="NDA012345"/></approval></document>"""
    unapproved_xml = """<document xmlns="urn:hl7-org:v3"><code code="34391-3"/>
        <approval><code displayName="unapproved homeopathic"/></approval></document>"""
    valid_xml = """<document xmlns="urn:hl7-org:v3"><code code="34391-3"/>
        <approval><code displayName="ANDA099999"/></approval>
        <section><code code="34070-3"/><text>Contraindicated in patients with severe penicillin allergy.</text></section>
    </document>"""

    def responder(base, path, params):
        if base == DAILYMED and path == "/spls.json":
            return json.dumps({"data": [
                {"setid": "vet1", "title": "AMOXICILLIN ORAL TABLET"},
                {"setid": "unap1", "title": "AMOXICILLIN ORAL CAPSULE"},
                {"setid": "ok1", "title": "AMOXICILLIN ORAL CAPSULE [ACME]"},
            ]})
        if path == "/spls/vet1.xml":
            return vet_xml
        if path == "/spls/unap1.xml":
            return unapproved_xml
        if path == "/spls/ok1.xml":
            return valid_xml
        return None

    t2 = _mock_tool2(tmp_path, responder)
    hits = t2.dailymed("amoxicillin", Tool2.label_sections("amoxicillin contraindications"), "amoxicillin contraindications")
    assert len(hits) == 1
    assert hits[0]["id"] == "dailymed-ok1#contraindications"
    assert "penicillin allergy" in hits[0]["text"]


def test_pubmed_and_europepmc_filter_bad_pub_types_and_dedup_pmid(tmp_path):
    long_abs = " ".join(["Clinical randomized evidence shows chlorhexidine reduces gingival bleeding significantly."] * 5)
    efetch_xml = f"""<PubmedArticleSet>
      <PubmedArticle>
        <MedlineCitation><PMID>111</PMID><Article>
          <ArticleTitle>Retracted Trial</ArticleTitle>
          <Abstract><AbstractText>{long_abs}</AbstractText></Abstract>
          <PublicationTypeList><PublicationType>Retracted Publication</PublicationType></PublicationTypeList>
        </Article></MedlineCitation>
      </PubmedArticle>
      <PubmedArticle>
        <MedlineCitation><PMID>222</PMID><Article>
          <ArticleTitle>Good Systematic Review</ArticleTitle>
          <Journal><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
          <Abstract><AbstractText>{long_abs}</AbstractText></Abstract>
          <PublicationTypeList><PublicationType>Systematic Review</PublicationType></PublicationTypeList>
        </Article></MedlineCitation>
      </PubmedArticle>
    </PubmedArticleSet>"""

    def responder(base, path, params):
        if base == EUTILS and path == "/esearch.fcgi":
            return json.dumps({"esearchresult": {"idlist": ["111", "222"]}})
        if base == EUTILS and path == "/efetch.fcgi":
            return efetch_xml
        if base == EUROPEPMC:
            return json.dumps({"resultList": {"result": [
                {"source": "PPR", "id": "p1", "title": "Preprint", "abstractText": long_abs, "pubTypeList": {"pubType": ["Preprint"]}},
                {"source": "MED", "pmid": "222", "title": "Same PMID", "abstractText": long_abs, "pubYear": "2024",
                 "pubTypeList": {"pubType": ["Systematic Review"]}},
                {"source": "MED", "pmid": "333", "title": "Another Study", "abstractText": long_abs, "pubYear": "2023",
                 "pubTypeList": {"pubType": ["Journal Article"]}},
            ]}})
        return None

    t2 = _mock_tool2(tmp_path, responder)
    pm = t2.pubmed("chlorhexidine gingivitis efficacy", 3)
    assert [h["id"] for h in pm] == ["pubmed-222"]
    assert pm[0]["meta"]["year"] == 2024

    ep = t2.europepmc("chlorhexidine gingivitis efficacy", 3)
    assert [h["id"] for h in ep] == ["pubmed-222", "pubmed-333"]


def test_fetch_fallback_and_retry_skips_used_sources(tmp_path):
    long_abs = " ".join(["Evidence on amoxicillin dental abscess treatment outcomes and safety profile."] * 5)

    def responder(base, path, params):
        if base == RXNAV and path == "/approximateTerm.json":
            return json.dumps({"approximateGroup": {"candidate": [{"name": "amoxicillin", "rxcui": "723"}]}})
        if base == RXNAV and path == "/rxcui/723/related.json":
            return json.dumps({"relatedGroup": {"conceptGroup": [{"conceptProperties": [{"name": "amoxicillin", "rxcui": "723"}]}]}})
        if base == OPENFDA:
            raise RuntimeError("simulated openFDA timeout")
        if base == DAILYMED and path == "/spls.json":
            return json.dumps({"data": [{"setid": "dm1", "title": "AMOXICILLIN ORAL"}]})
        if base == DAILYMED and path == "/spls/dm1.xml":
            return """<document xmlns="urn:hl7-org:v3"><code code="34391-3"/>
                <approval><code displayName="NDA050001"/></approval>
                <section><code code="34084-4"/><text>Common adverse reactions include diarrhea and rash.</text></section>
            </document>"""
        if base == MPLUS_CONNECT:
            return json.dumps({"feed": {"entry": [{
                "title": {"_value": "Amoxicillin oral"},
                "summary": {"_value": "<p>Amoxicillin treats bacterial infections.</p>"},
                "link": [{"href": "https://medlineplus.gov/druginfo/meds/a685001.html"}],
            }]}})
        if base == EUTILS and path == "/esearch.fcgi":
            return json.dumps({"esearchresult": {"idlist": ["555"]}})
        if base == EUTILS and path == "/efetch.fcgi":
            return f"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>555</PMID><Article>
                <ArticleTitle>Amoxicillin Safety</ArticleTitle>
                <Abstract><AbstractText>{long_abs}</AbstractText></Abstract>
                <PublicationTypeList><PublicationType>Review</PublicationType></PublicationTypeList>
            </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""
        return None

    t2 = _mock_tool2(tmp_path, responder)
    r1 = t2.fetch("amoxicillin side effects", "in_kb")
    assert "openfda" in r1["errors"]
    assert r1["sources"] == ["dailymed"]

    # Retry truyền used={"dailymed"} -> bỏ qua dailymed, chuyển sang nguồn kế tiếp (medlineplus_connect / pubmed)
    r2 = t2.fetch("amoxicillin side effects", "in_kb", used=set(r1["sources"]))
    assert "dailymed" not in r2["tried"]
    assert any(s in r2["sources"] for s in ("medlineplus_connect", "pubmed"))


def test_medlineplus_relaxes_query_and_strips_html(tmp_path):
    seen_terms = []

    def responder(base, path, params):
        if base == MEDLINEPLUS:
            seen_terms.append(params["term"])
            if params["term"] == "dry socket":
                return """<nlmSearchResult><list><document url="https://medlineplus.gov/drysocket.html">
                    <content name="title">Dry Socket</content>
                    <content name="FullSummary">&lt;p&gt;Dry socket occurs after extraction.&lt;/p&gt;&lt;li&gt;Severe pain&lt;/li&gt;</content>
                </document></list></nlmSearchResult>"""
            return "<nlmSearchResult><list/></nlmSearchResult>"
        return None

    t2 = _mock_tool2(tmp_path, responder)
    hits = t2.medlineplus("dry socket after wisdom tooth extraction")
    assert len(hits) == 1
    assert hits[0]["text"].startswith("Dry Socket\n")
    assert "Severe pain" in hits[0]["text"] and "<p>" not in hits[0]["text"]
    assert "dry socket" in seen_terms


def test_extract_relevant_window_keeps_title_and_late_matching_paragraph():
    title = "AMOXICILLIN (ORAL) — Warnings and precautions"
    intro = "General pharmacology background paragraph. " * 35  # > 1,400 chars
    middle = "Another unrelated manufacturing note about storage temperature. " * 25
    target = "Pregnancy trimester safety: amoxicillin crosses the placenta and breastfeeding infants should be monitored for diarrhea."
    closing = "Final administrative boilerplate text. " * 15
    full = f"{title}\n{intro}\n{middle}\n{target}\n{closing}"

    window = extract_relevant_window(full, "amoxicillin pregnancy breastfeeding safety", max_chars=600)
    assert len(window) <= 600
    assert window.startswith(title + "\n")
    assert "Pregnancy trimester safety" in window
    assert "breastfeeding" in window
