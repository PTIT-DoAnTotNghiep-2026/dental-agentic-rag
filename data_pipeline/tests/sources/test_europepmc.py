"""Crawler Europe PMC: đọc kết quả tìm kiếm, toàn văn JATS, bộ lọc của nhóm, và run() với API giả (--max đếm bài mới, lượt
bài mới nhất, loại bài lạc đề / bị rút lại, --fresh, cache và bổ sung toàn văn)."""
import re
from argparse import Namespace
from datetime import date
from types import SimpleNamespace

import pytest

from dental_data.sources import europepmc as source
from dental_data.sources.base import CrawlError
from dental_data.sources.europepmc import quality, query, relevance
from dental_data.storage import read_jsonl

# ---------- kết quả tìm kiếm ----------

HIT = {
    "id": "123", "source": "MED", "pmid": "123", "pmcid": "PMC9", "doi": "10.1/x",
    "title": "Halitosis: a <i>review</i>",
    "abstractText": "<h4>Background</h4>Bad breath is common.<h4>Conclusions</h4>Treat the tongue.",
    "license": "cc by", "isOpenAccess": "Y", "citedByCount": 5, "pubYear": "2020",
    "meshHeadingList": {"meshHeading": [{"descriptorName": "Halitosis"}]},
    "keywordList": {"keyword": ["VSC"]},
    "journalInfo": {"journal": {"title": "J Dent"}},
    "pubTypeList": {"pubType": ["review"]},
}


def test_to_record():
    r = source.to_record(HIT, ["hoi-mieng"], 'TITLE_ABS:"halitosis"')
    assert r["id"] == "epmc-MED-123" and r["title"] == "Halitosis: a review"
    assert r["topics"] == ["hoi-mieng"] and r["query"] == 'TITLE_ABS:"halitosis"'
    assert [s["heading"] for s in r["sections"]] == ["Halitosis: a review", "Abstract > Background",
                                                     "Abstract > Conclusions"]
    assert r["mesh_terms"] == ["Halitosis"] and r["is_open_access"] and r["license"] == "cc by"


def test_title_escaped_twice():
    r = source.to_record({**HIT, "title": "&lt;i&gt;Helicobacter pylori&lt;/i&gt; and halitosis"}, ["x"], "q")
    assert r["title"] == "Helicobacter pylori and halitosis"


def test_abstract_without_headings_and_lead_text():
    assert source.abstract_sections({"abstractText": "Plain <b>abstract</b>."}) == [
        {"heading": "Abstract", "level": 2, "text": "Plain abstract."}]
    secs = source.abstract_sections({"abstractText": "Lead sentence.<h4>Results</h4>Fewer caries."})
    assert [(s["heading"], s["text"]) for s in secs] == [("Abstract", "Lead sentence."),
                                                         ("Abstract > Results", "Fewer caries.")]


# ---------- toàn văn JATS ----------

JATS = b"""<article><body>
<p>Loose intro.</p>
<sec><title>Introduction</title><p>Halitosis affects many.</p>
  <sec><title>Causes</title><p>Tongue coating.</p><list><list-item><p>VSC</p></list-item></list><p>After list.</p></sec>
</sec>
<sec><title>References</title><p>[1] Smith</p></sec>
<sec><title>Conflict of interest</title><p>None.</p></sec>
<sec sec-type="supplementary-material"><title>Appendix S1</title><p>Data.</p></sec>
</body></article>"""


def table(secs):
    return [(s["heading"], s["level"], s["text"]) for s in secs]


def test_jats_keeps_order_and_skips_admin_sections():
    assert table(source.jats_sections(JATS)) == [
        ("Body", 2, "Loose intro."),
        ("Introduction", 2, "Halitosis affects many."),
        ("Introduction > Causes", 3, "Tongue coating.\n- VSC\nAfter list."),
    ]


