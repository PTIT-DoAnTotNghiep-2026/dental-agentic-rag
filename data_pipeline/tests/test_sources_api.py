import xml.etree.ElementTree as ET

import pytest

from dental_data.sources import europepmc, medlineplus


MPLUS_XML = """<health-topics><health-topic id="266" title="Gum Disease" url="https://medlineplus.gov/gumdisease.html"
 language="English" meta-desc="Gum disease...">
<also-called>Periodontal disease</also-called>
<full-summary>&lt;p&gt;If you have gum disease, ...&lt;/p&gt;&lt;h3&gt;Treatment&lt;/h3&gt;&lt;ul&gt;&lt;li&gt;Scaling&lt;/li&gt;&lt;/ul&gt;</full-summary>
<group url="x" id="1">Mouth and Teeth</group>
<mesh-heading><descriptor id="D1">Periodontal Diseases</descriptor></mesh-heading>
</health-topic></health-topics>"""


def test_medlineplus_topic_record():
    t = ET.fromstring(MPLUS_XML).find("health-topic")
    r = medlineplus.topic_record(t, ["viem-loi", "viem-quanh-rang"], "2026-10-07")
    assert r["id"] == "medlineplus-266" and r["topics"] == ["viem-loi", "viem-quanh-rang"]
    assert [(s["heading"], s["text"]) for s in r["sections"]] == [
        ("Gum Disease", ""), ("Summary", "If you have gum disease,..."), ("Treatment", "- Scaling")]
    assert r["also_called"] == ["Periodontal disease"] and r["mesh_terms"] == ["Periodontal Diseases"]
    assert r["full_text"].startswith("## Summary")


EPMC_HIT = {
    "id": "123", "source": "MED", "pmid": "123", "pmcid": "PMC9", "doi": "10.1/x",
    "title": "Halitosis: a <i>review</i>",
    "abstractText": "<h4>Background</h4>Bad breath is common.<h4>Conclusions</h4>Treat the tongue.",
    "license": "cc by", "isOpenAccess": "Y", "citedByCount": 5, "pubYear": "2020",
    "meshHeadingList": {"meshHeading": [{"descriptorName": "Halitosis"}]},
    "keywordList": {"keyword": ["VSC"]},
    "journalInfo": {"journal": {"title": "J Dent"}},
    "pubTypeList": {"pubType": ["review"]},
}


def test_europepmc_to_record():
    r = europepmc.to_record(EPMC_HIT, ["hoi-mieng"], 'TITLE_ABS:"halitosis"')
    assert r["id"] == "epmc-MED-123" and r["title"] == "Halitosis: a review"
    assert r["topics"] == ["hoi-mieng"] and r["query"] == 'TITLE_ABS:"halitosis"'
    assert [s["heading"] for s in r["sections"]] == ["Halitosis: a review", "Abstract > Background",
                                                     "Abstract > Conclusions"]
    assert r["mesh_terms"] == ["Halitosis"] and r["is_open_access"] and r["license"] == "cc by"


def test_europepmc_abstract_without_headings():
    secs = europepmc.abstract_sections({"abstractText": "Plain <b>abstract</b>."})
    assert secs == [{"heading": "Abstract", "level": 2, "text": "Plain abstract."}]


JATS = b"""<article><body>
<p>Loose intro.</p>
<sec><title>Introduction</title><p>Halitosis affects many.</p>
  <sec><title>Causes</title><p>Tongue coating.</p><list><list-item><p>VSC</p></list-item></list></sec>
</sec>
<sec><title>References</title><p>[1] Smith</p></sec>
<sec><title>Conflict of interest</title><p>None.</p></sec>
</body></article>"""


def test_europepmc_jats_sections_skip_admin():
    secs = europepmc.jats_sections(JATS)
    assert [(s["heading"], s["level"], s["text"]) for s in secs] == [
        ("Body", 2, "Loose intro."),
        ("Introduction", 2, "Halitosis affects many."),
        ("Introduction > Causes", 3, "Tongue coating.\n- VSC"),
    ]


def test_europepmc_queries(by_id):
    e_buot = by_id["e-buot"]
    assert europepmc.plan_queries(e_buot, None) == e_buot.config("europepmc")["queries"]
    assert europepmc.plan_queries(e_buot, ['TITLE_ABS:"x"']) == ['TITLE_ABS:"x"']
