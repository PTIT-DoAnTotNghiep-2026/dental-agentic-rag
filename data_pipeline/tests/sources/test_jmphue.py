"""Crawler Tạp chí Y Dược học (ĐH Y Dược Huế): danh sách số, mục lục một số, trang bài; chọn bài theo regex tiêu đề và lọc
chất lượng. Chạy offline."""
import re
from types import SimpleNamespace

import pytest

from dental_data.sources import jmphue as source
from dental_data.sources.base import CrawlError
from dental_data.storage import read_jsonl

ARCHIVES = """<html><body>
<a href="issue.php?issue_name=Tập 9 (05)&year=2019">Tập 9 (05)</a>
<a href="issue.php?issue_name=No. 3&year=2013">No. 3</a>
<a href="issue.php?issue_name=Tập 9 (05)&year=2019">Tập 9 (05)</a>
<a href="archives.php">Lưu trữ</a>
</body></html>"""

ISSUE = """<html><body><h1 class="mb-4">Tập 9 (05)</h1>
<div class="row"><div class="col-10 mb-2">
  <h4 class="mb-2"><a href="article.php?idbb=Danh_gia_dieu_tri_nha_chu-20406&Nam=2019&id=1204">Đánh giá điều trị
  nha chu  </a></h4><p>Nguyễn Văn Minh</p>
</div></div>
<div class="row"><div class="col-10 mb-2">
  <h4 class="mb-2"><a href="article.php?idbb=Periodontitis_in_rats">Periodontitis in rats</a></h4>
</div></div>
<div class="row"><div class="col-10 mb-2">
  <h4 class="mb-2"><a href="article.php?idbb=0">Khảo sát sâu răng sữa</a></h4>
</div></div>
<div class="row"><div class="col-10 mb-2">
  <h4 class="mb-2"><a href="article.php?idbb=Viem_nha_chu_man_tinh-20500&Nam=2019&id=1204">Viêm nha chu mạn tính</a></h4>
</div></div>
</body></html>"""

ARTICLE = """<html><body><div class="container"><div class="row"><div class="col-lg-9">
<div class="d-flex flex-column text-left mb-3">
  <p class="section-title pr-5"><span class="pr-2">Tạp chí Y Dược học - Tập 9 (05) năm 2019</span></p>
  <h2 class="mb-3">Đánh giá ảnh hưởng của điều trị nha chu  </h2>
  <p class="mr-3"><i> Nguyễn Văn Minh, Tạ Anh Tuấn</i></p>
  <div class="d-flex">
    <p class="mr-3"><i class="fa fa-folder text-primary"></i> 2019 - Tập 9 (05), trang
      7 </p>
    <p class="mr-3">DOI: <a href='https://doi.org/10.34071/jmp.2019.5.1'>10.34071/jmp.2019.5.1</a></p>
  </div>
</div>
<div class="mb-5"><h2>Tóm tắt</h2>
  <p><strong>Đặt vấn đề:</strong> Viêm nha chu là bệnh phổ biến, liên quan hai chiều với đái tháo đường. {pad}</p>
  <p></p>
  <p><strong>Kết luận</strong>: Điều trị nha chu không phẫu thuật cải thiện viêm nha chu.</p>
</div>
<div class="mb-5"><h2 class="mb-4">Từ khoá</h2><div class="d-flex flex-wrap m-n1">
  <a href="#" class="btn">Đái tháo đường típ 2</a><a href="#" class="btn">viêm nha chu.</a><a href="#" class="btn"></a>
</div></div>
<div class="mb-5"><h2>Toàn văn</h2>
  <a href="/BBao/2020/5/PDF_2020m05d012_10_9_22.pdf" class="btn" title="Download Toàn văn">PDF</a></div>
</div></div></div></body></html>""".replace("{pad}", "Nghiên cứu can thiệp trên 50 bệnh nhân. " * 8)

# bài cũ: tóm tắt là chữ trần trong khối, không có <p>; bài tiếng Anh
OLD_ARTICLE = """<html><body><div class="col-lg-9">
<h2 class="mb-3">Periodontal status in rats</h2>
<div class="mb-5"><h2>Tóm tắt</h2>
  Background: periodontitis is common. Results: periodontitis was found in 40% of cases.
</div></div></body></html>"""


def test_parse_archives_unique_in_order():
    assert source.parse_archives(ARCHIVES) == ["issue.php?issue_name=Tập 9 (05)&year=2019",
                                               "issue.php?issue_name=No. 3&year=2013"]


def test_issue_cache_name_is_ascii_slug():
    assert source.issue_cache_name("issue.php?issue_name=Tập 9 (05)&year=2019") == "2019-tap-9-05"


def test_parse_issue_keys_titles_and_broken_links():
    r = source.parse_issue(ISSUE)
    assert r["label"] == "Tập 9 (05)"
    assert [(a["key"], a["title"]) for a in r["articles"]] == [
        ("20406", "Đánh giá điều trị nha chu"),
        ("periodontitis-in-rats", "Periodontitis in rats"),  # bài cũ không có số: slug
        ("20500", "Viêm nha chu mạn tính"),
    ]
    assert r["broken"] == ["Khảo sát sâu răng sữa"]  # link hỏng của site bị bỏ, không tải


