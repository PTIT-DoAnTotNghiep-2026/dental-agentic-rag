"""
Xử lý dữ liệu crawl của từng nhóm: chuẩn hóa -> làm sạch -> gắn nhãn, lọc -> khử trùng lặp -> chia đoạn (chunk).

Mỗi bước một file, để nhiều người sửa các bước khác nhau mà không đụng nhau:

    clean.py      bước 1-2  chuẩn hóa văn bản, bỏ trích dẫn / dòng rác theo nguồn, bỏ mục tham khảo / hành chính
    casing.py     bước 2b   đổi tiêu đề / heading viết hoa toàn bộ về viết thường chữ đầu câu
    filtering.py  bước 3-4  gắn nhãn nhóm, loại bài Europe PMC lạc đề với nhóm, cắt thân bài lạc đề
    dedup.py      bước 5    khử trùng lặp tài liệu và đoạn văn
    chunk.py      bước 6-7  chia đoạn theo mục, chọn đoạn của bài Europe PMC toàn văn
    runner.py     ghép các bước cho một nhóm, tham số (DEFAULTS), báo cáo

Đầu vào: data/<nhóm>/<nguồn>.jsonl (schema chung, xem dental_data/schema.py). Mỗi lần chạy dựng lại toàn bộ
data/<nhóm>/processed/ của nhóm đó; nhóm khác không bị đụng.

Đầu ra (data/<nhóm>/processed/):
    documents.jsonl      tài liệu đã làm sạch, gắn nhãn, lọc
    chunks.jsonl         các đoạn để đưa vào RAG / sinh dữ liệu fine-tune embedding (+ chunks.csv)
    rejected.jsonl       tài liệu bị loại kèm lý do, để rà lại bộ lọc
    process_report.json  tham số và số liệu từng bước của lần chạy

Tham số riêng của nhóm: mục [process] trong config/topics/<nhóm>.toml (xem runner.DEFAULTS).
"""
from .runner import DEFAULTS, add_arguments, process_topic, resolve_params, run

__all__ = ["DEFAULTS", "add_arguments", "process_topic", "resolve_params", "run"]
