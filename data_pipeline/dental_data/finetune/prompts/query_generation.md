# Sinh câu hỏi thủ công (chế độ `manual`)

Dùng khi sinh câu hỏi bằng một LLM trong giao diện chat (Claude, ChatGPT, Gemini, ...) thay vì gọi API.

1. Xuất các chunk chưa có câu hỏi của một nhóm bệnh trong một khoảng số thứ tự (theo `<nhóm>/selection.jsonl`):
   `python -m dental_data.finetune.queries manual-export --group sau-rang --from 1 --to 664 --limit 25`
   -> `data/finetune/manual/pending_<nhóm>_<runner>_<từ>-<đến>.jsonl`
2. Đưa cho LLM: nội dung [query_generation.txt](query_generation.txt) (phần quy tắc) và file pending ở trên, yêu cầu áp
   dụng quy tắc cho **từng** chunk và trả về **một** object JSON, khóa là `id` của chunk, giá trị là danh sách đúng
   `n_questions` câu (trường của từng chunk trong file pending, từ 3 đến 5) theo thứ tự `patient`, `expert`, `keyword`,
   rồi `patient`, `expert` cho câu thứ 4, 5; hoặc `[]` để bỏ qua chunk:

   ```json
   {
     "vinmec-mon-rang-3179#002": ["...", "...", "..."],
     "tamanh-hoi-mieng#004": ["...", "...", "...", "..."],
     "epmc-MED-36243997#004": []
   }
   ```
3. Lưu kết quả thành file `.json` rồi nhập:
   `python -m dental_data.finetune.queries manual-import <file.json> --group sau-rang --generator <tên mô hình>`

`--generator` ghi đúng tên mô hình đã dùng (ví dụ `claude-opus-5-5`, `gpt-5`), để báo cáo được nguồn gốc câu hỏi.
