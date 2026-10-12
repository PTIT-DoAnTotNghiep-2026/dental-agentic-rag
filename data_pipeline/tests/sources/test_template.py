"""
TEST MẪU cho nguồn mới. Chép file này thành tests/sources/test_<tên_nguồn>.py, đổi `_template` thành tên module mới và
thay HTML bên dưới bằng một đoạn HTML thật của trang (mở trang, Ctrl+U, chép phần nội dung bài). Test không gọi mạng.
"""
from types import SimpleNamespace

from dental_data.sources import _template as source
from dental_data.storage import read_jsonl

HTML = """<html><body>
<nav>Menu</nav>
<article>
  <h1>Hôi miệng là gì?</h1>
  <p>Hôi miệng là tình trạng hơi thở có mùi khó chịu.</p>
  <h2>Nguyên nhân</h2>
  <ul><li>Mảng bám trên lưỡi</li><li>Khô miệng</li></ul>
  <h2>Bài viết liên quan</h2>
  <p>Sâu răng ở trẻ em</p>
  <script>quangCao()</script>
</article>
<footer>Bản quyền</footer>
</body></html>"""


def test_parse():
    r = source.parse(HTML)
    assert r["title"] == "Hôi miệng là gì?"
    assert [(s["heading"], s["level"], s["text"]) for s in r["sections"]] == [
        ("Hôi miệng là gì?", 1, "Hôi miệng là tình trạng hơi thở có mùi khó chịu."),
        ("Nguyên nhân", 2, "- Mảng bám trên lưỡi\n- Khô miệng"),
        ("Bài viết liên quan", 2, "Sâu răng ở trẻ em"),
    ]


def test_parse_skip_headings():
    """Tùy chọn của nhóm: bỏ mục theo tiêu đề."""
    r = source.parse(HTML, skip_headings=["bài viết liên quan"])
    assert [s["heading"] for s in r["sections"]] == ["Hôi miệng là gì?", "Nguyên nhân"]


def test_clean_text():
    assert source.clean_text("Hôi miệng do vi khuẩn.\nChia sẻ: Facebook") == "Hôi miệng do vi khuẩn."


class FakeWeb:
    """Thay WebFetcher: trả HTML mẫu thay vì tải trang."""

    def __init__(self, *a, **kw):
        pass

    def cached(self, url, path, refresh=False):
        return HTML


def test_run_writes_topic_file(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "WebFetcher", FakeWeb)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    cfg = {"pages": ["bai/hoi-mieng"], "skip_headings": ["Bài viết liên quan"]}
    topic = SimpleNamespace(id="hoi-mieng", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=False)
    docs = read_jsonl(source.run(args, topic))
    assert len(docs) == 1
    d = docs[0]
    assert (d["id"], d["source"], d["topics"]) == ("template-bai-hoi-mieng", "template", ["hoi-mieng"])
    assert d["url"] == "https://example.com/bai/hoi-mieng"
    assert [s["heading"] for s in d["sections"]] == ["Hôi miệng là gì?", "Nguyên nhân"]