def test_parse_article_abstract_keywords_and_metadata():
    r = source.parse_article(ARTICLE)
    assert r["title"] == "Đánh giá ảnh hưởng của điều trị nha chu"
    assert r["lang"] == "vi"
    lines = r["abstract"].split("\n")
    assert len(lines) == 2 and lines[0].startswith("Đặt vấn đề: Viêm nha chu") and lines[1].startswith("Kết luận:")
    assert r["keywords"] == ["Đái tháo đường típ 2", "viêm nha chu"]
    assert r["authors"] == ["Nguyễn Văn Minh", "Tạ Anh Tuấn"]
    assert (r["year"], r["volume"], r["issue"], r["first_page"], r["doi"]) == (2019, "9", "05", "7",
                                                                              "10.34071/jmp.2019.5.1")
    assert r["pdf_url"] == "https://jmp.huemed-univ.edu.vn/BBao/2020/5/PDF_2020m05d012_10_9_22.pdf"


def test_parse_old_article_plain_text_abstract_english():
    r = source.parse_article(OLD_ARTICLE)
    assert r["lang"] == "en"
    assert r["abstract"].startswith("Background: periodontitis is common.") and "Tóm tắt" not in r["abstract"]
    assert (r["pdf_url"], r["keywords"], r["year"]) == ("", [], None)


def test_parse_article_without_abstract_fails():
    with pytest.raises(ValueError):
        source.parse_article('<div class="col-lg-9"><h2 class="mb-3">X</h2></div>')


def test_bad_regex_is_reported():
    with pytest.raises(CrawlError, match="regex lỗi"):
        source.compile_patterns(["viêm (nha chu"], "config/sources/jmphue.toml [viem-quanh-rang]")


class FakeWeb:
    def __init__(self, *a, **kw):
        pass

    def get(self, url):
        return ARCHIVES

    def cached(self, url, path, refresh=False):
        if "issue.php" in url:
            return ISSUE
        return OLD_ARTICLE if "rats" in url else ARTICLE


KEYWORDS = re.compile(r"\b(?:viêm nha chu|periodontitis)\b", re.IGNORECASE)  # từ khóa của nhóm (config/topics)


def run_with(tmp_path, monkeypatch, cfg, pattern=KEYWORDS):
    monkeypatch.setattr(source, "WebFetcher", FakeWeb)
    monkeypatch.setattr(source, "_INDEX", None)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    topic = SimpleNamespace(id="viem-quanh-rang", config=lambda name: cfg, pattern=pattern)
    args = SimpleNamespace(delay=0, refresh=False, refresh_index=False, ignore_missing_robots=True, fulltext=False)
    return read_jsonl(source.run(args, topic))


def test_run_selects_by_title_and_filters_quality(tmp_path, monkeypatch):
    docs = run_with(tmp_path, monkeypatch, {"title_patterns": ["nha chu", "periodontitis"]})
    # "Periodontitis in rats": tóm tắt ngắn hơn min_abstract_chars; 2 bài khớp tiêu đề cùng trả về ARTICLE nhưng khác id
    assert [d["id"] for d in docs] == ["jmphue-20406", "jmphue-20500"]
    d = docs[0]
    assert (d["source"], d["topics"], d["lang"], d["has_fulltext"]) == ("jmphue", ["viem-quanh-rang"], "vi", False)
    assert [s["heading"] for s in d["sections"]] == ["Đánh giá ảnh hưởng của điều trị nha chu", "Tóm tắt"]
    assert d["issue_label"] == "Tập 9 (05) (2019)" and d["doi"] == "10.34071/jmp.2019.5.1"


def test_run_exclude_languages_and_short_abstract(tmp_path, monkeypatch):
    cfg = {"title_patterns": ["nha chu", "periodontitis"], "exclude_patterns": ["mạn tính"], "min_abstract_chars": 50}
    assert [d["id"] for d in run_with(tmp_path, monkeypatch, cfg)] == ["jmphue-20406", "jmphue-periodontitis-in-rats"]
    cfg = {"title_patterns": ["periodontitis"], "min_abstract_chars": 50, "languages": ["vi"]}
    assert run_with(tmp_path, monkeypatch, cfg) == []


def test_off_topic_title_match_is_dropped(tmp_path, monkeypatch):
    caries = re.compile(r"\bsâu răng\b", re.IGNORECASE)
    assert run_with(tmp_path, monkeypatch, {"title_patterns": ["nha chu"]}, caries) == []
    cfg = {"title_patterns": ["nha chu"], "evidence_patterns": ["viêm nha chu"]}
    assert len(run_with(tmp_path, monkeypatch, cfg, caries)) == 2


def test_fulltext_is_appended_after_abstract(tmp_path, monkeypatch):
    body = [{"heading": "Kết luận", "level": 2, "text": "Điều trị có hiệu quả."}]
    monkeypatch.setattr(source, "fetch_fulltext", lambda web, raw, key, url, refresh, keep: body)
    docs = run_with(tmp_path, monkeypatch, {"title_patterns": ["mạn tính"], "fulltext": True})
    assert [s["heading"] for s in docs[0]["sections"]][1:] == ["Tóm tắt", "Kết luận"]
    assert docs[0]["has_fulltext"] is True
