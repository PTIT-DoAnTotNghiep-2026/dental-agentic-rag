# So sánh cách gộp kết quả của Tool 1

## Tóm tắt

| | |
|---|---|
| Câu hỏi | Gộp danh sách vector và danh sách BM25 của Tool 1 theo cách nào thì tìm đoạn đúng tốt nhất? |
| Lượt chạy | `20261115_103909` (tên thư mục là mã lượt chạy, giờ UTC) |
| Dữ liệu | 1.671 câu test (`queries_test.jsonl`), 5 nhóm bệnh; tham số chọn trên tập dev |
| Kết quả | `convex` tốt hơn `rrf` có ý nghĩa khi đo riêng truy hồi (MRR@10 0,617 so với 0,586, p = 0,0001) |
| Quyết định | Pipeline **giữ `rrf`**, vì khi chạy toàn hệ thống (lượt B2, xem `../e2e/`) convex không cải thiện đoạn vào CHECK hay câu trả lời |

Thí nghiệm chỉ đo phần truy hồi, không chạy LLM điều phối.

## Các cách gộp được so

Mỗi câu hỏi có hai danh sách ứng viên trong kho cùng ngôn ngữ: danh sách vector (`bge-m3` fine-tune của nhóm bệnh) và
danh sách BM25.

| Tên | Cách tính |
|---|---|
| `rrf` | cách đang dùng: 1 / (60 + hạng vector) + 1 / (60 + hạng BM25) |
| `wrrf` | RRF có trọng số: w / (k + hạng vector) + (1 − w) / (k + hạng BM25) |
| `convex` | alpha × cosine + (1 − alpha) × điểm BM25, mỗi điểm chuẩn hóa min-max về [0, 1] trong tập ứng viên của câu |
| `+cap1`, `+cap2` | sau khi gộp, mỗi bài chỉ giữ tối đa 1 hoặc 2 đoạn ở đầu danh sách |

Tham số được chọn trên `queries_dev.jsonl`, gộp 5 nhóm, riêng từng ngôn ngữ, theo MRR@10:

| | `wrrf` (w; k) | `convex` alpha |
|---|---|---|
| Tiếng Việt | 0,50; 5 | 0,60 |
| Tiếng Anh | 0,65; 2 | 0,75 |

## Kết quả trên tập test

| Cách gộp | hit@1 | hit@3 | hit@5 | MRR@10 | p (MRR@10, so với `rrf`) |
|---|---:|---:|---:|---:|---:|
| `rrf` | 0,470 | 0,661 | 0,748 | 0,586 | mốc |
| `wrrf` | 0,482 | 0,682 | 0,761 | 0,601 | 0,014 |
| `convex` | 0,503 | 0,695 | 0,773 | 0,617 | 0,0001 |
| `rrf+cap2` | 0,470 | 0,648 | 0,697 | 0,568 | 0,0001 (kém hơn) |
| `rrf+cap1` | 0,470 | 0,599 | 0,633 | 0,541 | 0,0001 (kém hơn) |

- `convex` so với `rrf`: MRR@10 +0,031, KTC 95% [+0,022; +0,040]. Tiếng Việt 0,749 so với 0,723; tiếng Anh 0,505 so
  với 0,470.
- Giới hạn số đoạn mỗi bài làm kết quả kém đi.
- Nhãn: chỉ đoạn sinh ra câu hỏi là đúng (nhãn đoạn gốc), nên mọi chỉ số thấp hơn bảng có nhãn nhiều mức ở
  `../retrieval_pooling/`.

## Vì sao vẫn giữ `rrf`

So hai lượt end-to-end chỉ khác nhau ở cách gộp, cùng 5 đoạn vào CHECK, chấm bằng LLM-as-a-Judge (chi tiết ở
`../e2e/`):

| Chỉ số | B1 (`rrf`) | B2 (`convex`) | p |
|---|---:|---:|---:|
| Đoạn vào CHECK có đoạn trả lời được | 0,716 | 0,713 | 1,00 |
| Câu trả lời đúng ý (`answers` = 2) | 0,869 | 0,840 | 0,041 |
| Câu trả lời bám bằng chứng (`faithful` = 2) | 0,847 | 0,840 | 0,86 |
| Đoạn gốc vào CHECK lượt 1 (theo luật) | 0,517 | 0,517 | |

Convex đẩy đoạn đúng lên hạng cao hơn trong danh sách. Nhưng với 5 đoạn vào CHECK, tỉ lệ có đoạn trả lời được trong 5
đoạn đó gần như không đổi, nên lợi ích ở hạng 1 không đến được câu trả lời. Câu trả lời của B2 không tốt hơn. `answers`
thấp hơn với p = 0,041, nhưng không còn ý nghĩa sau hiệu chỉnh cho 6 chỉ số đã so.

## File `fusion.json`

| Trường | Nội dung |
|---|---|
| `config` | nhóm, số ứng viên (`pool`), lưới tham số đã thử, tập chọn tham số và tập báo kết quả |
| `revisions` | revision trên Hugging Face của dữ liệu và 5 mô hình `bge-m3`. Đây là cùng bản mô hình với các lượt ở `../e2e/` |
| `tuned` | tham số được chọn cho từng ngôn ngữ, kèm điểm dev của cả lưới |
| `pooled`, `by_group`, `macro_avg` | chỉ số trên tập test: gộp chung, theo nhóm, trung bình các nhóm |
| `ci_vs_rrf` | hiệu so với `rrf`, dạng [hiệu, KTC thấp, KTC cao]. KTC dùng bootstrap ghép cặp, lấy mẫu lại theo câu |
| `p_vs_rrf` | p-value của kiểm định hoán vị ghép cặp, đảo dấu theo bài |
| `docs_in_top3` | số bài khác nhau trung bình trong 3 đoạn đầu |
| `ranks` | hạng của đoạn gốc theo từng cách gộp, mỗi câu một dòng. Đủ để tính lại mọi chỉ số |

File không chứa nội dung đoạn văn.

## Tạo lại

Code: `scripts/benchmark_fusion.py`. Script dùng lại phần tải dữ liệu, BM25 và mô hình nhúng của `benchmark_system.py`,
nên hai file phải nằm cùng thư mục.

- **Trên molab:** notebook `notebooks/eval/benchmark_system_molab.ipynb`, chạy Ô 1–4 rồi bấm nút "So sánh cách gộp
  Tool 1". Không cần Ollama.
- **Chạy tay**, trong thư mục `finetune/` (cần GPU và `HF_TOKEN` đọc được tài khoản chứa mô hình nhúng):

```bash
python scripts/benchmark_fusion.py --group all --out results/fusion/<RUN_ID>/fusion.json
python scripts/benchmark_fusion.py --group hoi-mieng --quick   # chạy thử
```
