"""PDF toàn văn của Tạp chí Y Dược học (ĐH Y Dược Huế): tách mục vi / en, bỏ bảng / chú thích / tài liệu tham khảo, rơi
về tóm tắt khi PDF scan hoặc cụt. Chạy offline."""
from dental_data.sources.jmphue import pdf

FILLER = ("Kết quả này phù hợp với y văn trong và ngoài nước về bệnh nha chu ở người trưởng thành. " * 20).strip()

PAGES = [
    ["Tạp chí Y Dược học - Tập 9, số 5 - tháng 8/2019", "Tóm tắt", "Đặt vấn đề: abc.",
     "1. ĐẶT VẤN ĐỀ", "Viêm nha chu là bệnh", "phổ biến ở người lớn.", "Mô hình này được dùng", "rộng rãi.", "7"],
    ["Tạp chí Y Dược học - Tập 9, số 5 - tháng 8/2019", "2. ĐỐI TƯỢNG VÀ PHƯƠNG PHÁP", "NGHIÊN CỨU", "2.1. Đối tượng",
     "Bệnh nhân từ 18 tuổi.", "3. KẾT QUẢ", "Bảng 3.5. Kiến thức, thái độ, thực hành vệ sinh răng miệng", "ở phụ nữ mang",
     "thai", "Có VNC", "Nam", "Nữ", "<18", "≥18", "Tổng", "Thời điểm Nhóm can thiệp Nhóm chứng Ngay sau lấy cao răng (T1)",
     "BOP (%)", "Nhận xét: Tỷ lệ viêm nha chu là 40%.", "Bảng 2 cho thấy tỷ lệ chảy máu khi thăm khám giảm.", "8"],
    ["Tạp chí Y Dược học - Tập 9, số 5 - tháng 8/2019", "4. BÀN LUẬN", FILLER, "Theo nghiên cứu long-",
     "term của Lindhe, kết quả ổn định.", "5. KẾT LUẬN", "Điều trị có hiệu quả.",
     "1. Armitage GC. Diagnosis of periodontal diseases.", "2003;74(8):1237-47.", "2. Lindhe J. Consensus report.",
     "Annals of periodontology. 1999;4(1): 38.", "TÀI LIỆU THAM KHẢO", "9"],
]


def body(pages, keep_methods=False):
    return pdf.body_sections(pdf._drop_page_furniture(pages), keep_methods)


def test_sections_split_and_cleaned():
    sections, why = body(PAGES)
    assert why == ""
    got = {s["heading"]: s["text"] for s in sections}
    assert list(got) == ["Đặt vấn đề", "Kết quả", "Bàn luận", "Kết luận"]  # Đối tượng và phương pháp bị bỏ mặc định
    assert got["Đặt vấn đề"] == "Viêm nha chu là bệnh phổ biến ở người lớn.\nMô hình này được dùng rộng rãi."
    # chú thích bảng (cả dòng xuống dòng), ô bảng, hàng bảng bị nối, tiêu đề cột trước "Nhận xét" đều bị bỏ;
    # câu "Bảng 2 cho thấy ..." không phải chú thích nên được giữ
    assert got["Kết quả"] == ("Nhận xét: Tỷ lệ viêm nha chu là 40%.\n"
                              "Bảng 2 cho thấy tỷ lệ chảy máu khi thăm khám giảm.")
    assert got["Bàn luận"].endswith("Theo nghiên cứu long-term của Lindhe, kết quả ổn định.")
    # danh sách tài liệu tham khảo đứng trước tiêu đề của nó vẫn bị cắt
    assert got["Kết luận"] == "Điều trị có hiệu quả."


def test_keep_methods_option():
    sections, _ = body(PAGES, keep_methods=True)
    methods = [s for s in sections if s["heading"] == "Đối tượng và phương pháp nghiên cứu"]
    assert methods and methods[0]["text"] == "2.1. Đối tượng\nBệnh nhân từ 18 tuổi."


def test_english_headings():
    pages = [["1. INTRODUCTION", "Periodontitis is common.", "2. MATERIALS AND METHODS", "Sixty patients.",
              "3. RESULTS", FILLER, "4. DISCUSSION", "Full-mouth therapy was better.", "5. CONCLUSION",
              "Both protocols were effective.", "REFERENCES", "1. Smith J. 2010;3:1-2."]]
    sections, why = body(pages)
    assert why == "" and [s["heading"] for s in sections] == ["Introduction", "Results", "Discussion", "Conclusion"]


def test_numbered_conclusion_is_not_mistaken_for_references():
    pages = [["1. ĐẶT VẤN ĐỀ", FILLER, "5. KẾT LUẬN", "1. Tỷ lệ sâu răng ở trẻ 5 tuổi năm 2020 là 80%.",
              "2. Tỷ lệ viêm nướu năm 2020 là 40%.", "TÀI LIỆU THAM KHẢO"]]
    sections, _ = body(pages)
    assert sections[-1]["text"] == "1. Tỷ lệ sâu răng ở trẻ 5 tuổi năm 2020 là 80%.\n2. Tỷ lệ viêm nướu năm 2020 là 40%."


def test_truncated_short_or_unstructured_pdf_is_rejected():
    truncated = [["1. ĐẶT VẤN ĐỀ", FILLER, "4. BÀN LUẬN", "Theo bảng 2, tỷ lệ PNMT bị viêm nướu là 100%"]]
    assert body(truncated) == ([], "PDF bị cụt (không tới Kết luận / Tài liệu tham khảo)")
    short = [["1. ĐẶT VẤN ĐỀ", "Ngắn.", "5. KẾT LUẬN", "Có hiệu quả.", "TÀI LIỆU THAM KHẢO"]]
    assert body(short)[0] == [] and "ký tự" in body(short)[1]
    assert body([["Bài không có tiêu đề mục"]])[0] == []


def test_scanned_pdf_is_rejected(monkeypatch):
    monkeypatch.setattr(pdf, "_pdf_page_lines", lambda data: [[""], [""]])
    assert pdf.pdf_sections(b"") == ([], "PDF không có lớp chữ (bản scan)")


def test_pdf_url_with_spaces_is_encoded():
    assert pdf.pdf_download_url("https://jmp.huemed-univ.edu.vn/BBao/update/18_No 3_2013.pdf") == \
        "https://jmp.huemed-univ.edu.vn/BBao/update/18_No%203_2013.pdf"


class FakePdfWeb:
    delay, session = 0, None

    def robots(self):
        return None


def test_fetch_fulltext_falls_back_to_abstract(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "pdf_sections", lambda data, keep: ([{"heading": "Kết quả", "level": 2, "text": "x"}], "")
                        if data == b"%PDF ok" else ([], "PDF bị cụt"))
    monkeypatch.setattr(pdf, "download_pdf", lambda web, url, path, refresh=False:
                        None if "missing" in url else b"%PDF ok" if "ok" in url else b"%PDF cut")
    web = FakePdfWeb()
    assert pdf.fetch_fulltext(web, tmp_path, "1", "https://x.vn/ok.pdf", False)[0]["heading"] == "Kết quả"
    assert pdf.fetch_fulltext(web, tmp_path, "1", "https://x.vn/cut.pdf", False) == []
    assert pdf.fetch_fulltext(web, tmp_path, "1", "https://x.vn/missing.pdf", False) == []
    assert pdf.fetch_fulltext(web, tmp_path, "1", "", False) == []
