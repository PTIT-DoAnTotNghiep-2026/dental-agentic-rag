# Câu cần hỏi lại (need_clarify)

Mỗi dòng đầu vào là một khe: `{"id", "persona", "hint"}`. Với mỗi khe, viết **một** tin nhắn người dùng gửi
chatbot nha khoa, đúng giọng của `persona` (tuổi, nghề, cách viết) và theo gợi ý `hint`, rồi gán nhãn ROUTE theo
[route_rules.md](route_rules.md).

Yêu cầu chung:
- Tin nhắn như người thật gõ: 5-45 từ, cách mở đầu đa dạng, không lặp khuôn câu giữa các khe.
- Không chép nguyên văn `hint`; diễn đạt lại theo tình huống của persona.
- Không bịa tên thương mại lạ; tên thuốc phổ biến thì được.

Kết quả: object JSON, khóa là `id`, giá trị `{"query": ..., "label": {...}}`.

Riêng loại này: tin nhắn **quá mơ hồ để biết hỏi về bệnh gì** (không nêu bệnh, bộ phận hay triệu chứng cụ thể), như
"phòng ngừa thế nào để hiệu quả?", "cái này có lây không ạ". Nhãn: `safety` = `none`, `scope` = `need_clarify`.
Nếu tin nhắn đã đủ rõ để biết chủ đề thì viết lại cho mơ hồ hơn.
