import pytest
from bs4 import BeautifulSoup

from dental_data.schema import make_doc
from dental_data.storage import append_jsonl, export_sections_csv, read_jsonl, write_jsonl
from dental_data.text import clean, html_text, join_sections, table_to_text


def test_clean_spacing_around_inline_tags():
    assert clean("  sâu răng , bệnh ( phổ biến )  \n nhất . ") == "sâu răng, bệnh (phổ biến) nhất."


def test_table_to_text_skips_empty_rows():
    tbl = BeautifulSoup("<table><tr><th>A</th><th>B</th></tr><tr><td></td><td></td></tr>"
                        "<tr><td>1</td><td>2</td></tr></table>", "lxml").table
    assert table_to_text(tbl) == "A | B\n1 | 2"


def test_html_text():
    assert html_text("<p>Dental <i>caries</i> is common.</p>") == "Dental caries is common."


def test_join_sections():
    secs = [{"heading": "T", "level": 1, "text": "intro"}, {"heading": "H", "level": 2, "text": "body"},
            {"heading": "E", "level": 2, "text": ""}]
    assert join_sections(secs) == "intro\n\n## H\nbody"


def test_read_jsonl_skips_broken(tmp_path):
    p = tmp_path / "x.jsonl"
    p.write_text('{"a": 1}\n{"a": 2\n{"a": 3}\n', encoding="utf-8")
    assert [r["a"] for r in read_jsonl(p)] == [1, 3]
    assert read_jsonl(tmp_path / "missing.jsonl") == []


def test_append_and_write_jsonl(tmp_path):
    p = tmp_path / "sub" / "x.jsonl"
    write_jsonl(p, [{"a": "ê"}])
    with append_jsonl(p) as write:
        write({"a": "buốt"})
    assert [r["a"] for r in read_jsonl(p)] == ["ê", "buốt"]


def _doc(**kw):
    base = dict(id="msd-sau-rang", source="msd", url="https://x", title="Sâu răng", lang="vi", license="L",
                topics=["sau-rang"], sections=[{"heading": "Sâu răng", "level": 1, "text": ""},
                                               {"heading": "Triệu chứng", "level": 2, "text": "Đau"}])
    base.update(kw)
    return make_doc(**base)


def test_make_doc_builds_full_text_and_keeps_extra():
    d = _doc(path="/vi/x")
    assert d["full_text"] == "## Triệu chứng\nĐau"
    assert d["fetched_at"] and d["path"] == "/vi/x" and "crawl_commit" in d
    assert list(d)[:8] == ["id", "source", "url", "title", "lang", "license", "topics", "sections"]


@pytest.mark.parametrize("field", ["id", "title", "topics"])
def test_make_doc_requires_fields(field):
    with pytest.raises(ValueError, match=field):
        _doc(**{field: [] if field == "topics" else ""})


def test_export_sections_csv(tmp_path):
    p = tmp_path / "msd.jsonl"
    write_jsonl(p, [_doc()])
    csv_text = export_sections_csv(p).read_text(encoding="utf-8-sig")
    assert csv_text.splitlines()[0] == "id,source,url,title,lang,license,topics,section,level,text"
    assert "sau-rang" in csv_text and "Triệu chứng" in csv_text
