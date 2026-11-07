"""Crawler Vinmec: hai loại trang (bài viết, trang bệnh), chạy offline trên HTML rút gọn từ trang thật."""
from types import SimpleNamespace

from dental_data.sources import vinmec as source
from dental_data.storage import read_jsonl

POST = """<html><head><title>Các nguyên nhân gây ê buốt răng | Vinmec</title></head><body>
<header><h2>Menu</h2></header>
<div class="post-detail">
  <div class="post-header mb2"><div class="col-8 px2"><h1>Các nguyên nhân gây ê buốt răng</h1></div></div>
  <div class="entry" id="main-article">
    <section class="table-of-contents" id="toc-container"><span>Mục lục</span><div id="toc-content"></div></section>
    <p></p>
    <p><b>Ê buốt răng thường xảy ra đột ngột.</b></p>
    <h2>1. Nguyên nhân gây ê buốt răng</h2>
    <p><a href="/vie/bai-viet/x"><b>Răng bị ê buốt</b></a> hay còn gọi là răng nhạy cảm.</p>
    <ul><li><b>Đánh răng sai cách</b></li></ul>
    <p>Hy vọng bài viết trên đã cung cấp thông tin cần thiết.</p>
    <p>Để đặt lịch khám tại viện, Quý khách vui lòng bấm số <a href="#">HOTLINE</a>.</p>
  </div>
  <div class="sidebar"><form><h2>Để lại thông tin nhận tư vấn</h2></form></div>
</div>
<footer><h2>Hệ thống Vinmec</h2></footer>
</body></html>"""

DISEASE = """<html><head><title>Sâu răng: Nguyên nhân, triệu chứng, chẩn đoán và điều trị | Vinmec</title></head><body>
<div class="col-8"><div class="content_detail_sick">
  <div class="item_detial_sick" id="tab-1">
    <h2 class="title_detail_sick">Tổng quan bệnh Sâu răng</h2>
    <div class="body collapsible-target"><p>Sâu răng là tình trạng tổn thương mất mô cứng của răng.</p></div>
  </div>
  <div class="item_detial_sick" id="tab-2">
    <h2 class="title_detail_sick">Triệu chứng bệnh Sâu răng</h2>
    <div class="body collapsible-target">
      <ul><li><p>Đau răng</p></li><li><p>Ê buốt khi ăn đồ ngọt</p></li></ul>
      <h3>Khi nào nên đi khám nha?</h3>
      <p>Khám định kỳ ngay cả khi miệng cảm thấy ổn.</p>
      <p><strong>Xem thêm:</strong></p>
      <ul><li><p><a href="/x">Sâu răng ở lứa tuổi học đường</a></p></li></ul>
    </div>
  </div>
  <div class="list_topic_bottom_detail_drug">Chủ đề: <a href="/vie/chu-de/sau-rang">Sâu răng</a></div>
</div></div>
</body></html>"""


def table(r):
    return [(s["heading"], s["level"], s["text"]) for s in r["sections"]]


def test_parse_post():
    r = source.parse(POST)
    assert r["title"] == "Các nguyên nhân gây ê buốt răng"
    assert table(r) == [
        ("Các nguyên nhân gây ê buốt răng", 1, "Ê buốt răng thường xảy ra đột ngột."),
        ("1. Nguyên nhân gây ê buốt răng", 2, "Răng bị ê buốt hay còn gọi là răng nhạy cảm.\n- Đánh răng sai cách\n"
                                              "Hy vọng bài viết trên đã cung cấp thông tin cần thiết."),
    ]


def test_parse_disease_page_title_from_head_and_stops_at_see_also():
    r = source.parse(DISEASE)
    assert r["title"] == "Sâu răng: Nguyên nhân, triệu chứng, chẩn đoán và điều trị"
    assert table(r) == [
        ("Sâu răng: Nguyên nhân, triệu chứng, chẩn đoán và điều trị", 1, ""),
        ("Tổng quan bệnh Sâu răng", 2, "Sâu răng là tình trạng tổn thương mất mô cứng của răng."),
        ("Triệu chứng bệnh Sâu răng", 2, "- Đau răng\n- Ê buốt khi ăn đồ ngọt"),
        ("Khi nào nên đi khám nha?", 3, "Khám định kỳ ngay cả khi miệng cảm thấy ổn."),
    ]


def test_parse_skip_headings():
    r = source.parse(DISEASE, skip_headings=["khi nào nên đi khám nha?"])
    assert [s["heading"] for s in r["sections"]][-1] == "Triệu chứng bệnh Sâu răng"


def test_ids_and_urls():
    assert source.page_id("benh/sau-rang-4504") == "vinmec-sau-rang-4504"
    assert source.page_url("/bai-viet/vi-sao-rang-bi-e-buot-vi") == \
        "https://www.vinmec.com/vie/bai-viet/vi-sao-rang-bi-e-buot-vi"


def test_clean_text():
    assert source.clean_text("Hôi miệng do vi khuẩn.\nĐể đặt lịch khám tại viện, gọi HOTLINE") == \
        "Hôi miệng do vi khuẩn."


class FakeWeb:
    def __init__(self, *a, **kw):
        pass

    def cached(self, url, path, refresh=False):
        return DISEASE if "/benh/" in url else POST


