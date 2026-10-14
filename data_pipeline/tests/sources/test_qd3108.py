"""Crawler QĐ 3108: tiêu đề viết không đều và bảng dàn hàng bằng <p> của bản đăng lại vnras, chạy offline."""
from bs4 import BeautifulSoup

from dental_data.sources import qd3108 as source
from dental_data.sources.qd3108.tables import table_to_text

IRREGULAR_HTML = """<html><body><article>
<h2>7. VIÊM QUANH RĂNG TIẾN TRIỂN CHẬM</h2>
<p><strong>III. CHUẨN ĐOÁN</strong></p>
<p>1.Chuẩn đoán xác định</p><p>Có túi quanh răng.</p>
<p>2. Chẩn đoán phân biệt: Phân biệt với viêm quanh răng tiến triển nhanh.</p>
<p><strong>IV. ĐIỀU TRỊ</strong></p>
<p>1. Lần 1: Điều trị giới hạn ở vùng cấp tính.</p>
</article></body></html>"""


def test_parse_irregular_headings():
    """Tiêu đề thiếu dấu cách ("1.Chẩn đoán"), viết liền nội dung sau ":", lỗi chính tả "CHUẨN ĐOÁN"; "1. Lần 1: ..." là
    bước điều trị, không phải tiêu đề."""
    d = source.parse(IRREGULAR_HTML)[0]
    assert [(s["heading"], s["level"], s["text"]) for s in d["sections"]] == [
        ("Viêm quanh răng tiến triển chậm", 1, ""),
        ("III. CHẨN ĐOÁN > 1. Chẩn đoán xác định", 3, "Có túi quanh răng."),
        ("III. CHẨN ĐOÁN > 2. Chẩn đoán phân biệt", 3, "Phân biệt với viêm quanh răng tiến triển nhanh."),
        ("IV. ĐIỀU TRỊ", 2, "1. Lần 1: Điều trị giới hạn ở vùng cấp tính."),
    ]


def test_table_rows_split_from_paragraphs():
    """Ô có cùng số dòng -> tách thành từng hàng (bảng +/–); số dòng khác nhau -> nối bằng "; "."""
    tbl = BeautifulSoup("<table><tr><td>Mảng bám<p>Túi lợi</p></td><td><p>+</p><p>–</p></td></tr>"
                        "<tr><td>Vị trí</td><td>Hố rãnh<br/>Mặt nhai</td></tr></table>", "lxml").table
    assert table_to_text(tbl) == "Mảng bám | +\nTúi lợi | –\nVị trí | Hố rãnh; Mặt nhai"
