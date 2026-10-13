"""
Unit test cho crawler Bệnh viện Răng Hàm Mặt TW (dental_data/sources/ranghammat.py). Chạy offline.
"""
from types import SimpleNamespace

from dental_data.sources import ranghammat as source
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
        "Hình 1: Triệu chứng viêm nướu\n"
        "Để đặt lịch khám xin vui lòng liên hệ hotline\n"
        "Bài viết được tư vấn chuyên môn bởi Bác sĩ\n"
        "Mọi thông tin trong bài viết chỉ mang tính chất tham khảo."
    )
    assert source.clean_text(raw) == "Viêm nha chu gây hôi miệng."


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
    cfg = {"pages": ["benh-viem-quanh-rang"], "skip_headings": ["Bài viết khác"]}
    topic = SimpleNamespace(id="viem-quanh-rang", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=True)
    out_path = source.run(args, topic)
    docs = read_jsonl(out_path)
    assert len(docs) == 1
    d = docs[0]
    assert (d["id"], d["source"], d["topics"]) == ("ranghammat-benh-viem-quanh-rang", "ranghammat", ["viem-quanh-rang"])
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
