"""
Unit test cho crawler Bệnh viện Răng Hàm Mặt Đà Nẵng (dental_data/sources/benhvienranghammatdn.py). Chạy offline.
"""
from types import SimpleNamespace

from dental_data.sources import benhvienranghammatdn as source
from dental_data.storage import read_jsonl

SAMPLE_HTML = """<!DOCTYPE html>
<html>
<head><title>Bệnh viện Răng Hàm Mặt Đà Nẵng</title></head>
<body>
<header>Menu bệnh viện</header>
<div class="sidebar">Danh mục bên lề</div>
<div class="entry-content">
  <h1>Thời điểm vàng để bảo vệ răng miệng khỏi sâu răng</h1>
  <p>Chăm sóc răng đúng cách là chìa khóa bảo vệ nụ cười khỏe đẹp.</p>
  <h2>Cách phòng ngừa sâu răng hiệu quả</h2>
  <p>Nên duy trì thói quen làm sạch kẽ răng và súc miệng.</p>
  <ul>
    <li>Chải răng sau mỗi bữa ăn</li>
    <li>Sử dụng chỉ tơ nha khoa</li>
  </ul>
  <h2>Bài viết liên quan</h2>
  <p>Xem thêm các bài viết cùng chuyên mục.</p>
  <div class="social-share">Chia sẻ Zalo, Facebook</div>
</div>
<footer>Bản quyền BV RHM Đà Nẵng</footer>
</body>
</html>"""


def test_parse():
    r = source.parse(SAMPLE_HTML)
    assert r["title"] == "Thời điểm vàng để bảo vệ răng miệng khỏi sâu răng"
    headings = [s["heading"] for s in r["sections"]]
    assert "Thời điểm vàng để bảo vệ răng miệng khỏi sâu răng" in headings
    assert "Cách phòng ngừa sâu răng hiệu quả" in headings
    full_text = " ".join(s["text"] for s in r["sections"])
    assert "Danh mục bên lề" not in full_text
    assert "Chia sẻ Zalo" not in full_text


def test_parse_skip_headings():
    r = source.parse(SAMPLE_HTML, skip_headings=["Bài viết liên quan"])
    headings = [s["heading"] for s in r["sections"]]
    assert "Bài viết liên quan" not in headings


def test_clean_text():
    raw = (
        "Chải răng ít nhất 2 lần một ngày.\n"
        "Xem thêm: Hướng dẫn chăm sóc răng miệng sau sinh\n"
        "Mọi thông tin chi tiết xin liên hệ bệnh viện.\n"
        "Súc miệng nước muối ấm hàng ngày."
    )
    cleaned = source.clean_text(raw)
    assert "Chải răng ít nhất 2 lần một ngày." in cleaned
    assert "Súc miệng nước muối ấm hàng ngày." in cleaned
    assert "Xem thêm:" not in cleaned
    assert "Mọi thông tin chi tiết xin liên hệ" not in cleaned


def test_page_helpers():
    assert source.page_url("/khac-phuc-chay-mau-chan-rang/") == "https://benhvienranghammatdn.vn/khac-phuc-chay-mau-chan-rang/"
    assert source.page_url("https://benhvienranghammatdn.vn/khac-phuc-chay-mau-chan-rang/") == "https://benhvienranghammatdn.vn/khac-phuc-chay-mau-chan-rang/"
    assert source.page_id("/khac-phuc-chay-mau-chan-rang/") == "benhvienranghammatdn-khac-phuc-chay-mau-chan-rang"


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
    cfg = {"pages": ["/khac-phuc-chay-mau-chan-rang/"], "skip_headings": ["Bài viết liên quan"]}
    topic = SimpleNamespace(id="viem-loi", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=True)
    out_path = source.run(args, topic)
    docs = read_jsonl(out_path)
    assert len(docs) == 1
    d = docs[0]
    assert (d["id"], d["source"], d["topics"]) == ("benhvienranghammatdn-khac-phuc-chay-mau-chan-rang", "benhvienranghammatdn", ["viem-loi"])
    assert d["url"] == "https://benhvienranghammatdn.vn/khac-phuc-chay-mau-chan-rang/"
    assert d["title"] == "Thời điểm vàng để bảo vệ răng miệng khỏi sâu răng"