"""Crawler MedlinePlus: phần tóm tắt (full-summary) của health topic, chạy offline."""
from dental_data.sources import medlineplus as source


def test_summary_nested_list_and_credit():
    """Danh sách lồng giữ cấp ý ("+ "); dòng ghi cơ quan nguồn "NIH: ..." bị bỏ ngay khi crawl."""
    html = ("<ul><li>Get enough fluoride by<ul><li>Brushing</li><li>Drinking tap water</li></ul></li>"
            "<li>See a dentist</li></ul><p>NIH: National Institute of Dental and Craniofacial Research</p>")
    assert source.summary_sections(html) == [
        {"heading": "Summary", "level": 2,
         "text": "- Get enough fluoride by\n+ Brushing\n+ Drinking tap water\n- See a dentist"}]
