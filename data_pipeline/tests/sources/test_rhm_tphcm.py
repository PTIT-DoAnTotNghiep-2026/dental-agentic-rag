"""
Unit test cho crawler Bệnh viện Răng Hàm Mặt TP.HCM (dental_data/sources/rhm_tphcm.py). Chạy offline.
"""
from types import SimpleNamespace

from dental_data.sources import rhm_tphcm as source
from dental_data.storage import read_jsonl

SAMPLE_HTML = """<!DOCTYPE html>
<html>
<head><title>BỆNH VIỆN RĂNG HÀM MẶT TPHCM</title></head>
<body>
<!-- Breadcrumb trail -->
<div class="breadcrumbs">
  <div class="breadcrumb-trail">
    <ul class="trail-items">
      <li class="trail-item">Home</li>
      <li class="trail-item">Sức khỏe răng miệng</li>
      <li class="trail-item">Ê Buốt Răng Nên Uống Thuốc Gì?</li>
    </ul>
  </div>
</div>
<article class="single-post">
  <h1 class="entry-title">Ê Buốt Răng Nên Uống Thuốc Gì?</h1>
  <div class="entry-content">
    <p>Ê buốt răng là tình trạng răng miệng khá phổ biến và đa số ai cũng gặp phải một vài lần trong đời.</p>
    <h2>1. Ê buốt răng nên uống thuốc gì?</h2>
    <p>Theo các bác sĩ nha khoa, không có loại thuốc chữa ê buốt răng theo đường uống hiệu quả mà cần điều trị tại chỗ.</p>
    <h2>2. Một số cách làm hết ê buốt răng</h2>
    <h3>Trà xanh – mẹo chữa ê buốt răng đơn giản nhất</h3>
    <p>Trà xanh giàu chất chống oxy hóa giúp làm dịu cảm giác ê buốt.</p>
    <ul>
      <li>Dùng kem đánh răng chống ê buốt</li>
      <li>Khám nha khoa định kỳ</li>
    </ul>
    <h2>Bài viết khác</h2>
    <p>Nội dung bài viết khác không cần lấy.</p>
    <div class="share-box">Chia sẻ qua Facebook</div>
  </div>
</article>
<footer>Bản quyền BV Răng Hàm Mặt TP.HCM</footer>
</body>
</html>"""


def test_parse():
    r = source.parse(SAMPLE_HTML)
    assert r["title"] == "Ê Buốt Răng Nên Uống Thuốc Gì?"
    headings = [s["heading"] for s in r["sections"]]
    assert "Ê Buốt Răng Nên Uống Thuốc Gì?" in headings
    assert "1. Ê buốt răng nên uống thuốc gì?" in headings
    assert "Trà xanh – mẹo chữa ê buốt răng đơn giản nhất" in headings
    assert r["breadcrumbs"] == ["Home", "Sức khỏe răng miệng", "Ê Buốt Răng Nên Uống Thuốc Gì?"]


def test_parse_skip_headings():
    r = source.parse(SAMPLE_HTML, skip_headings=["Bài viết khác"])
    headings = [s["heading"] for s in r["sections"]]
    assert "Bài viết khác" not in headings


def test_clean_text():
    raw = (
        "Ê buốt răng cần được chăm sóc đúng cách.\n"
        "Chia sẻ: Facebook\n"
        "Hotline: 1900 1234\n"
        "Đặt lịch khám ngay để được tư vấn\n"
        "Liên hệ với chúng tôi qua hotline 0941007676 nhé.\n"
        "- Dùng kem đánh răng chứa flour https://example.com/item.\n"
        "TS. BS. NGUYỄN QUANG TÂM\n"
    )
    cleaned = source.clean_text(raw)
    assert "Ê buốt răng cần được chăm sóc đúng cách." in cleaned
    assert "- Dùng kem đánh răng chứa flour" in cleaned
    assert "https://example.com/item" not in cleaned
    assert "TS. BS. NGUYỄN QUANG TÂM" not in cleaned
    assert "Chia sẻ: Facebook" not in cleaned
    assert "Hotline" not in cleaned
    assert "Đặt lịch khám" not in cleaned
    assert "0941007676" not in cleaned


def test_clean_text_rejoins_split_diacritics():
    assert source.clean_text("*An toàn cho ng ườ i b ệ nh, t ầ m so á t c ẩ n th ậ n!") == \
        "*An toàn cho người bệnh, tầm soát cẩn thận!"
    assert source.clean_text("Bổ sung vitamin D ở trẻ em.") == "Bổ sung vitamin D ở trẻ em."


def test_page_helpers():
    assert source.page_url("suc-khoe-rang-mieng/e-buot") == "https://bvranghammat.com/suc-khoe-rang-mieng/e-buot/"
    assert source.page_id("suc-khoe-rang-mieng/e-buot") == "rhm-tphcm-e-buot"


def test_crawl_offline(tmp_path, monkeypatch):
    class FakeFetcher:
        def __init__(self, base, delay, ignore_missing_robots=True):
            pass

        def cached(self, url, path, refresh=False):
            return SAMPLE_HTML

    monkeypatch.setattr(source, "WebFetcher", FakeFetcher)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    cfg = {"pages": ["suc-khoe-rang-mieng/e-buot"], "skip_headings": ["Bài viết khác"]}
    topic = SimpleNamespace(id="e-buot", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=True)

    out = source.run(args, topic)
    assert out.exists()

    docs = read_jsonl(out)
    assert len(docs) == 1
    d = docs[0]
    assert (d["id"], d["source"], d["topics"]) == ("rhm-tphcm-e-buot", "rhm-tphcm", ["e-buot"])
    assert d["url"] == "https://bvranghammat.com/suc-khoe-rang-mieng/e-buot/"
    assert d["title"] == "Ê Buốt Răng Nên Uống Thuốc Gì?"
    assert d["breadcrumbs"] == ["Home", "Sức khỏe răng miệng", "Ê Buốt Răng Nên Uống Thuốc Gì?"]
