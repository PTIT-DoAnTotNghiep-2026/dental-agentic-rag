"""PDF toàn văn của Tạp chí Y học TP.HCM: tách mục, tải, rơi về tóm tắt. Chạy offline."""
from dental_data.sources.tapchiyhoctphcm import pdf

PAGES = [
    ["Tạp chí Y học TP.HCM * Tập 22 * Số 2", "Tên bài", "TÓM TẮT", "Mục tiêu: abc.", "ABSTRACT", "Background: abc.",
     "ĐẶT VẤN ĐỀ", "Viêm nha chu là bệnh", "phổ biến ở người lớn.", "Mô hình này được dùng", "rộng rãi.", "1"],
    ["Tạp chí Y học TP.HCM * Tập 22 * Số 3", "2. ĐỐI TƯỢNG VÀ PHƯƠNG PHÁP", "NGHIÊN CỨU", "2.1. Đối tượng", "Bệnh nhân",
     "từ 18 tuổi.", "KẾT QUẢ", "Có VNC", "Nam", "Nữ", "<18", "≥18", "Tổng", "p<0,05", "Tỷ lệ viêm nha chu là 40%.", "2"],
    ["Tạp chí Y học TP.HCM * Tập 22 * Số 4", "BÀN LUẬN", "Kết quả phù hợp y văn.", "KẾT LUẬN:", "Điều trị có hiệu quả.",
     "TÀI LIỆU THAM KHẢO", "1. Nguyễn A. 2010.", "3"],
]


def sections_of(monkeypatch, pages):
    monkeypatch.setattr(pdf, "_pdf_page_lines", lambda data: pages)
    return pdf.pdf_sections(b"")


def test_pdf_sections_split_by_headings_and_stop_at_references(monkeypatch):
    got = [(s["heading"], s["text"]) for s in sections_of(monkeypatch, PAGES)]
    assert [h for h, _ in got] == ["Đặt vấn đề", "Đối tượng và phương pháp nghiên cứu", "Kết quả", "Bàn luận", "Kết luận"]
    assert got[0][1] == "Viêm nha chu là bệnh phổ biến ở người lớn.\nMô hình này được dùng rộng rãi."
    assert got[1][1] == "2.1. Đối tượng\nBệnh nhân từ 18 tuổi."  # tiêu đề con riêng một dòng, đầu / chân trang đã bỏ
    assert got[2][1] == "Tỷ lệ viêm nha chu là 40%."  # ô bảng ngắn liên tiếp bị bỏ
    assert "Nguyễn A" not in " ".join(t for _, t in got)


def test_pdf_sections_drop_author_contact_footnote(monkeypatch):
    pages = [["ĐẶT VẤN ĐỀ", "Tỷ lệ mắc bệnh nha chu ở", "*Bệnh viện Quận Thủ Đức", "Tác giả liên lạc: CN. Nguyễn A",
              "ĐT: 0900000000", "Email: a@example.com", "người cao tuổi là 86,1%."]]
    assert sections_of(monkeypatch, pages)[0]["text"] == "Tỷ lệ mắc bệnh nha chu ở người cao tuổi là 86,1%."


def test_drop_author_contact_new_format_with_wrapped_email():
    lines = ["Ngày đăng bài: 25-10-2024", "*Tác giả liên hệ: Nguyễn B. Đại học Y Dược TP.HCM. E-mail:",
             "b@example.edu.vn", "© 2024 Bản quyền", "Tác giả liên hệ sẽ cung cấp dữ liệu nếu có yêu cầu."]
    assert pdf._drop_author_contact(lines) == ["Ngày đăng bài: 25-10-2024", "© 2024 Bản quyền",
                                               "Tác giả liên hệ sẽ cung cấp dữ liệu nếu có yêu cầu."]


def test_pdf_sections_empty_without_body_heading(monkeypatch):
    assert sections_of(monkeypatch, [["Bài scan", "không có tiêu đề mục"]]) == []




def test_pdf_url_with_spaces_is_encoded():
    assert pdf.pdf_download_url("https://tapchiyhoctphcm.vn/upload/2018/22 2/001.pdf") ==         "https://tapchiyhoctphcm.vn/upload/2018/22%202/001.pdf"



class FakePdfWeb:
    def __init__(self, calls):
        self.calls = calls
        self.delay, self.session = 0, None

    def robots(self):
        return None


def test_fetch_fulltext_falls_back_to_abstract(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "pdf_sections", lambda data: [{"heading": "Kết quả", "level": 2, "text": "x"}])
    monkeypatch.setattr(pdf, "download_pdf", lambda web, url, path, refresh=False: None if "missing" in url else b"%PDF")
    web = FakePdfWeb([])
    assert pdf.fetch_fulltext(web, tmp_path, "1", "https://x.vn/a.pdf", False)[0]["heading"] == "Kết quả"
    assert pdf.fetch_fulltext(web, tmp_path, "1", "https://x.vn/missing.pdf", False) == []  # 404
    assert pdf.fetch_fulltext(web, tmp_path, "1", "", False) == []  # bài không có PDF
