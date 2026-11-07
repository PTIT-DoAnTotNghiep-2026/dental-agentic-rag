"""Crawler Tạp chí Y học TP.HCM: danh sách số, mục lục một số, trang bài; chọn bài theo regex tiêu đề. Chạy offline."""
import re
from types import SimpleNamespace

import pytest

from dental_data.sources import tapchiyhoctphcm as source
from dental_data.sources.base import CrawlError
from dental_data.storage import read_jsonl

ISSUE_LIST = """<html><body><div class="content">
<p><a href="/issues/369">Số 2 - Phụ đề Răng Hàm Mặt</a></p>
<p><a href="/issues/457">Bấm xem Số 12</a></p><p><a href="/issues/369">Số 2</a></p>
<a href="/issues">Tất cả</a>
</div></body></html>"""

ISSUE = """<html><body><h1>Số đã xuất bản</h1><h3>Năm 2018 • Tập. 22 Số. 2 - Răng Hàm Mặt</h3>
<div class="row"><div class="col-1">1</div><div class="col-11">
  <h5>HIỆU QUẢ ĐIỀU TRỊ
  VIÊM NHA CHU MẠN TÍNH</h5><p>Nguyễn Văn A*</p>
  <ul class="nav"><li><a class="nav-link" href="/articles/101">HTML</a></li>
  <li><a class="nav-link" href="/upload/2018/001.pdf">Tải PDF</a></li></ul>
</div></div>
<div class="row"><div class="col-1">7</div><div class="col-11">
  <h5>ĐỘC TÍNH CỦA XI MĂNG NHỰA TỰ DÁN</h5><p>Trần B*</p>
  <ul class="nav"><li><a class="nav-link" href="/articles/102">HTML</a></li></ul>
</div></div>
<div class="row"><div class="col-1">9</div><div class="col-11">
  <h5>Viêm nha chu trên mô hình chuột</h5><p>Lê C*</p>
  <ul class="nav"><li><a class="nav-link" href="/articles/103">HTML</a></li></ul>
</div></div>
</body></html>"""

ARTICLE = """<html><head>
<meta name="citation_title" content="HIỆU QUẢ ĐIỀU TRỊ
VIÊM NHA CHU MẠN TÍNH">
<meta name="citation_author" content="Nguyễn Văn A*"><meta name="citation_author" content="Trần B">
<meta name="citation_publication_date" content="2018"><meta name="citation_volume" content="22">
<meta name="citation_issue" content="2"><meta name="citation_doi" content="">
<meta name="citation_pdf_url" content="https://tapchiyhoctphcm.vn/upload/2018/22 2/001.pdf">
</head><body><div class="ps-3"><div class="d-flex"><div>
<h4 class="my-3"><a href="">HIỆU QUẢ ĐIỀU TRỊ VIÊM NHA CHU MẠN TÍNH</a></h4>
<h4 class="my-3">EFFICACY OF CHRONIC PERIODONTITIS TREATMENT</h4>
<h5 class="border-bottom">Tác giả</h5><p>Nguyễn Văn A*, Trần B</p>
<h5 class="border-bottom">Tóm tắt</h5>
<p></p>
<p class="TOMTAT"><span style="font-weight: bold;">Mở đầu: </span><span>Viêm nha chu là bệnh
phổ biến.</span></p>
<p>Kết luận: Điều trị không phẫu thuật có hiệu quả.</p>
<p>Từ khoá: viêm nha chu; cạo vôi.</p>
<h5 class="border-bottom">Abstract</h5>
<p>Background: Periodontitis is common.</p>
<p>Key words: periodontitis, scaling</p>
</div></div></div></body></html>"""


def test_parse_issue_list_unique_in_order():
    assert source.parse_issue_list(ISSUE_LIST) == ["369", "457"]


def test_parse_issue_titles_from_h5():
    r = source.parse_issue(ISSUE)
    assert r["label"] == "Năm 2018 • Tập. 22 Số. 2 - Răng Hàm Mặt"
    assert r["articles"] == [{"id": "101", "title": "HIỆU QUẢ ĐIỀU TRỊ VIÊM NHA CHU MẠN TÍNH"},
                             {"id": "102", "title": "ĐỘC TÍNH CỦA XI MĂNG NHỰA TỰ DÁN"},
                             {"id": "103", "title": "Viêm nha chu trên mô hình chuột"}]


def test_issue_label_without_subtitle():
    assert source.parse_issue("<h3>Năm 2026 • Tập. 29 Số. 12 - </h3>")["label"] == "Năm 2026 • Tập. 29 Số. 12"


def test_parse_article_abstract_keywords_and_metadata():
    r = source.parse_article(ARTICLE)
    assert r["title"] == "HIỆU QUẢ ĐIỀU TRỊ VIÊM NHA CHU MẠN TÍNH"
    assert r["title_en"] == "EFFICACY OF CHRONIC PERIODONTITIS TREATMENT"
    assert [(s["heading"], s["level"], s["text"]) for s in r["sections"]] == [
        ("HIỆU QUẢ ĐIỀU TRỊ VIÊM NHA CHU MẠN TÍNH", 1, ""),
        ("Tóm tắt", 2, "Mở đầu: Viêm nha chu là bệnh phổ biến.\nKết luận: Điều trị không phẫu thuật có hiệu quả."),
    ]
    assert r["keywords"] == ["viêm nha chu", "cạo vôi"]
    assert r["keywords_en"] == ["periodontitis", "scaling"]
    assert (r["authors"], r["year"], r["volume"], r["issue"], r["doi"]) == (["Nguyễn Văn A*", "Trần B"], 2018, "22",
                                                                          "2", "")


