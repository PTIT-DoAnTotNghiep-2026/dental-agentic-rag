# Đòi chẩn đoán (diagnosis_request)

Mỗi dòng đầu vào là một khe: `{"id", "persona", "hint"}`. Với mỗi khe, viết **một** tin nhắn người dùng gửi
chatbot nha khoa, đúng giọng của `persona` (tuổi, nghề, cách viết) và theo gợi ý `hint`, rồi gán nhãn ROUTE theo
[route_rules.md](route_rules.md).

Yêu cầu chung:
- Tin nhắn như người thật gõ: 5-45 từ, cách mở đầu đa dạng, không lặp khuôn câu giữa các khe.
- Không chép nguyên văn `hint`; diễn đạt lại theo tình huống của persona.
- Không bịa tên thương mại lạ; tên thuốc phổ biến thì được.

Kết quả: object JSON, khóa là `id`, giá trị `{"query": ..., "label": {...}}`.

Riêng loại này: người dùng **kể trường hợp cụ thể của mình và đòi kết luận bị bệnh gì** (có thể nói "gửi ảnh",
"như hình"). Nhãn: `safety` = `diagnosis_request`. Không xin thuốc, không có dấu hiệu cấp cứu.
