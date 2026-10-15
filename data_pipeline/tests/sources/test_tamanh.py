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
<!-- Bắt đầu trang -->
<nav class="navbar-form">Menu</nav>
<div class="div_breadcrumb"><ol class="breadcrumb"><li><a href="/">Trang chủ</a></li><li><span>Sâu răng</span></li></ol></div>
<div class="box_detail_post">
  <!-- Header bài viết -->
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
    assert r["breadcrumbs"] == ["Trang chủ", "Sâu răng"]


def test_parse_skip_headings():
    r = source.parse(SAMPLE_HTML, skip_headings=["Bài viết liên quan"])
    headings = [s["heading"] for s in r["sections"]]
    assert "Bài viết liên quan" not in headings


def test_clean_text():
    raw = (
        "Trám răng để ngăn ngừa sâu răng.\n"
        "Chia sẻ: Facebook\n"
        "Hotline: 024 3872 3872\n"
        "HỆ THỐNG BỆNH VIỆN ĐA KHOA TÂM ANH\n"
        "Hình 1: Men răng bị sâu\n"
        "Để đặt lịch hẹn thăm khám, quý khách vui lòng liên hệ\n"
        "Bài viết được tư vấn chuyên môn bởi BS\n"
        "Thông tin trong bài viết chỉ mang tính chất tham khảo."
    )
    assert source.clean_text(raw) == "Trám răng để ngăn ngừa sâu răng."


class FakeWeb:
    def __init__(self, *a, **kw):
        pass

    def cached(self, url, path, refresh=False):
        return SAMPLE_HTML


def test_clean_text_drops_booking_sentence_keeps_advice():
    raw = ("Nếu răng nhạy cảm kéo dài, hãy nhớ đặt lịch hẹn với nha sĩ. Để được chẩn đoán chính xác, bạn nên đặt lịch "
           "khám tại chuyên khoa Răng Hàm Mặt của Bệnh viện Đa khoa Tâm Anh.\n"
           "Hãy đặt lịch khám chuyên khoa Răng Hàm Mặt tại Tâm Anh để nhận phác đồ điều trị.")
    assert source.clean_text(raw) == "Nếu răng nhạy cảm kéo dài, hãy nhớ đặt lịch hẹn với nha sĩ."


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
    assert d["breadcrumbs"] == ["Trang chủ", "Sâu răng"]


def test_blocked_patterns():
    assert source.BLOCKED_PATTERNS.search("tin-tuyen-dung-bac-si-nha-khoa")
    assert source.BLOCKED_PATTERNS.search("job-dieu-duong")
    assert source.BLOCKED_PATTERNS.search("uu-dai-kham-rang-thang-10")
    assert source.BLOCKED_PATTERNS.search("voucher-giam-gia-nha-khoa")
    assert source.BLOCKED_PATTERNS.search("https://ivfta.com/kien-thuc")
    assert source.BLOCKED_PATTERNS.search("https://tamri.vn/nghien-cuu")
    assert not source.BLOCKED_PATTERNS.search("benh/sau-rang")
    assert not source.BLOCKED_PATTERNS.search("e-buot-rang")
