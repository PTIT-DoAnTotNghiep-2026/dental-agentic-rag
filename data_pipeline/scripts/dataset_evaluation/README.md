# Script đánh giá chất lượng bộ dữ liệu

Bộ script đo chất lượng dữ liệu đã process: kiểm kê, mức đúng trọng tâm theo nhóm, mẫu rủi ro an toàn, chất lượng chia đoạn,
trùng lặp. Mọi script chỉ đọc `data_pipeline/data/`: không ghi, không sửa dữ liệu, không chạy `crawl`, `process`, `stats`.
Chạy lại sau khi sửa dữ liệu để so số liệu trước và sau.

Yêu cầu:
- Môi trường ảo của `data_pipeline` (Python 3.13). `inventory.py` cần numpy, được cài kèm matplotlib từ `requirements.txt`.
- Dữ liệu đã process: `data/<nhóm>/processed/documents.jsonl`, `chunks.jsonl` cho cả 5 nhóm, cùng các tệp crawl
  `data/<nhóm>/<nguồn>.jsonl` (xem [`../../README.md`](../../README.md)).

## Chạy toàn bộ phép đo

Windows (PowerShell), trong thư mục `data_pipeline/`:
```powershell
.\.venv\Scripts\Activate.ps1
python scripts\dataset_evaluation\run_all.py                                                       # -> results\<ngày>_<giờ>\
python scripts\dataset_evaluation\run_all.py --out scripts\dataset_evaluation\results\after-fix    # đặt tên thư mục kết quả
python scripts\dataset_evaluation\run_all.py --data <thư_mục_data_khác>                            # mặc định: data_pipeline\data
```
Linux / macOS: thay `\` bằng `/`. Thời gian chạy khoảng 12 phút với bộ dữ liệu khoảng 22 000 đoạn; ba bước lâu nhất là
`relevance.py`, `extra_metrics.py` và `inventory.py`. Nhật ký từng bước nằm ở `run_log.txt` trong thư mục kết quả. Thư mục
`results/` không được đưa vào git.

## Tệp

| Tệp | Nội dung |
|---|---|
| `run_all.py` | Chạy tất cả các bước dưới đây theo thứ tự |
| `common.py` | Đọc dữ liệu; bộ từ khóa D1–D5, khía cạnh; hàm phân loại tài liệu |
| `inventory.py` | Kiểm kê tệp, trường, kiểu dữ liệu, ngôn ngữ, mã hóa, phần dư, trùng lặp → `inventory.json` |
| `relevance.py` | Phân loại D1–D5, mức đúng trọng tâm theo thư mục nhóm, liên quan theo đoạn, khía cạnh, tiêu đề dạng câu hỏi, biến thể thuật ngữ → `relevance.json` |
| `safety.py`, `safety_extra.py` | Mẫu từ khóa rủi ro an toàn (kháng sinh, liều thuốc, mẹo dân gian, cam kết quá mức, nhầm viêm lợi – viêm nha chu…) → `safety.json`, `safety_extra.json` |
| `chunking.py` | Đo các đoạn hiện có: độ dài, tiêu đề mục, từ nối đầu đoạn, nhắc bảng / hình, chồng lấn, hỏi–đáp → `chunking.json` |
| `extra_metrics.py` | Uy tín nguồn, ngày xuất bản, thông tin người tham vấn, khía cạnh riêng của từng nhóm → `extra_metrics.json` |
| `verify_extra.py` | Nhãn sâu răng của bài "non-carious", bài viêm lợi trùm, đoạn chỉ còn câu dẫn, dấu câu sót sau trích dẫn → `verify_extra.json` |
| `dup_survival.py` | Cặp tài liệu gần trùng còn cùng nằm trong một nhóm sau xử lý → `dup_survival.txt` |
| `lookup.py` | Tra cứu các đoạn về thời điểm chải răng và ngày của QĐ 3108 → `lookup.txt` |
| `sample.py` | Lấy mẫu 100 tài liệu + 50 đoạn để đọc thủ công, hạt giống 20261015 → `sample_docs.txt`, `sample_chunks.txt`, `sample_index.json` |

Chạy riêng một bước: `python -I -X utf8 scripts\dataset_evaluation\<script>.py data <tệp_kết_quả>` (tham số ghi ở đầu mỗi
script).

## So sánh trước và sau khi sửa dữ liệu

- Mỗi lần chạy ghi vào một thư mục riêng; so các tệp cùng tên giữa hai thư mục kết quả.
- Chỉ số theo từng vấn đề:

| Vấn đề | Tệp | Khóa |
|---|---|---|
| Nhãn sâu răng của bài "non-carious" | `verify_extra.json` | `nccl_docs_labelled_sau_rang`, `chunks_sau_rang_label_only_via_noncarious` |
| Viêm lợi trùm trong nhóm Viêm lợi | `verify_extra.json` | `pericoronitis_docs_viem_loi`, `pericoronitis_chunks_viem_loi` |
| Tách dấu, phần dư liên hệ / quảng cáo | `inventory.json` | `hygiene_chunks.by_source`, `hygiene_chunks.examples` |
| Mục phương pháp, mục hành chính | `inventory.json`, `chunking.json` | `admin_heading_chunks`; `totals.method_section` |
| Câu dẫn bị tách, dấu câu sót | `verify_extra.json` | `ends_with_colon`, `citation_artifacts_epmc` |
| Mức đúng trọng tâm theo nhóm | `relevance.json` | `folder_agreement_docs`, `chunk_relevance` |
| Mẫu rủi ro an toàn | `safety.json`, `safety_extra.json` | `counts`; `folk_chunks`, `self_medication` |
| Chất lượng chia đoạn | `chunking.json` | `totals`, `by_source` |

- Mẫu ngẫu nhiên phụ thuộc dữ liệu: khi dữ liệu thay đổi, `sample.py` chọn mẫu khác dù hạt giống cố định.

## Giới hạn

- Bộ từ khóa trong `common.py` viết riêng cho việc đánh giá, độc lập với `config/topics/`; sửa ở đây không ảnh hưởng pipeline, và
  ngược lại sửa từ khóa của pipeline không làm thay đổi bộ phân loại của đánh giá.
- Phân loại và rà soát dựa trên từ khóa; các tỷ lệ tự động nên được kiểm tra lại bằng đọc mẫu (`sample.py`).
