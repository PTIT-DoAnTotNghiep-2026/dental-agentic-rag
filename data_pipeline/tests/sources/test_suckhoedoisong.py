"""
Unit test cho crawler Báo Sức khỏe & Đời sống (dental_data/sources/suckhoedoisong.py). Chạy offline.
"""
from types import SimpleNamespace

from dental_data.sources import suckhoedoisong as source
from dental_data.storage import read_jsonl

SAMPLE_HTML = """<!DOCTYPE html>
<html>
<head><title>Sức khỏe & Đời sống</title></head>
<body>
<header>Menu báo SKĐS</header>
<article class="detail-content">
  <h1>Phòng ngừa sâu răng đúng cách</h1>
  <div class="zone--adv">Quảng cáo chèn giữa bài</div>
  <div class="box-author">Tác giả: BS Nguyễn Văn A</div>
  <p>Sâu răng là tình trạng tổn thương các mô cứng của răng do vi khuẩn.</p>
  <h2>Nguyên nhân gây sâu răng</h2>
  <p>Nguyên nhân chủ yếu do mảng bám thức ăn không được làm sạch kịp thời.</p>
  <ul>
    <li>Ăn nhiều đồ ngọt</li>
    <li>Vệ sinh răng miệng kém</li>
  </ul>
  <h2>Bài viết liên quan</h2>
  <p>Nội dung giới thiệu bài đọc thêm không mang kiến thức bệnh.</p>
</article>
<footer>Bản quyền Bộ Y tế</footer>
</body>
</html>"""


def test_parse():
    r = source.parse(SAMPLE_HTML)
    assert r["title"] == "Phòng ngừa sâu răng đúng cách"
    headings = [s["heading"] for s in r["sections"]]
    assert "Phòng ngừa sâu răng đúng cách" in headings
    assert "Nguyên nhân gây sâu răng" in headings
    # Đảm bảo khối quảng cáo đã bị decompose
    full_text = " ".join(s["text"] for s in r["sections"])
    assert "Quảng cáo chèn giữa bài" not in full_text


def test_parse_skip_headings():
    r = source.parse(SAMPLE_HTML, skip_headings=["Bài viết liên quan"])
    headings = [s["heading"] for s in r["sections"]]
    assert "Bài viết liên quan" not in headings


def test_clean_text():
    raw = (
        "SKĐS - Sâu răng là bệnh lý phổ biến ở mọi lứa tuổi.\n"
        "Ảnh minh họa Pexels\n"
        "Xem thêm video đang được quan tâm:\n"
        "Cần đánh răng tối thiểu 2 lần mỗi ngày.\n"
        "Theo suckhoedoisong.vn"
    )
    cleaned = source.clean_text(raw)
    assert "Sâu răng là bệnh lý phổ biến ở mọi lứa tuổi." in cleaned
    assert "Cần đánh răng tối thiểu 2 lần mỗi ngày." in cleaned
    assert "SKĐS -" not in cleaned
    assert "Pexels" not in cleaned
    assert "Xem thêm video" not in cleaned
    assert "Theo suckhoedoisong.vn" not in cleaned


def test_clean_text_fixes_eth():
    assert source.clean_text("Ðặc biệt, hiện tượng này xảy ra ở độ tuổi 30 - 40.") == \
        "Đặc biệt, hiện tượng này xảy ra ở độ tuổi 30 - 40."


def test_is_pr_article():
    # Bài viết chứa từ khóa thương mại PR
    pr_sections = [{"heading": "Địa chỉ", "text": "Vui lòng liên hệ hotline: 19001234 và truy cập website: phongkham.vn"}]
    assert source.is_pr_article(pr_sections) is True

    # Bài viết kiến thức y khoa thuần túy
    normal_sections = [{"heading": "Triệu chứng", "text": "Răng bị ê buốt khi ăn thức ăn nóng hoặc lạnh."}]
    assert source.is_pr_article(normal_sections) is False


def test_page_helpers():
    assert source.page_url("/sau-rang-123.htm") == "https://suckhoedoisong.vn/sau-rang-123.htm"
    assert source.page_url("https://suckhoedoisong.vn/sau-rang-123.htm") == "https://suckhoedoisong.vn/sau-rang-123.htm"
    assert source.page_id("/sau-rang-nguyen-nhan-123.htm") == "suckhoedoisong-sau-rang-nguyen-nhan-123"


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
    cfg = {"pages": ["/sau-rang-123.htm"], "skip_headings": ["Bài viết liên quan"]}
    topic = SimpleNamespace(id="sau-rang", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=True)
    out_path = source.run(args, topic)
    docs = read_jsonl(out_path)
    assert len(docs) == 1
    d = docs[0]
    assert (d["id"], d["source"], d["topics"]) == ("suckhoedoisong-sau-rang-123", "suckhoedoisong", ["sau-rang"])
    assert d["url"] == "https://suckhoedoisong.vn/sau-rang-123.htm"
    assert d["title"] == "Phòng ngừa sâu răng đúng cách"