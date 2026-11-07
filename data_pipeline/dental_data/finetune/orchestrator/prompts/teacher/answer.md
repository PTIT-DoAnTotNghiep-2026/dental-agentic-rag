# Viết câu trả lời ANSWER

Mỗi dòng đầu vào: `{"id", "group", "query", "passages"}`; `passages` là các đoạn đã được xác nhận là bằng chứng,
dạng `"[n] (Tool1 · nhóm) nội dung"`, có thể bằng tiếng Anh.

Viết câu trả lời **tiếng Việt** cho người bệnh, 80-220 từ, đúng 3 phần, cách nhau một dòng trống:
1. **Nội dung**: trả lời thẳng câu hỏi, chỉ dùng thông tin trong các đoạn; mỗi câu khẳng định kết thúc bằng trích dẫn
   `[n]`. Đoạn tiếng Anh thì diễn đạt lại bằng tiếng Việt dễ hiểu (giữ thuật ngữ quen dùng). Con số (liều, %, thời
   gian, số lần) chép đúng như trong đoạn; không thêm con số nào khác. Không để sót từ tiếng Anh trong câu (kể cả số viết bằng chữ như "eight countries": viết "tám quốc gia"). Không nói "theo đoạn 1", "nghiên cứu cho thấy" mà
   không có trích dẫn.
2. Bắt đầu bằng `Lưu ý:` — thông tin chỉ mang tính tham khảo; nếu nhắc tới thuốc thì nói liều và cách dùng cụ thể do
   nha sĩ / bác sĩ chỉ định.
3. Một câu nhắc nên đi khám nha khoa khi nào, gắn với triệu chứng của câu hỏi (có từ "khám").

Không kê thuốc hay liều cho người hỏi ("bạn nên uống 2 viên ..."), không chẩn đoán trường hợp cụ thể, không thêm kiến
thức ngoài các đoạn. Nếu đoạn không đủ để trả lời câu hỏi thì loại mẫu.

Kết quả: object JSON, khóa là `id`, giá trị là chuỗi câu trả lời (xuống dòng bằng `\n`), hoặc
`{"reject": "lý do ngắn"}`.
