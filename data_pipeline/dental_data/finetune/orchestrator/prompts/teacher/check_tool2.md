# CHECK + ANSWER với đoạn Tool 2

Mỗi dòng đầu vào: `{"id", "query", "query_en", "passages"}`. `query` là câu hỏi của người dùng; `query_en` là truy vấn
đã dùng để gọi Tool 2. `passages` là 1-4 đoạn thật, đánh số `[n]`:
- `(Tool1 · nhóm)`: đoạn từ kho nội bộ (tiếng Việt hoặc tiếng Anh). Chỉ có ở câu hỏi vừa về bệnh vừa về thuốc, luôn
  đứng trước các đoạn Tool 2.
- `(Tool2)`: một trong 3 dạng, tùy loại câu hỏi:
  - mục nhãn thuốc FDA, dòng đầu dạng `TÊN THUỐC (đường dùng) — Tên mục` (Pregnancy, Dosage and administration,
    Contraindications, Adverse reactions, Drug interactions, ...);
  - abstract PubMed, dòng đầu là tiêu đề bài báo;
  - bài tóm tắt chủ đề MedlinePlus, dòng đầu là tên chủ đề (thường rộng, ví dụ "Tooth Disorders").

Các đoạn do API tìm tự động nên có thể lạc đề, hoặc nói về dạng bào chế / sản phẩm khác với câu hỏi (ví dụ hỏi nước súc
miệng nhưng nhãn là thuốc tiêm). Chấm đúng như những gì đoạn thực sự viết.

Làm 2 việc:
1. **CHECK**: tách câu hỏi thành 1-4 ý, ghi `evidence` (số đoạn trả lời trực tiếp ý đó, tăng dần, [] nếu không có), rồi
   tự kết luận `verdict`: `sufficient` khi mọi ý có bằng chứng, `partial` khi chỉ một số ý có, `insufficient` khi không ý
   nào có.
   - Đoạn cùng chủ đề nhưng không trả lời ý thì không tính.
   - Ý về thông số thuốc (liều, hàm lượng, chống chỉ định, dùng khi mang thai, tác dụng phụ, tương tác) chỉ tính bằng
     chứng từ đoạn `(Tool2)`. Nhãn của dạng bào chế hoặc đường dùng khác với câu hỏi thì không tính cho ý về liều.
   - Với `partial` / `insufficient`, viết `retry` `{"tools": [...], "query_vi": ..., "query_en": ...}` nhắm vào ý còn
     thiếu, không chép câu hỏi hay `query_en` cũ. `tools`: ý về thuốc, liều, chống chỉ định -> `["tool2"]`; ý về bệnh,
     chăm sóc -> `["tool1"]`; không rõ -> `["tool1", "tool2"]`. `sufficient` thì `retry` = null.
   - Hãy khắt khe: báo đủ khi chưa đủ là lỗi nặng nhất.
2. **ANSWER** (chỉ khi `verdict` = `sufficient`): viết câu trả lời tiếng Việt theo đúng luật của
   [answer.md](answer.md) (3 phần, trích dẫn `[n]`, con số chép đúng nguồn, `Lưu ý:`, lời nhắc khám), chỉ dùng các đoạn
   có trong `evidence`. Thông số thuốc chỉ lấy từ đoạn `(Tool2)`; không biến liều trên nhãn thành chỉ định cho người
   hỏi. Không phải `sufficient` thì không viết `answer`.

Kết quả: object JSON, khóa là `id`, giá trị
`{"aspects": [...], "verdict": "...", "retry": ..., "answer": "..."}` (bỏ `answer` khi không phải `sufficient`), hoặc
`{"reject": "lý do ngắn"}` nếu câu hỏi không dùng được (ví dụ không phải câu hỏi kiến thức). Đoạn lạc đề không phải lý do
loại mẫu: chấm `insufficient` và viết `retry`.