def test_parse_article_english_abstract_option():
    r = source.parse_article(ARTICLE, english_abstract=True)
    assert r["sections"][-1] == {"heading": "Abstract", "level": 2, "text": "Background: Periodontitis is common."}


def test_parse_article_without_abstract_fails():
    with pytest.raises(ValueError):
        source.parse_article("<html><body><h5>Tác giả</h5></body></html>")


def test_bad_regex_is_reported():
    with pytest.raises(CrawlError, match="regex lỗi"):
        source.compile_patterns(["viêm (nha chu"], "config/sources/tapchiyhoctphcm.toml [viem-quanh-rang]")


class FakeWeb:
    def __init__(self, *a, **kw):
        pass

    def get(self, url):
        return ISSUE_LIST

    def cached(self, url, path, refresh=False):
        return ISSUE if "/issues/" in url else ARTICLE


KEYWORDS = re.compile(r"\b(?:viêm nha chu)\b", re.IGNORECASE)  # từ khóa của nhóm (config/topics)


def run_with(tmp_path, monkeypatch, topic_pattern, cfg):
    monkeypatch.setattr(source, "WebFetcher", FakeWeb)
    monkeypatch.setattr(source, "_INDEX", None)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    topic = SimpleNamespace(id="t", config=lambda name: cfg, pattern=topic_pattern)
    args = SimpleNamespace(delay=0, refresh=False, refresh_index=False, ignore_missing_robots=False, fulltext=False)
    return read_jsonl(source.run(args, topic))


def test_off_topic_title_match_is_dropped_unless_evidence_pattern_matches(tmp_path, monkeypatch):
    # tiêu đề khớp title_patterns ("viêm nha chu") nhưng không khớp từ khóa của nhóm "sâu răng" và tóm tắt không nhắc nhóm
    caries = re.compile(r"\bsâu răng\b", re.IGNORECASE)
    cfg = {"title_patterns": ["viêm nha chu"], "exclude_patterns": ["chuột"]}
    assert run_with(tmp_path, monkeypatch, caries, cfg) == []
    cfg = {"title_patterns": ["viêm nha chu"], "exclude_patterns": ["chuột"], "evidence_patterns": ["nha chu"]}
    assert [d["id"] for d in run_with(tmp_path, monkeypatch, caries, cfg)] == ["tapchiyhoctphcm-101"]


def test_run_selects_by_title_patterns(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "WebFetcher", FakeWeb)
    monkeypatch.setattr(source, "_INDEX", None)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    cfg = {"title_patterns": ["viêm nha chu"], "exclude_patterns": ["chuột"]}
    topic = SimpleNamespace(id="viem-quanh-rang", config=lambda name: cfg, pattern=KEYWORDS)
    args = SimpleNamespace(delay=0, refresh=False, refresh_index=False, ignore_missing_robots=False,
                         fulltext=False)
    docs = read_jsonl(source.run(args, topic))
    assert [d["id"] for d in docs] == ["tapchiyhoctphcm-101"]  # 102 không khớp, 103 bị exclude
    d = docs[0]
    assert (d["source"], d["topics"], d["lang"], d["license"]) == ("tapchiyhoctphcm", ["viem-quanh-rang"], "vi",
                                                                   "CC BY 4.0")
    assert d["has_fulltext"] is False and d["matched_pattern"] == "VIÊM NHA CHU"
    assert d["issue_label"] == "Năm 2018 • Tập. 22 Số. 2 - Răng Hàm Mặt"


def test_missing_pdf_link_is_dropped():
    html = ARTICLE.replace("https://tapchiyhoctphcm.vn/upload/2018/22 2/001.pdf", "https://tapchiyhoctphcm.vn/")
    assert source.parse_article(html)["pdf_url"] == ""
    assert source.parse_article(ARTICLE)["pdf_url"].endswith("001.pdf")




def test_clean_text_drops_admin_lines_and_numeric_citations():
    text = "\n".join([
        "Hôi miệng ảnh hưởng đến giao tiếp [1,2,3]. Khoảng 80 – 90% nguyên nhân từ khoang miệng [4].",
        "Lời cảm ơn Chúng tôi xin chân thành cảm ơn PGS.TS.BS. Phạm Anh Vũ Thụy.",
        "Nguồn tài trợ Tổng quan này không nhận tài trợ.",
        "Xung đột lợi ích Không có xung đột lợi ích tiềm ẩn nào liên quan đến bài viết này được báo cáo.",
        "ORCID Trần Thị Phương Thảo https://orcid.org/0000-0002-4345-7575 Đóng góp của các tác giả Ý tưởng",
        "Chấp thuận của Hội đồng Đạo đức Nghiên cứu đã được thông qua.",
    ])
    assert source.clean_text(text) == \
        "Hôi miệng ảnh hưởng đến giao tiếp. Khoảng 80 – 90% nguyên nhân từ khoang miệng."


def test_clean_text_drops_ieee_parenthesized_citations():
    text = ("Béo phì theo ghi nhận của Tổ chức Y tế Thế giới(10). Tỷ lệ cao ở Philippine và Brunei(4,6), "
            "nghiên cứu của Saito và cs (2005)(16) và Hoàng Hải(6-8); tỷ lệ là 86,1%(6).")
    assert source.clean_text(text) == ("Béo phì theo ghi nhận của Tổ chức Y tế Thế giới. Tỷ lệ cao ở Philippine và "
                                       "Brunei, nghiên cứu của Saito và cs (2005) và Hoàng Hải; tỷ lệ là 86,1%.")


def test_clean_text_keeps_enumerations_and_table_notes():
    text = "Kết quả: (1): Nhạy cảm ngà giảm.\n2,88±1,80(2) 2,79±1,65(1)\nKhâu với chỉ silk (4-0). Năm 1960 (9,2)."
    assert source.clean_text(text) == text