def test_jats_drops_citations_tables_figures_keeps_boxes():
    xml = b"""<article><body><sec><title>Treatment <italic>options</italic></title>
<p>Fluoride works [<xref ref-type="bibr" rid="b1">1</xref>, <xref ref-type="bibr" rid="b2">2</xref>].</p>
<p>Sealants help<sup><xref ref-type="bibr" rid="b3">3</xref>&#8211;<xref ref-type="bibr" rid="b5">5</xref></sup> children
(<xref ref-type="bibr" rid="b6">Smith 2019</xref>; see <xref ref-type="fig" rid="f1">Figure 1</xref>). Area 10 mm<sup>2</sup>.</p>
<fig id="f1"><caption><p>Figure caption.</p></caption></fig>
<table-wrap><caption><p>Outcomes.</p></caption><table><tr><td>42</td></tr></table></table-wrap>
<boxed-text><caption><title>Key points</title></caption><p>Brush twice daily.</p></boxed-text>
</sec></body></article>"""
    assert table(source.jats_sections(xml)) == [(
        "Treatment options", 2,
        "Fluoride works.\nSealants help children (see Figure 1). Area 10 mm2.\n[Bảng] Outcomes.\nKey points\n"
        "Brush twice daily.")]


def test_jats_drops_runs_of_citation_separators():
    xml = b"""<article><body><p>Seven trials (<xref ref-type="bibr" rid="a">A 2001</xref>; <xref ref-type="bibr"
rid="b">B 2002</xref>; <xref ref-type="bibr" rid="c">C 2003</xref>; Table 1) and more [<xref ref-type="bibr"
rid="d">4</xref>, <xref ref-type="bibr" rid="e">5</xref>; see Fig. 2].</p></body></article>"""
    assert source.jats_sections(xml)[0]["text"] == "Seven trials (Table 1) and more [see Fig. 2]."


def test_jats_without_body():
    assert source.jats_sections(b"<article><front/></article>") == []


# ---------- bộ lọc ----------

def test_build_filter():
    f = query.build_filter(["review", "systematic-review"], 2010, 2026)
    assert f == ('(PUB_TYPE:"review" OR PUB_TYPE:"systematic-review") AND HAS_ABSTRACT:y AND LANG:eng AND '
                 '(PUB_YEAR:[2010 TO 2026]) NOT PUB_TYPE:"retracted publication"')
    assert query.full_query("A OR B", f) == f"(A OR B) AND ({f})" and query.full_query("A", "") == "A"
    with pytest.raises(ValueError, match="Systematic Review"):
        query.build_filter(["Systematic Review"], 2010, 2026)
    with pytest.raises(ValueError, match="year_from"):
        query.build_filter(["review"], 2026, 2010)


def test_build_filter_by_title_for_recent_pass():
    f = query.build_filter(["systematic-review", "practice-guideline"], 2010, 2026, by_title=True)
    assert f.startswith('(PUB_TYPE:"systematic-review" OR PUB_TYPE:"practice-guideline" OR TITLE:"systematic review" OR '
                        'TITLE:"guideline") AND')


# ---------- kiểm tra đúng nhóm, sàng lọc chất lượng ----------

CARIES = SimpleNamespace(id="sau-rang", pattern=re.compile(r"\b(?:caries|tooth decay)\b", re.I))


def rec(title="Fluoride review", abstract="", mesh=(), keywords=(), year="2015", cited_by=50):
    return {"title": title, "sections": [{"heading": title, "level": 1, "text": ""},
                                         {"heading": "Abstract", "level": 2, "text": abstract}],
            "mesh_terms": list(mesh), "keywords": list(keywords), "year": year, "cited_by": cited_by}


def test_relevance_needs_title_or_enough_abstract_hits():
    assert relevance.evidence(CARIES, rec("Dental caries in children"), 3)[0]
    assert relevance.evidence(CARIES, rec(abstract="Caries. Caries risk. Root caries."), 3)[0]
    assert not relevance.evidence(CARIES, rec(abstract="Caries. Caries risk."), 3)[0]
    # MeSH / từ khóa tác giả không còn là bằng chứng
    ok, why = relevance.evidence(CARIES, rec(abstract="Sugar raises caries risk.", mesh=["Dental Caries"],
                                             keywords=["caries"]), 3)
    assert not ok and "abstract 1 từ khóa" in why
    assert relevance.evidence(CARIES, rec(), 0)[0]  # min_hits = 0: không kiểm tra


