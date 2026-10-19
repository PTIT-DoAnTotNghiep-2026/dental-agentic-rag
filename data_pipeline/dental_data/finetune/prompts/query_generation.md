# Sinh câu hỏi thủ công (chế độ `manual`)

Dùng khi sinh câu hỏi bằng một LLM trong giao diện chat (Claude, ChatGPT, Gemini, ...) thay vì gọi API.

1. Xuất một nhóm chunk chưa có câu hỏi trong khoảng được giao (số thứ tự theo `selection.jsonl`):
   `python -m dental_data.finetune.queries --corpus <đường dẫn corpus.jsonl> manual-export --from 1 --to 2070 --limit 25`
   -> `<thư mục corpus>/manual/pending_<runner>_<từ>-<đến>.jsonl`
2. Đưa cho LLM: nội dung [query_generation.txt](query_generation.txt) (phần quy tắc) và file pending ở trên, yêu cầu áp
   dụng quy tắc cho **từng** chunk và trả về **một** object JSON, khóa là `id` của chunk, giá trị là danh sách 3 câu theo
   thứ tự `patient`, `expert`, `keyword` (hoặc `[]` để bỏ qua chunk):

   ```json
   {
     "vinmec-mon-rang-3179#002": ["...", "...", "..."],
     "epmc-MED-36243997#004": []
   }
   ```
3. Lưu kết quả thành file `.json` rồi nhập:
   `python -m dental_data.finetune.queries manual-import <file.json> --generator <tên mô hình>`

`--generator` ghi đúng tên mô hình đã dùng (ví dụ `claude-opus-5-5`, `gpt-5`), để báo cáo được nguồn gốc câu hỏi.
