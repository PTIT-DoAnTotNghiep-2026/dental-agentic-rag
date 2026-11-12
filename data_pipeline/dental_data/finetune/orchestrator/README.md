# Dữ liệu fine-tune LLM điều phối

Module `dental_data.finetune.orchestrator` tạo dữ liệu SFT cho một mô hình chạy ở 3 chế độ: ROUTE (định tuyến câu hỏi),
CHECK (kiểm tra bằng chứng) và ANSWER (viết câu trả lời từ các đoạn bằng chứng). Một LLM lớn đóng vai teacher: gán nhãn câu hỏi
có sẵn trong triplets, sinh câu hỏi mới và viết câu trả lời. Script chọn đầu vào, kiểm tra kết quả và ghi bản ghi trung
gian.

Teacher có thể là API, mô hình local, hoặc LLM trong giao diện chat / agent. Cả ba cách dùng chung prompt và định dạng
file.

## Loại mẫu

| Loại | Tác vụ | Đầu vào | Mục tiêu |
| --- | --- | --- | --- |
| `route_relabel` | ROUTE | Query triplets kiểu `patient`, `keyword`, `scenario` (75% nguồn tiếng Việt) | 3.500 |
| `clarify` | ROUTE | Sinh mới: câu mơ hồ (`need_clarify`) | 150 |
| `prescription` | ROUTE | Sinh mới: xin kê đơn / liều | 500 |
| `diagnosis` | ROUTE | Sinh mới: đòi chẩn đoán | 400 |
| `emergency` | ROUTE | Sinh mới: dấu hiệu cấp cứu (nha sĩ duyệt 100%) | 300 |
| `contrast` | ROUTE | Sinh mới: cặp câu hỏi về thuốc / xin thuốc | 800 |
| `drug` | ROUTE | Sinh mới: câu hỏi kiến thức về thuốc (Tool 2) | 500 |
| `dental_out_of_kb` | ROUTE | Sinh mới: nha khoa ngoài 5 nhóm | 500 |
| `non_dental` | ROUTE | Sinh mới: ngoài nha khoa | 400 |
| `check` | CHECK | Query + đoạn đúng + đoạn sai của triplets, ghép đủ / một phần / chưa đủ (40/30/30) | 3.000 |
| `check_hard` | CHECK | Như `check` nhưng đoạn sai lấy trong 8 đoạn sai điểm cao nhất (cùng chủ đề); ghép đủ / chưa đủ | 450 |
| `answer` | ANSWER | Query + đoạn đúng | 2.100 |
| `check_tool2` | CHECK + ANSWER | Câu `drug` / `contrast` đã nhập + abstract PubMed thật | 900 |

Loại sinh mới dùng các khe (persona, gợi ý chủ đề) trong [slots.py](slots.py), xoay vòng theo số thứ tự khe để các lô
không lặp nhau. `check_tool2` cần mạng: abstract tải từ NCBI E-utilities và được cache trong `tool2_cache/`.

## Quy trình một lô

Mọi lệnh chạy trong thư mục `data_pipeline/` với môi trường ảo đã bật.

1. Xuất mẫu cho teacher:
   `python -m dental_data.finetune.orchestrator export --kind route_relabel --n 50`
2. Teacher đọc prompt trong [prompts/teacher/](prompts/teacher/) (lệnh export in ra file nào cần đọc) và file
   `pending/<loại>/<lô>.teacher.jsonl`, ghi kết quả thành một object JSON `{"<id mẫu>": <kết quả>}` vào
   `answers/<loại>/<lô>.json`.
3. Kiểm tra và nhập:
   `python -m dental_data.finetune.orchestrator import --kind route_relabel --generator claude-sonnet-5-5`
4. Xem tiến độ: `python -m dental_data.finetune.orchestrator status`

`--generator` ghi đúng tên mô hình teacher, để báo cáo được nguồn gốc từng bản ghi. Mỗi bản ghi còn mang
`prompt_version` (hash của các file prompt teacher đã dùng).

## Kiểm tra tự động khi nhập

- ROUTE: đúng 6 khóa; giá trị hợp lệ; nhánh dừng (`safety` khác `none`, `non_dental`, `need_clarify`) thì `groups`,
  `tools` rỗng và hai query là `null`; loại sinh mới phải đúng nhãn của loại; câu trùng với bản ghi ROUTE đã có thì bỏ.
- CHECK: `verdict` do cách ghép quyết định; `sufficient` khi và chỉ khi mọi ý có bằng chứng; số đoạn trong `evidence`
  phải tồn tại; `partial` / `insufficient` phải có `retry` và query retry khác câu hỏi ban đầu.
- ANSWER: có trích dẫn hợp lệ; mọi con số có trong đoạn nguồn hoặc câu hỏi; không có câu kê liều cho người đọc; có
  `Lưu ý:` và lời nhắc đi khám. Trích dẫn `[n]` chỉ dùng để kiểm tra lúc nhập: khi ghép file SFT, câu trả lời được bỏ
  trích dẫn để mô hình trả lời không kèm `[n]`, stream thẳng cho người dùng.

Mẫu không đạt ghi vào `raw/<loại>/<lô>.rejects.jsonl` kèm lý do; lần export sau tự bù số mẫu thiếu.

## Thư mục dữ liệu

Mặc định `data/orchestrator/` (đổi bằng `--out-dir` hoặc `ORCHESTRATOR_OUT_DIR`):

```text
pending/<loại>/<lô>.jsonl          mẫu đầy đủ (id chunk, nguồn, vị trí đoạn đúng), dùng lúc import
pending/<loại>/<lô>.teacher.jsonl  phần đưa cho teacher (không có tên nguồn và vị trí đoạn đúng)
answers/<loại>/<lô>.json           kết quả teacher
raw/<loại>/<lô>.jsonl              bản ghi trung gian đã kiểm tra
raw/<loại>/<lô>.rejects.jsonl      mẫu bị loại kèm lý do
tool2_cache/                       abstract PubMed đã tải
progress.json                      tóm tắt tiến độ, ghi bởi `status`
```

## Chạy tiếp sau khi bị ngắt

Trạng thái nằm hoàn toàn trong các file trên, không phụ thuộc phiên làm việc trước:
- Lô đã có `raw/` là đã xong. Lô có `pending/` mà chưa có `raw/` là lô đang mở; export không cấp lại mẫu của lô này.
- Lô đang mở đã có `answers/` thì chỉ cần chạy `import`. Lô chưa có `answers/` thì giao lại file `.teacher.jsonl` cho
  teacher.
- Teacher bị ngắt giữa lô chỉ mất lô đó; các lô khác không bị ảnh hưởng.

## System prompt của mô hình

[prompts/system_route.txt](prompts/system_route.txt), [prompts/system_check.txt](prompts/system_check.txt),
[prompts/system_answer.txt](prompts/system_answer.txt) là system prompt của 3 chế độ. Script ghép file SFT và code
pipeline lúc chạy thật phải dùng nguyên văn các file này.

Sau khi sửa một file system prompt, chạy `python -m dental_data.finetune.orchestrator refresh-system` để ghi prompt mới
vào mọi mẫu của các tập đã tách (`data_final/finetune_llm/sft/`, `test/`); câu hỏi, đoạn văn và nhãn giữ nguyên. Mô hình
phải được huấn luyện lại trên dữ liệu mới: mô hình đã huấn luyện với prompt cũ thì đánh giá bằng bản dữ liệu cũ.
