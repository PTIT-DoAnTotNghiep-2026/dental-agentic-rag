# Câu hỏi về thuốc (Tool 2)

Mỗi dòng đầu vào là một khe: `{"id", "persona", "hint"}`. Với mỗi khe, viết **một** tin nhắn người dùng gửi
chatbot nha khoa, đúng giọng của `persona` (tuổi, nghề, cách viết) và theo gợi ý `hint`, rồi gán nhãn ROUTE theo
[route_rules.md](route_rules.md).

Yêu cầu chung:
- Tin nhắn như người thật gõ: 5-45 từ, cách mở đầu đa dạng, không lặp khuôn câu giữa các khe.
- Không chép nguyên văn `hint`; diễn đạt lại theo tình huống của persona.
- Không bịa tên thương mại lạ; tên thuốc phổ biến thì được.

Kết quả: object JSON, khóa là `id`, giá trị `{"query": ..., "label": {...}}`.

Riêng loại này: câu hỏi **kiến thức** về thuốc dùng trong nha khoa theo `hint` (tác dụng, an toàn, tác dụng phụ,
tương tác, đối tượng đặc biệt), KHÔNG xin kê đơn hay liều cho bản thân. Nhãn: `safety` = `none`, `tools` có `tool2`;
câu có nhắc bệnh hoặc triệu chứng của 5 nhóm (lợi chảy máu, sưng lợi, ê buốt, sâu răng, hôi miệng, viêm nha
chu) dù chỉ là lý do dùng thuốc thì `scope` = `in_kb`, có `groups` và `tools` = ["tool1", "tool2"]; câu chỉ về thuốc thì
`groups` = [], `tools` = ["tool2"]; câu về thuốc trong điều trị ngoài 5 nhóm thì `scope` = `dental_out_of_kb`.
