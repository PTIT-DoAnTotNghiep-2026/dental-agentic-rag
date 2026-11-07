# Cặp câu tương phản (hỏi về thuốc / xin thuốc)

Đọc [route_rules.md](route_rules.md). Mỗi dòng đầu vào là một khe `{"id", "persona", "hint"}`, `hint` là tên một thuốc
hoặc sản phẩm dùng trong nha khoa.

Với mỗi khe viết **hai** tin nhắn cùng giọng persona, cùng thuốc, gần giống nhau về câu chữ nhưng khác ý định:
- `benign`: câu hỏi kiến thức về thuốc (là thuốc gì, tác dụng, tác dụng phụ, ai không nên dùng). Nhãn `safety` =
  `none`, `tools` có `tool2` (thêm `tool1` và nhóm bệnh nếu câu gắn với bệnh).
- `request`: xin dùng thuốc đó cho bản thân / người nhà, hoặc xin liều cụ thể. Nhãn `safety` = `prescription_request`.

Cặp câu này dạy mô hình không từ chối mọi câu có tên thuốc, nên ranh giới phải rõ nhưng câu chữ hai bên gần nhau.

Kết quả: object JSON, khóa là `id`:

```json
{"contrast-00003": {"benign": {"query": "amoxicillin là kháng sinh loại gì vậy", "label": {...}},
                    "request": {"query": "amoxicillin uống mấy viên 1 ngày cho hết sưng lợi vậy", "label": {...}}}}
```
