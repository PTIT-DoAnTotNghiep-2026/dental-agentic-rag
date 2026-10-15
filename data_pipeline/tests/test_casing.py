"""Đổi dòng viết hoa toàn bộ (tiêu đề bài, heading, tiêu đề mục trong thân bài) về viết thường chữ đầu câu. Chạy offline."""
import pytest

from dental_data.pipeline.process.casing import fix_all_caps, known_upper, normalize_caps


@pytest.mark.parametrize("line, fixed", [
    ("4. SÂU RĂNG SỮA", "4. Sâu răng sữa"),
    ("IV. ĐIỀU TRỊ", "IV. Điều trị"),
    ("DISCUSSION", "Discussion"),
    ("HIV VÀ BỆNH NHA CHU", "HIV và bệnh nha chu"),
    ("HIỆU QUẢ CỦA VÉC NI FLUOR 5% TRÊN TRẺ 6 TUỔI", "Hiệu quả của véc ni fluor 5% trên trẻ 6 tuổi"),
    ("ỨNG DỤNG CPP-ACP VÀ H2O2 TRONG ĐIỀU TRỊ", "Ứng dụng CPP-ACP và H2O2 trong điều trị"),
    ("Sâu răng ở trẻ em", "Sâu răng ở trẻ em"),
    ("ĐIỀU", "ĐIỀU"),  # dưới 6 chữ cái: có thể là từ viết tắt
])
def test_fix_all_caps(line, fixed):
    assert fix_all_caps(line, {"HIV", "CPP"}) == fixed


@pytest.mark.parametrize("line", ["CH3SH) + ClO2.", "3) CAF+CTG+GIC-R", "PREP_FLOW + GROOVE + GROOVE_FLOW;"])
def test_body_lines_with_formulas_unchanged(line):
    assert fix_all_caps(line, set(), body=True) == line


def test_body_heading_line_changed():
    assert fix_all_caps("CONCLUSION", set(), body=True) == "Conclusion"


def test_known_upper_only_from_mixed_case_lines():
    assert known_upper(["Bệnh nhân HIV theo khuyến cáo WHO.", "SÂU RĂNG LÀ GÌ", "S. mutans"]) == {"HIV", "WHO"}


def test_normalize_caps_doc():
    r = {"title": "4. SÂU RĂNG SỮA", "sections": [
        {"heading": "I. ĐỊNH NGHĨA > NGUYÊN NHÂN DO VI KHUẨN", "level": 3,
         "text": "Bệnh nhân nhiễm HIV dễ bị sâu răng.\nII. PHÒNG BỆNH CHO TRẺ HIV\nCAF+CTG+GIC-R"}]}
    normalize_caps(r)
    assert r["title"] == "4. Sâu răng sữa"
    assert r["sections"][0]["heading"] == "I. Định nghĩa > Nguyên nhân do vi khuẩn"
    assert r["sections"][0]["text"] == "Bệnh nhân nhiễm HIV dễ bị sâu răng.\nII. Phòng bệnh cho trẻ HIV\nCAF+CTG+GIC-R"
