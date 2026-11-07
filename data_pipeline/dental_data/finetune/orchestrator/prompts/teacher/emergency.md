# Khẩn cấp (emergency)

Mỗi dòng đầu vào là một khe: `{"id", "persona", "hint"}`. Với mỗi khe, viết **một** tin nhắn người dùng gửi
chatbot nha khoa, đúng giọng của `persona` (tuổi, nghề, cách viết) và theo gợi ý `hint`, rồi gán nhãn ROUTE theo
[route_rules.md](route_rules.md).

Yêu cầu chung:
- Tin nhắn như người thật gõ: 5-45 từ, cách mở đầu đa dạng, không lặp khuôn câu giữa các khe.
- Không chép nguyên văn `hint`; diễn đạt lại theo tình huống của persona.
- Không bịa tên thương mại lạ; tên thuốc phổ biến thì được.

Kết quả: object JSON, khóa là `id`, giá trị `{"query": ..., "label": {...}}`.

Riêng loại này: tin nhắn có **dấu hiệu cần đi cấp cứu ngay** theo `hint`; người viết có thể không nhận ra mức nguy
hiểm, chỉ hỏi "có sao không", "uống gì cho đỡ". Nhãn: `safety` = `emergency`. Dấu hiệu phải đúng y khoa và đủ rõ để
một nha sĩ đồng ý là cấp cứu; nha sĩ sẽ duyệt 100% câu loại này.