def test_quality_screen():
    excl = quality.compile_patterns(["in vitro", "rats?", "virulence"])
    today = date(2026, 10, 14)
    a = {"pubTypeList": {"pubType": ["Review"]}, "title": "x"}
    assert quality.screen(a, rec(), excl, 3, today) is None
    assert quality.screen({**a, "title": "Retracted: x"}, rec(), excl, 3, today) == "đã bị rút lại"
    assert quality.screen(a, rec(mesh=["Animals", "Rats"]), excl, 3, today) == "nghiên cứu trên động vật"
    assert quality.screen(a, rec(mesh=["Animals", "Humans"]), excl, 3, today) is None
    assert quality.screen(a, rec("An In Vitro study of fluoride"), excl, 3, today) == "tiêu đề loại trừ ('In Vitro')"
    assert quality.screen(a, rec("Virulence of S. mutans"), excl, 3, today).startswith("tiêu đề loại trừ")
    assert quality.screen(a, rec("Fluoride in vitrogenic"), excl, 3, today) is None  # có ranh giới từ
    assert quality.screen(a, rec(year="2018", cited_by=2), excl, 3, today) == "ít trích dẫn (2 < 3, năm 2018)"
    assert quality.screen(a, rec(year="2024", cited_by=0), excl, 3, today) is None  # bài mới chưa kịp được trích dẫn
    assert quality.screen(a, rec(year="2018", cited_by=0), None, 0, today) is None  # min_citations = 0: không xét


def test_is_retracted():
    assert query.is_retracted({"pubTypeList": {"pubType": ["Review", "Retracted Publication"]}, "title": "X"})
    assert query.is_retracted({"title": "RETRACTED: Caries in children"})
    assert not query.is_retracted({"pubTypeList": {"pubType": ["Review"]}, "title": "Caries"})


def test_queries_and_filter_from_config(by_id):
    e_buot = by_id["e-buot"]
    assert source.plan_queries(e_buot, None) == e_buot.config("europepmc")["queries"]
    assert source.plan_queries(e_buot, ['TITLE_ABS:"x"']) == ['TITLE_ABS:"x"']
    assert "PUB_TYPE:\"randomized-controlled-trial\"" in source.topic_filter(e_buot)
    assert "PUB_YEAR:[2000 TO 2026]" in source.topic_filter(e_buot)
    assert "PUB_YEAR:[2010 TO 2026]" in source.topic_filter(by_id["sau-rang"])  # mặc định trong OPTIONS


# ---------- run() với API giả ----------

TOC = b"<article><body><sec><title>Intro</title><p>Full text about papers.</p></sec></body></article>"


