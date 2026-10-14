"""Crawler NIDCR: lọc nhiễu và giữ cấu trúc ngay khi crawl, chạy offline trên HTML rút gọn từ trang thật."""
from types import SimpleNamespace

from bs4 import BeautifulSoup

from dental_data.sources import nidcr as source
from dental_data.sources.nidcr.blocks import block_lines, list_item_lines, table_lines
from dental_data.storage import read_jsonl

NOISY_HTML = """<html><body><article id="content">
  <h1>Periodontal (Gum) Disease</h1>
  <h2 id="overview">Overview</h2>
  <figure><iframe src="v"></iframe><figcaption>Information on NIDCR's related research.</figcaption></figure>
  <p>Gum disease is an infection.<a href="#ref1"><sup>1</sup></a><sup>,</sup><a href="#ref2"><sup>2</sup></a>
     Smoking is a risk factor.<br/><br/>Diabetes is another. Read more about diabetes here.</p>
  <a class="back-to-top" href="#top">Back to top</a>
  <h2>Ask the Expert</h2><p>Dr. X answers questions. <a href="/x">Read the interview here</a>.</p>
  <h2>Symptoms</h2>
  <table><tr><th>Area</th><th>Symptoms</th></tr><tr><td>Teeth</td><td>Loose teeth<br/>Pain while chewing</td></tr></table>
  <h2>Helpful Tips</h2>
  <ul><li>Use fluoride. You can get it by:<ul><li>Toothpaste</li><li>Tap water</li></ul></li></ul>
  <p><span class="semibold heading">Flossing tips:</span></p>
  <figure><img alt="a"/><figcaption>Wrap the floss around the middle finger of each hand.</figcaption></figure>
  <figure><img alt="b"/><figcaption>White Spots</figcaption></figure>
  <p>Fact sheet for caregivers on flossing.</p>
  <div class="c-publication"><p>Older Adults and Oral Health. Download PDF</p></div>
  <h2>How can we help?</h2>
  <p><strong>Use fluoride</strong></p><p>Fluoride reverses early decay.</p>
  <h3>References</h3><ol><li>Smith J. Floss. 2020.</li></ol>
</article></body></html>"""


def test_parse_cleans_noise():
    """Số trích dẫn, video, ấn phẩm, mục Ask the Expert / References (cả ở h3), câu mời đọc bị bỏ; <br><br> tách đoạn;
    ô bảng nhiều dòng nối bằng "; "; danh sách lồng giữ cấp "+"; chú thích ảnh từng bước được giữ; tiêu đề cha rỗng giữ
    cho đường dẫn heading."""
    r = source.parse(NOISY_HTML, "u")
    assert [(s["heading"], s["level"], s["text"]) for s in r["sections"]] == [
        ("Periodontal (Gum) Disease", 1, ""),
        ("Overview", 2, "Gum disease is an infection. Smoking is a risk factor.\nDiabetes is another."),
        ("Symptoms", 2, "Area | Symptoms\nTeeth | Loose teeth; Pain while chewing"),
        ("Helpful Tips", 2, "- Use fluoride. You can get it by:\n+ Toothpaste\n+ Tap water"),
        ("Flossing tips", 3, "- Wrap the floss around the middle finger of each hand."),
        ("How can we help?", 2, ""),
        ("Use fluoride", 3, "Fluoride reverses early decay."),
    ]


def test_blocks():
    p = BeautifulSoup("<p>First part.<br/><br/>Second <b>part</b> .</p>", "lxml").p
    assert block_lines(p) == ["First part.", "Second part."]
    li = BeautifulSoup("<ul><li>Get fluoride by:<ul><li>Toothpaste</li><li>Tap water</li></ul></li></ul>", "lxml").li
    assert list_item_lines(li) == ["- Get fluoride by:", "+ Toothpaste", "+ Tap water"]
    assert len(li.find_all("li")) == 2  # cây HTML gốc không bị sửa
    tbl = BeautifulSoup("<table><tr><td>Gums</td><td>Red.<br/>Bleed easily.</td></tr></table>", "lxml").table
    assert table_lines(tbl) == ["Gums | Red. Bleed easily."]


class FakeWeb:
    def __init__(self, *a, **kw):
        pass

    def cached(self, url, path, refresh=False):
        return "<html><body><article id='content'><h1>For Children</h1><p>See topics.</p></article></body></html>"


def test_run_skips_near_empty_page(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(source, "WebFetcher", FakeWeb)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr(source, "sitemap_paths", lambda web: {"for-children"})
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    topic = SimpleNamespace(id="sau-rang", config=lambda name: {"pages": ["for-children"]})
    path = source.run(SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=False), topic)
    assert read_jsonl(path) == [] and "bỏ qua for-children" in capsys.readouterr().out
