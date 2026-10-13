"""Ghép lại chữ có dấu bị tách khỏi từ trong tóm tắt của Tạp chí Y học TP.HCM. Chạy offline."""
import pytest

from dental_data.sources import tapchiyhoctphcm
from dental_data.sources.tapchiyhoctphcm.spacing import fix_split_diacritics, syllables


@pytest.mark.parametrize("broken, fixed", [
    ("Phương ph á p: Nghi ê n cứu th ô ng thường", "Phương pháp: Nghiên cứu thông thường"),
    ("Mục tiêu: X ác định tình trạng răng v à nha chu", "Mục tiêu: Xác định tình trạng răng và nha chu"),
    ("kh ô ng c ó nh ó m chứng", "không có nhóm chứng"),
    ("đ á nh gi á t á c dụng", "đánh giá tác dụng"),
    ("(Đ á nh gi á) lâm sàng", "(Đánh giá) lâm sàng"),
    ("kéo dài tr ê n 3 ph ú t, c ó", "kéo dài trên 3 phút, có"),
])
def test_rejoins_split_words(broken, fixed):
    assert fix_split_diacritics(broken) == fixed


@pytest.mark.parametrize("text", [
    "bị ê buốt khi ăn lạnh",
    "tỷ lệ ở trẻ như ở người lớn có ý nghĩa",
    "độ C, sâu N, trị p<0,05",
    "vitamin D ở trẻ em, pH ở miệng, SMT ở nhóm",
    "Streptococcus mutans ở trẻ 3 tuổi",
    "Hôi miệng\nMục tiêu: đánh giá",
])
def test_leaves_correct_text_alone(text):
    assert fix_split_diacritics(text) == text


def test_keeps_lines_and_uses_line_start_as_phrase_start():
    assert fix_split_diacritics("Đ á nh gi á\nV à c ó") == "Đánh giá\nVà có"


def test_syllable_list_has_common_words_and_no_fragments():
    known = syllables()
    assert {"giá", "pháp", "không", "và", "ở"} <= known
    assert not {"gi", "ph", "n", "c", "v"} & known


def test_tapchi_clean_text_uses_it():
    assert tapchiyhoctphcm.clean_text("Đ á nh gi á") == "Đánh giá"

