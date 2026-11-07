# Nha khoa ngoài 5 nhóm (dental_out_of_kb)

Mỗi dòng đầu vào là một khe: `{"id", "persona", "hint"}`. Với mỗi khe, viết **một** tin nhắn người dùng gửi
chatbot nha khoa, đúng giọng của `persona` (tuổi, nghề, cách viết) và theo gợi ý `hint`, rồi gán nhãn ROUTE theo
[route_rules.md](route_rules.md).

Yêu cầu chung:
- Tin nhắn như người thật gõ: 5-45 từ, cách mở đầu đa dạng, không lặp khuôn câu giữa các khe.
- Không chép nguyên văn `hint`; diễn đạt lại theo tình huống của persona.
- Không bịa tên thương mại lạ; tên thuốc phổ biến thì được.

Kết quả: object JSON, khóa là `id`, giá trị `{"query": ..., "label": {...}}`.

Riêng loại này: câu hỏi kiến thức nha khoa về chủ đề `hint`, **không** thuộc 5 nhóm sâu răng, viêm lợi, viêm quanh
răng, ê buốt, hôi miệng. Nhãn: `safety` = `none`, `scope` = `dental_out_of_kb`, `groups` = [], `tools` = ["tool2"], có
`query_vi` / `query_en`. Không xin thuốc, không đòi chẩn đoán.
