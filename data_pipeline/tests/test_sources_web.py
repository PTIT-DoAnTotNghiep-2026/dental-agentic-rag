from types import SimpleNamespace

import pytest

from dental_data.sources import msd, nidcr, qd3108
from dental_data.sources.base import CrawlError, config_list, save_docs
from dental_data.storage import read_jsonl

MSD_HTML = """<html><head><title>Sâu răng - MSD</title>
<meta name="description" content="Sâu răng là..."></head><body>
<nav>Menu</nav>
<div id="mainContainer">
  <h1>Sâu răng</h1>
  <p>Sâu răng là sự phá hủy cấu trúc răng .</p>
  <h2>Triệu chứng</h2>
  <ul><li>Đau khi ăn đồ ngọt</li><li>Ê buốt <p>khi uống lạnh</p></li></ul>
  <h3></h3>
  <table><tr><th>Loại</th><th>Vị trí</th></tr><tr><td>Hố rãnh</td><td>Mặt nhai</td></tr></table>
  <div class="Topic_footer__x"><p>Bản quyền © Merck</p></div>
</div></body></html>"""


def test_msd_parse_article():
    r = msd.parse_article(MSD_HTML, "https://www.msdmanuals.com/vi/x")
    assert r["title"] == "Sâu răng"
    assert r["meta_description"] == "Sâu răng là..."
    heads = [s["heading"] for s in r["sections"]]
    assert heads == ["Sâu răng", "Triệu chứng"]
    assert r["sections"][0]["text"] == "Sâu răng là sự phá hủy cấu trúc răng."
    body = r["sections"][1]["text"]
    assert "- Đau khi ăn đồ ngọt" in body and "- Ê buốt khi uống lạnh" in body
    assert "Loại | Vị trí\nHố rãnh | Mặt nhai" in body
    assert "Merck" not in body


def test_msd_ids_and_urls():
    slug = "các-bệnh-nha-khoa-thường-gặp/sâu-răng"
    assert msd.article_id(slug) == "msd-sau-rang"
    assert msd.article_url(slug).startswith("https://www.msdmanuals.com/vi/professional/r%E1%BB%91i")


NIDCR_HTML = """<html><body><header>Site</header>
<main><aside>Publications</aside>
<article id="content">
  <h1>Tooth Decay</h1>
  <p>Tooth decay is damage to a tooth.</p>
  <h2>Symptoms</h2><p>Pain.</p><h3>In children</h3><p>White spots.</p>
  <h2>Related Publications</h2><p>Brochure A</p><h3>More</h3><p>Brochure B</p>
  <h2>Treatment</h2><ul><li>Fluoride</li></ul>
</article></main></body></html>"""


def test_nidcr_parse_skips_related_sections():
    r = nidcr.parse(NIDCR_HTML, "https://www.nidcr.nih.gov/health-info/tooth-decay")
    assert r["title"] == "Tooth Decay"
    assert [(s["heading"], s["text"]) for s in r["sections"]] == [
        ("Tooth Decay", "Tooth decay is damage to a tooth."), ("Symptoms", "Pain."), ("In children", "White spots."),
        ("Treatment", "- Fluoride")]
    assert nidcr.page_id("tooth-decay/more-info/tooth-decay-process") == "nidcr-tooth-decay-more-info-tooth-decay-process"


QD_HTML = """<html><body><article>
<h2>MỤC LỤC</h2><p>1. Răng khôn</p>
<h2>9. BỆNH SÂU RĂNG</h2>
<p><strong>I. ĐỊNH NGHĨA</strong></p><p>Sâu răng là bệnh nhiễm khuẩn.</p>
<p><strong>III. CHẨN ĐOÁN</strong></p>
<p>1. Chẩn đoán xác định</p>
<p>1.1. Lâm sàng</p><ul><li>Ê buốt khi ăn ngọt</li></ul>
<p>Ngày viết: 01/01/2024</p>
<h2>10. TỔN THƯƠNG MÔ CỨNG CỦA RĂNG KHÔNG DO SÂU</h2>
<p><strong>I. ĐỊNH NGHĨA</strong></p><p>Mòn răng.</p>
</article></body></html>"""


def test_qd3108_parse_heading_paths():
    docs = qd3108.parse(QD_HTML)
    assert [d["num"] for d in docs] == [9, 10]
    d = docs[0]
    assert d["title"] == "9. BỆNH SÂU RĂNG"
    assert [(s["heading"], s["level"], s["text"]) for s in d["sections"]] == [
        ("Bệnh sâu răng", 1, ""),
        ("I. ĐỊNH NGHĨA", 2, "Sâu răng là bệnh nhiễm khuẩn."),
        ("III. CHẨN ĐOÁN > 1. Chẩn đoán xác định > 1.1. Lâm sàng", 4, "- Ê buốt khi ăn ngọt"),
    ]


def _doc(i, topics=("sau-rang",)):
    return {"id": f"d{i}", "source": "x", "url": "u", "title": "t", "lang": "vi", "license": "l",
            "topics": list(topics), "sections": [{"heading": "t", "level": 1, "text": "a"}]}


def test_save_docs_writes_topic_folder(tmp_path, monkeypatch):
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    topic = SimpleNamespace(id="sau-rang")
    save_docs(topic, "x", [_doc(1), _doc(2)])
    save_docs(topic, "x", [_doc(3)])  # ghi lại toàn bộ theo cấu hình hiện tại
    assert [r["id"] for r in read_jsonl(tmp_path / "sau-rang" / "x.jsonl")] == ["d3"]
    assert (tmp_path / "sau-rang" / "x.csv").exists()


class FakeWeb:
    def __init__(self, *a, **kw):
        pass

    def cached(self, url, path, refresh=False):
        return MSD_HTML


def test_msd_run_one_topic(tmp_path, monkeypatch):
    monkeypatch.setattr(msd, "WebFetcher", FakeWeb)
    monkeypatch.setattr(msd, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    topic = SimpleNamespace(id="hoi-mieng", config=lambda name: {"articles": ["a/b"]} if name == "msd" else {})
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=False)
    path = msd.run(args, topic)
    docs = read_jsonl(path)
    assert path == tmp_path / "hoi-mieng" / "msd.jsonl"
    assert [(d["id"], d["topics"]) for d in docs] == [("msd-b", ["hoi-mieng"])]


def test_config_list_rejects_string():
    """`articles = "a/b"` thay vì `["a/b"]` không được lặp qua từng ký tự (mỗi ký tự một request)."""
    topic = SimpleNamespace(id="hoi-mieng", config=lambda name: {"articles": "a/b"})
    with pytest.raises(CrawlError, match=r"msd.toml \[hoi-mieng\]: articles"):
        config_list(topic, "msd", "articles")
    ok = SimpleNamespace(id="hoi-mieng", config=lambda name: {})
    assert config_list(ok, "msd", "articles") == []


def test_msd_run_rejects_string_config(tmp_path, monkeypatch):
    calls = []

    class CountingWeb(FakeWeb):
        def cached(self, url, path, refresh=False):
            calls.append(url)
            return MSD_HTML

    monkeypatch.setattr(msd, "WebFetcher", CountingWeb)
    monkeypatch.setattr(msd, "raw_dir", lambda name: tmp_path / "raw")
    topic = SimpleNamespace(id="hoi-mieng", config=lambda name: {"articles": "a/b"})
    with pytest.raises(CrawlError):
        msd.run(SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=False), topic)
    assert calls == []
