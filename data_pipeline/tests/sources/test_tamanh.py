"""
Unit test cho crawler Bệnh viện Đa khoa Tâm Anh (dental_data/sources/tamanh.py). Chạy offline.
"""
from types import SimpleNamespace

from dental_data.sources import tamanh as source
from dental_data.storage import read_jsonl

SAMPLE_HTML = """<!DOCTYPE html>
<html>
<head><title>Sâu răng - Bệnh viện Tâm Anh</title></head>
<body>
<nav class="navbar-form">Menu</nav>
<div class="div_breadcrumb"><p>Trang chủ > Sâu răng</p></div>
<div class="box_detail_post">
  <h1 class="cl_seoyc">Sâu răng: Dấu hiệu, nguyên nhân và điều trị</h1>
  <div class="detail_post_cgia">Bác sĩ tư vấn</div>
  <div id="ftwp-postcontent">
    <div id="ftwp-container-outer"><nav>Mục lục</nav></div>
    <p>Sâu răng là bệnh lý răng miệng phổ biến nhất thế giới.</p>
    <h2>Dấu hiệu sâu răng</h2>
    <p>Xuất hiện các đốm trắng hoặc đen trên bề mặt răng.</p>
    <h2>Phương pháp điều trị</h2>
    <ul>
      <li>Trám răng</li>
      <li>Điều trị tủy</li>
    </ul>
    <h2>Bài viết liên quan</h2>
    <p>Nội dung liên quan</p>
    <div class="content_insert"><p>HỆ THỐNG BỆNH VIỆN ĐA KHOA TÂM ANH</p></div>
  </div>
</div>
<footer>Bản quyền</footer>
</body>
</html>"""


def test_parse():
    r = source.parse(SAMPLE_HTML)
    assert r["title"] == "Sâu răng: Dấu hiệu, nguyên nhân và điều trị"
    headings = [s["heading"] for s in r["sections"]]
    assert "Sâu răng: Dấu hiệu, nguyên nhân và điều trị" in headings
    assert "Dấu hiệu sâu răng" in headings
    assert "Phương pháp điều trị" in headings


def test_parse_skip_headings():
    r = source.parse(SAMPLE_HTML, skip_headings=["Bài viết liên quan"])
    headings = [s["heading"] for s in r["sections"]]
    assert "Bài viết liên quan" not in headings


def test_clean_text():
    raw = "Trám răng để ngăn ngừa sâu răng.\nChia sẻ: Facebook\nHotline: 024 3872 3872"
    assert source.clean_text(raw) == "Trám răng để ngăn ngừa sâu răng."


class FakeWeb:
    def __init__(self, *a, **kw):
        pass

    def cached(self, url, path, refresh=False):
        return SAMPLE_HTML


def test_run_writes_topic_file(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "WebFetcher", FakeWeb)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    cfg = {"pages": ["sau-rang"], "skip_headings": ["Bài viết liên quan"]}
    topic = SimpleNamespace(id="sau-rang", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=False)
    out_path = source.run(args, topic)
    docs = read_jsonl(out_path)
    assert len(docs) == 1
    d = docs[0]
    assert (d["id"], d["source"], d["topics"]) == ("tamanh-sau-rang", "tamanh", ["sau-rang"])
    assert d["url"] == "https://tamanhhospital.vn/sau-rang/"
    assert "Sâu răng: Dấu hiệu, nguyên nhân và điều trị" in d["title"]
