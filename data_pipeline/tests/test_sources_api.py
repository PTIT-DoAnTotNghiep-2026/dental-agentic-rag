import xml.etree.ElementTree as ET

from dental_data.sources import medlineplus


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