def test_run_writes_topic_file(tmp_path, monkeypatch):
    monkeypatch.setattr(source, "WebFetcher", FakeWeb)
    monkeypatch.setattr(source, "raw_dir", lambda name: tmp_path / "raw")
    monkeypatch.setattr("dental_data.sources.base.topic_source_path",
                        lambda tid, name: tmp_path / tid / f"{name}.jsonl")
    cfg = {"pages": ["benh/sau-rang-4504", "bai-viet/cac-nguyen-nhan-gay-e-buot-rang-vi", "benh/sau-rang-4504"]}
    topic = SimpleNamespace(id="sau-rang", config=lambda name: cfg)
    args = SimpleNamespace(delay=0, refresh=False, ignore_missing_robots=False)
    docs = read_jsonl(source.run(args, topic))
    assert [(d["id"], d["page_type"]) for d in docs] == [("vinmec-sau-rang-4504", "benh"),
                                                         ("vinmec-cac-nguyen-nhan-gay-e-buot-rang-vi", "bai-viet")]
    assert docs[0]["url"] == "https://www.vinmec.com/vie/benh/sau-rang-4504"
    assert docs[0]["topics"] == ["sau-rang"] and docs[0]["source"] == "vinmec"


QA = "\n".join([
    "Hỏi", "Chào bác sĩ,", "Răng em ê buốt khi ăn lạnh, em phải làm sao ạ?", "Nguyễn Văn A (1999)", "Trả lời",
    "Được giải đáp bởi Thạc sĩ, Bác sĩ B - Bệnh viện Đa khoa Quốc tế Vinmec Times City.", "Chào bạn,",
    "Với câu hỏi “ Ê buốt khi ăn lạnh? ”, bác sĩ xin giải đáp như sau:", "Bạn nên dùng kem đánh răng cho răng nhạy cảm.",
    "Nếu bạn còn thắc mắc về ê buốt răng, bạn có thể đến bệnh viện thuộc Hệ thống Y tế Vinmec để kiểm tra.",
    "Cảm ơn bạn đã tin tưởng và gửi câu hỏi đến Vinmec. Chúc bạn có thật nhiều sức khỏe.", "Trân trọng!",
])


def test_vinmec_qa_drops_asker_name_and_boilerplate():
    assert source.clean_text(QA).split("\n") == [
        "Hỏi", "Răng em ê buốt khi ăn lạnh, em phải làm sao ạ?", "Trả lời",
        "Bạn nên dùng kem đánh răng cho răng nhạy cảm.",
    ]


def test_vinmec_drops_sponsor_contact_line():
    text = ("Kem đánh răng chứa fluor giúp ngừa sâu răng.\n- (ĐT) 1800 6091; (E) info@example.com\n"
            "Khách hàng có thể trực tiếp đến hệ thống Y tế Vinmec trên toàn quốc để thăm khám.\n(Dịch) theo CDC.")
    assert source.clean_text(text) == "Kem đánh răng chứa fluor giúp ngừa sâu răng.\n(Dịch) theo CDC."


def test_vinmec_drops_paragraph_with_phone_numbers():
    text = ("Vệ sinh răng miệng giúp phòng sâu răng.\nChi tiết xin liên hệ Phòng khám Vinmec, Hà Nội Tel: 04 6664 6868/ "
            "Fax: 04.66646866 Hotline: 04.39743558\nKhám răng định kỳ 6 tháng một lần.")
    assert source.clean_text(text) == "Vệ sinh răng miệng giúp phòng sâu răng.\nKhám răng định kỳ 6 tháng một lần."


def test_vinmec_article_drops_advisor_line_only():
    text = "Bài viết được tư vấn chuyên môn bởi Bác sĩ C - Vinmec.\nCao răng đóng thành từng lớp.\nTrả lời"
    assert source.clean_text(text) == "Cao răng đóng thành từng lớp.\nTrả lời"  # không phải bài hỏi đáp: giữ dòng trước "Trả lời"


def test_vinmec_drops_sponsored_product_block_and_see_also_links():
    text = "\n".join([
        "Trẻ cần chải răng hai lần mỗi ngày.",
        "Thực Phẩm bảo vệ sức khỏe LAMINKID I:",
        "Sản phẩm có công dụng bổ sung vi khoáng và vitamin cho cơ thể.",
        "Đối tượng sử dụng:",
        "- Trẻ biếng ăn, kém hấp thu thức ăn.",
        "Chịu trách nhiệm về chất lượng sản phẩm:",
        "- Công ty Cổ phần dược phẩm Elepharma",
        "- (ĐT) 1800 6091; (E) info.elepharma@gmail.com",
        "Cha mẹ có thể tìm hiểu thêm:",
        "Các dấu hiệu bé thiếu kẽm",
        "Vì sao cần bổ sung Lysine cho bé?",
        "Hãy thường xuyên truy cập website Vinmec.com và cập nhật những thông tin hữu ích để chăm sóc cho bé.",
        "Để đăng ký khám và điều trị tại Bệnh viện Đa khoa Quốc tế Vinmec, Quý Khách có thể liên hệ Hotline.",
        "Nếu như bạn cần được tư vấn về tình trạng của bé yêu, mời bạn đặt hẹn ngay tại website.",
        ">>> Các nguyên nhân phổ biến gây hôi miệng và cách hạn chế",
        "Viêm lợi cần được điều trị sớm.",
    ])
    assert source.clean_text(text) == "Trẻ cần chải răng hai lần mỗi ngày.\nViêm lợi cần được điều trị sớm."


def test_vinmec_product_line_without_block_end_drops_only_that_line():
    text = "Thực phẩm bảo vệ sức khỏe giúp bổ sung kẽm:\nKẽm giúp vết thương ở lợi mau lành."
    assert source.clean_text(text) == "Kẽm giúp vết thương ở lợi mau lành."