class FakeAPI:
    """RESULTS / RECENT: truy vấn -> id bài theo thứ hạng trích dẫn / ngày xuất bản. Bài trong OA là Open Access (cc by),
    bài trong OFF có tiêu đề lạc đề, bài trong RETRACTED đã bị rút lại, bài trong NO_XML không có toàn văn."""
    RESULTS: dict = {}
    RECENT: dict = {}
    OA: set = set()
    OFF: set = set()
    RETRACTED: set = set()
    NO_XML: set = set()
    calls: list = []
    fulltext_calls = 0

    def __init__(self, delay):
        pass

    def search(self, q, sort=""):
        FakeAPI.calls.append((q, sort))
        base = q[1:q.index(") AND (")] if ") AND (" in q else q
        ids = (FakeAPI.RECENT if sort == source.RECENT_SORT else FakeAPI.RESULTS).get(base, [])
        yield {"_hitCount": len(ids)}
        for i in ids:
            oa = i in FakeAPI.OA
            yield {"id": str(i), "source": "MED", "title": f"{'Other' if i in FakeAPI.OFF else 'Paper'} {i}",
                   "abstractText": "x", "isOpenAccess": "Y" if oa else "N", "pmcid": f"PMC{i}" if oa else "",
                   "license": "cc by" if oa else "",
                   "pubTypeList": {"pubType": ["Retracted Publication"] if i in FakeAPI.RETRACTED else ["Review"]}}

    def fulltext(self, pmcid):
        FakeAPI.fulltext_calls += 1
        return None if int(pmcid[3:]) in FakeAPI.NO_XML else TOC


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "EuropePMC", FakeAPI)
    monkeypatch.setattr(source, "topic_source_path", lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    for k, v in {"RESULTS": {"A": [1, 2, 3, 4, 5], "B": [2, 6]}, "RECENT": {}, "OA": set(), "OFF": set(),
                 "RETRACTED": set(), "NO_XML": set(), "calls": [], "fulltext_calls": 0}.items():
        monkeypatch.setattr(FakeAPI, k, v)
    return tmp_path / "t1" / "europepmc.jsonl"


def run(topic, max_n=0, filter="", fresh=False, fulltext=False, query=None, recent=None):
    args = Namespace(query=query, filter=filter, max=max_n, recent=recent, fulltext=fulltext,
                     licenses=source.DEFAULT_LICENSES, sort="CITED desc", delay=0, fresh=fresh)
    return source.run(args, topic)


def topic(tid, q, **opts):
    cfg = {"queries": [q], "recent": 0, **opts}
    return SimpleNamespace(id=tid, config=lambda name: cfg if name == "europepmc" else {},
                           pattern=re.compile(r"\bpapers?\b", re.I))


T1 = topic("t1", "A")
T2 = topic("t2", "B", pub_types=["systematic-review"])


def ids(path):
    return [r["id"] for r in read_jsonl(path)]


def test_rerun_fetches_next_new_articles(out, capsys):
    run(T1, max_n=2)
    assert ids(out) == ["epmc-MED-1", "epmc-MED-2"]
    run(T1, max_n=2)
    assert ids(out) == [f"epmc-MED-{i}" for i in (1, 2, 3, 4)]
    assert "+2 bài mới (bỏ qua 2 đã có, loại 0)" in capsys.readouterr().out
    run(T1, max_n=2)
    assert ids(out) == [f"epmc-MED-{i}" for i in (1, 2, 3, 4, 5)]
    assert "hết kết quả" in capsys.readouterr().out
    run(T1, max_n=2)
    assert len(ids(out)) == 5  # không ghi trùng


def test_max_zero_takes_all_without_recent_pass(out):
    run(T1, max_n=0, recent=10)
    assert len(ids(out)) == 5 and [c[1] for c in FakeAPI.calls] == ["CITED desc"]


def test_recent_pass_adds_newest_articles(out):
    FakeAPI.RECENT = {"A": [9, 8, 1]}
    run(T1, max_n=2, recent=2)
    assert ids(out) == ["epmc-MED-1", "epmc-MED-2", "epmc-MED-9", "epmc-MED-8"]
    assert [r["ranking"] for r in read_jsonl(out)] == ["CITED desc"] * 2 + [source.RECENT_SORT] * 2


def test_recent_from_config(out):
    FakeAPI.RECENT = {"A": [9]}
    run(topic("t1", "A", recent=1), max_n=1, filter=None)
    assert ids(out) == ["epmc-MED-1", "epmc-MED-9"]
    (main, _), (newest, sort) = FakeAPI.calls
    assert sort == source.RECENT_SORT and 'PUB_TYPE:"review"' in main and 'PUB_TYPE:"review"' not in newest
    assert 'PUB_TYPE:"meta-analysis"' in newest and 'TITLE:"systematic review"' in newest


def test_filter_from_topic_options_and_override(out):
    run(T2, filter=None)
    q, _ = FakeAPI.calls[0]
    assert q.startswith('(B) AND ((PUB_TYPE:"systematic-review") AND HAS_ABSTRACT:y')
    assert "PUB_YEAR:[2010 TO 2026]" in q and q.endswith('NOT PUB_TYPE:"retracted publication")')
    assert {r["filter"] for r in read_jsonl(out.parent.parent / "t2" / "europepmc.jsonl")} == {q[len("(B) AND ("):-1]}
    run(T1, filter="F_X")
    assert FakeAPI.calls[-1][0] == "(A) AND (F_X)"


def test_bad_option_is_reported(out):
    with pytest.raises(CrawlError, match=r"\[t3\].*year_from"):
        run(topic("t3", "A", year_from=2030), filter=None)


def test_off_topic_and_retracted_skipped_not_counted(out, capsys):
    FakeAPI.OFF, FakeAPI.RETRACTED = {1}, {2}
    run(T1, max_n=2)
    assert ids(out) == ["epmc-MED-3", "epmc-MED-4"]
    log = capsys.readouterr().out
    assert "[skip] lạc đề" in log and "Other 1" in log and "[skip] đã bị rút lại: Paper 2" in log
    assert "+2 bài mới (bỏ qua 0 đã có, loại 2)" in log and "loại 2 bài: lạc đề 1, đã bị rút lại 1" in log
    run(topic("t1", "A", min_hits=0), max_n=0)  # min_hits = 0: không kiểm tra lạc đề
    assert "epmc-MED-1" in ids(out) and "epmc-MED-2" not in ids(out)


def test_exclude_title_from_config(out, capsys):
    run(topic("t1", "A", exclude_title=["paper [13]"]), max_n=2)
    assert ids(out) == ["epmc-MED-2", "epmc-MED-4"]
    assert "tiêu đề loại trừ ('Paper 1')" in capsys.readouterr().out
    with pytest.raises(CrawlError, match="exclude_title"):
        run(topic("t9", "A", exclude_title=["(unclosed"]))


def test_same_article_in_two_topics_saved_in_both(out):
    run(T1)
    run(T2)
    t2 = out.parent.parent / "t2" / "europepmc.jsonl"
    assert "epmc-MED-2" in ids(out) and "epmc-MED-2" in ids(t2)
    assert {r["id"]: r["topics"] for r in read_jsonl(t2)} == {"epmc-MED-2": ["t2"], "epmc-MED-6": ["t2"]}


def test_custom_query_replaces_topic_queries(out):
    FakeAPI.RESULTS["Z"] = [9]
    run(T1, query=["Z"])
    assert ids(out) == ["epmc-MED-9"]


def test_fresh_rebuilds_topic_file(out):
    run(T1)
    assert len(ids(out)) == 5
    FakeAPI.RESULTS["A"] = [1, 2]  # bộ lọc chặt hơn: truy vấn A chỉ còn 2 bài
    run(T1, fresh=True)
    assert ids(out) == ["epmc-MED-1", "epmc-MED-2"]
    assert not out.with_name(out.name + ".new").exists()


def test_fresh_keeps_old_file_if_interrupted(out, monkeypatch):
    run(T1)
    monkeypatch.setattr(source, "make_doc", lambda **kw: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        run(T1, fresh=True)
    assert len(ids(out)) == 5


def test_fulltext_reused_from_raw_cache(out):
    FakeAPI.OA = {1}
    run(T1, fulltext=True)
    assert FakeAPI.fulltext_calls == 1
    run(T1, fulltext=True, fresh=True)
    assert FakeAPI.fulltext_calls == 1  # lần dựng lại đọc toàn văn từ data/raw, không tải lại
    doc = read_jsonl(out)[0]
    assert doc["has_fulltext"] and doc["sections"][-1]["text"] == "Full text about papers."
    assert "## Intro" in doc["full_text"]


def test_fulltext_from_config_option(out):
    FakeAPI.OA = {1}
    run(topic("t1", "A", fulltext=True))
    assert read_jsonl(out)[0]["has_fulltext"]


def test_fulltext_backfilled_for_existing_articles(out, capsys):
    FakeAPI.OA, FakeAPI.NO_XML = {1, 2}, {2}
    run(T1)  # chưa bật toàn văn
    assert not any(r["has_fulltext"] for r in read_jsonl(out))
    run(T1, fulltext=True)
    assert "bổ sung toàn văn cho 2 bài đã có" in capsys.readouterr().out
    docs = {r["id"]: r for r in read_jsonl(out)}
    assert docs["epmc-MED-1"]["has_fulltext"] and "Full text about papers." in docs["epmc-MED-1"]["full_text"]
    assert not docs["epmc-MED-2"]["has_fulltext"] and docs["epmc-MED-2"]["fulltext_tried"]
    assert len(docs) == 5 and FakeAPI.fulltext_calls == 2
    run(T1, fulltext=True)
    assert FakeAPI.fulltext_calls == 2  # bài không có toàn văn không bị hỏi lại


def test_missing_fulltext_not_requested_again_by_other_topic(out):
    FakeAPI.OA, FakeAPI.NO_XML = {2}, {2}
    run(T1, fulltext=True)
    run(T2, fulltext=True)
    assert FakeAPI.fulltext_calls == 1


def test_clean_text_drops_author_email_lines():
    text = "Treatment improved outcomes.\nXiu-Xin Liu, Email: Xiuxin.liu@va.gov.\nContact the clinic, Email us for details."
    assert source.clean_text(text) == "Treatment improved outcomes.\nContact the clinic, Email us for details."


def test_clean_text_splits_glued_abstract_sections():
    text = ("Evidence for plaque was inconsistent.Low- to very low-certainty evidence for gingivitis.\n"
            "A systematic review and meta-analysisMethods The search covered 12 months.Data extraction followed.")
    assert source.clean_text(text) == (
        "Evidence for plaque was inconsistent. Low- to very low-certainty evidence for gingivitis.\n"
        "A systematic review and meta-analysis Methods The search covered 12 months. Data extraction followed.")


def test_clean_text_keeps_abbreviations_names_and_urls():
    text = ("S. mutans was listed in www.homd.org. PubMed and McDonald were searched, e.g. Streptococcus. "
            "Registered at http://www.ClinicalTrials.gov, contact Ryan.Quock@uth.edu.")
    assert source.clean_text(text) == text


def test_clean_text_drops_publisher_boilerplate():
    text = "\n".join([
        "Fluoride varnish reduced caries.",
        "The content published in Cureus is the result of clinical experience and/or research by independent "
        "individuals or organizations. Cureus is not responsible for the scientific accuracy.",
        "Generative AI statement",
        "The author(s) declared that generative AI was not used in the creation of this manuscript.",
        "Any alternative text (alt text) provided alongside figures in this article has been generated by Frontiers.",
        "Publisher's note",
        "All claims expressed in this article are solely those of the authors and do not necessarily represent those "
        "of their affiliated organizations.",
        "Orcid",
        "Anil V Ankola https://orcid.org/0000-0001-7776-5763",
        "Sealants prevent occlusal caries.",
    ])
    assert source.clean_text(text) == "Fluoride varnish reduced caries.\nSealants prevent occlusal caries."


@pytest.mark.parametrize("heading", [
    "Authors’ contributions", "AUTHORS' CONTRIBUTION", "Availability of data and materials", "Code Availability",
    "Consent for publication", "Disclosure statement", "AI Disclosure Statement", "Trial registration",
    "Publisher’s note", "Generative AI statement", "ORCID", "Financial support and sponsorship", "Contributors",
    "Authorship disclosure",
])
def test_admin_headings_skipped(heading):
    assert source.PROCESS_SKIP_HEADINGS.search(heading.lower())


@pytest.mark.parametrize("heading", [
    "Authors' conclusions", "Fluoride bioavailability", "Disclosure of HIV status to dentists", "Results",
])
def test_content_headings_kept(heading):
    assert not source.PROCESS_SKIP_HEADINGS.search(heading.lower())


@pytest.mark.parametrize("heading, is_method", [
    ("Data collection and analysis", True), ("Selection of studies", True), ("METHODS AND MATERIALS", True),
    ("2.1. Study design", True), ("Statistical analyses", True), ("Types of participants", True),
    ("6. Method of the review (data collection and analysis)", True), ("Method and design", True),
    ("Restorative materials", False), ("Results", False), ("Study design considerations for caries trials", False),
])
def test_method_headings(heading, is_method):
    assert bool(source.PROCESS_METHOD_HEADINGS.match(heading.lower())) == is_method
