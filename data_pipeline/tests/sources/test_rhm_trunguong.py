"""
Unit test cho crawler Bệnh viện Răng Hàm Mặt TW Hà Nội (dental_data/sources/rhm_trunguong.py). Chạy offline.
"""
from types import SimpleNamespace

from dental_data.sources import rhm_trunguong as source
from dental_data.storage import read_jsonl

SAMPLE_HTML = """<!DOCTYPE html>
<html>
<head><title>BỆNH VIỆN RĂNG HÀM MẶT TRUNG ƯƠNG</title></head>
<body>
<!-- Bắt đầu trang BV RHM TW -->
<header class="top-header">Menu</header>
<div class="breadcrumb"><span>Trang chủ</span> » <span>Tin tức</span></div>
<div class="wrapper">
  <!-- Bắt đầu nội dung bài -->
  <div class="detail-news">
    <h1>Bệnh viêm quanh răng (nha chu): Những điều cần biết</h1>
    <span class="clock"><i class="fa fa-clock-o"></i>24/09/2021</span>
    <p>Viêm nha chu là một bệnh viêm nhiễm mãn tính dẫn tới sự phá hủy tổ chức nâng đỡ răng.</p>
    <p><b>Nguyên nhân của bệnh nha chu là gì?</b></p>
    <p>Nguyên nhân gây bệnh chủ yếu do vi khuẩn tích tụ trên mảng bám răng.</p>
    <h2>Triệu chứng hay gặp</h2>
    <ul>
      <li>Hơi thở hôi</li>
      <li>Lợi sưng nề, dễ chảy máu</li>
      <li>Ê buốt răng</li>
    </ul>
    <h2>Bài viết khác</h2>
    <p>Thông tin bài viết khác không cần lấy.</p>
    <div class="copy-right share">Chia sẻ Facebook</div>
  </div>
</div>
<footer>Bản quyền</footer>
</body>
</html>"""


def test_parse():
    r = source.parse(SAMPLE_HTML)
    assert r["title"] == "Bệnh viêm quanh răng (nha chu): Những điều cần biết"
    headings = [s["heading"] for s in r["sections"]]
    assert "Bệnh viêm quanh răng (nha chu): Những điều cần biết" in headings
    assert "Nguyên nhân của bệnh nha chu là gì?" in headings
    assert "Triệu chứng hay gặp" in headings
    assert r["breadcrumbs"] == ["Trang chủ", "Tin tức"]


def test_parse_skip_headings():
    r = source.parse(SAMPLE_HTML, skip_headings=["Bài viết khác"])
    headings = [s["heading"] for s in r["sections"]]
    assert "Bài viết khác" not in headings


def test_clean_text():
    raw = (
        "Viêm nha chu gây hôi miệng.\n"
        "Chia sẻ: Facebook\n"
        "Ảnh: Bệnh viện cung cấp\n"
        "Hotline: 024 3826 9722\n"
        "Để đặt lịch khám vui lòng liên hệ\n"
        "Đến Bệnh viện Răng hàm Mặt Trung ương để được điều trị.\n"
        "- Đánh răng ngày 2 lần.\n"
    )
    cleaned = source.clean_text(raw)
    assert "Viêm nha chu gây hôi miệng." in cleaned
    assert "- Đánh răng ngày 2 lần." in cleaned
    assert "Chia sẻ: Facebook" not in cleaned
    assert "Hotline" not in cleaned
    assert "Để đặt lịch" not in cleaned
    assert "Đến Bệnh viện" not in cleaned


def test_page_helpers():
    assert source.page_url("benh-viem-quanh-rang") == "https://ranghammat.org.vn/benh-viem-quanh-rang"
    assert source.page_id("benh-viem-quanh-rang") == "rhm-trunguong-benh-viem-quanh-rang"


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
    cfg = {"pages": ["benh-viem-quanh-rang"], "skip_headings": ["Bài viết khác"]}
    topic = SimpleNamespace(id="viem-quanh-rang", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=True)
    out_path = source.run(args, topic)
    docs = read_jsonl(out_path)
    assert len(docs) == 1
    d = docs[0]
    assert (d["id"], d["source"], d["topics"]) == ("rhm-trunguong-benh-viem-quanh-rang", "rhm-trunguong", ["viem-quanh-rang"])
    assert d["url"] == "https://ranghammat.org.vn/benh-viem-quanh-rang"
    assert "Bệnh viêm quanh răng (nha chu): Những điều cần biết" in d["title"]
    assert d["breadcrumbs"] == ["Trang chủ", "Tin tức"]


def test_blocked_patterns():
    assert source.BLOCKED_PATTERNS.search("thu-cam-on-cua-benh-nhan-a")
    assert source.BLOCKED_PATTERNS.search("goc-tri-an-benh-nhan")
    assert source.BLOCKED_PATTERNS.search("bai-bao-suckhoedoisong-viet-ve-rang")
    assert source.BLOCKED_PATTERNS.search("ky-niem-30-nam-thanh-lap")
    assert source.BLOCKED_PATTERNS.search("soi-noi-tran-bong-da-giao-huu")
    assert not source.BLOCKED_PATTERNS.search("sau-rang-la-gi-cach-dieu-tri")
    assert not source.BLOCKED_PATTERNS.search("bao-ton-rang-trong-dieu-tri-nha-khoa")
