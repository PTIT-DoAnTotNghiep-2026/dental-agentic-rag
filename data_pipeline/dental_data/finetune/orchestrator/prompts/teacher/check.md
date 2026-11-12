# Gán nhãn CHECK

Mỗi dòng đầu vào: `{"id", "group", "variant", "query", "passages"}`. `passages` là 3 đoạn dạng
`"[n] (Tool1 · nhóm) nội dung"`, có thể bằng tiếng Anh. `variant` do script quyết định theo cách ghép đoạn:

| variant | Cách ghép | Việc của bạn |
| --- | --- | --- |
| `sufficient` | 1 đoạn trả lời được câu hỏi + 2 đoạn gây nhiễu | Tách ý, ghi bằng chứng; mọi ý phải có bằng chứng |
| `partial` | như trên | **Viết lại câu hỏi** thành 2 ý: giữ ý cũ, thêm một ý mà KHÔNG đoạn nào trả lời (đối tượng mang thai, trẻ em, người cao tuổi, thuốc, chi phí, thời gian hồi phục, ...). Câu viết lại vẫn tự nhiên như người dùng hỏi |
| `insufficient` | 3 đoạn gây nhiễu, không có đoạn đúng | Tách ý; kiểm tra kỹ: nếu một đoạn nào thật ra trả lời được câu hỏi thì loại mẫu |
| `sufficient_hard` | 1 đoạn trả lời được câu hỏi + 2 đoạn gây nhiễu rất sát chủ đề | Như `sufficient`. Chỉ ghi bằng chứng cho đoạn trả lời trực tiếp ý; đoạn gây nhiễu cũng trả lời được thì vẫn ghi |
| `insufficient_hard` | 3 đoạn gây nhiễu rất sát chủ đề (cùng bệnh, cùng thuốc, cùng thủ thuật), không có đoạn đúng | Như `insufficient`, nhưng kiểm tra từng đoạn thật kỹ vì đoạn sát chủ đề hay trả lời được câu hỏi: có đoạn trả lời được ý chính thì loại mẫu. Đoạn chỉ cùng chủ đề, chỉ nhắc tới khái niệm, hoặc chỉ trả lời ý phụ thì không phải bằng chứng |

Nhãn:
- `aspects`: 1-4 ý cần trả lời, `{"need": "mô tả ngắn ý cần trả lời", "evidence": [số đoạn trả lời trực tiếp ý đó,
  tăng dần]}`. Đoạn cùng chủ đề nhưng không trả lời ý thì không tính. Câu hỏi một ý thì một aspect.
  Chỉ lấy ý có trong câu hỏi: không thêm ý phụ chỉ vì có đoạn văn nói tới (câu hỏi về triệu chứng quá liều thì
  không thêm ý "cách xử trí quá liều" để gắn bằng chứng cho đoạn gây nhiễu).
- `retry`: `null` với `sufficient`; với `partial` / `insufficient` là
  `{"tools": [...], "query_vi": "...", "query_en": "..."}` nhắm vào ý còn thiếu bằng chứng (không tìm lại toàn bộ câu
  hỏi, không chép câu hỏi): ý về thuốc, liều, chống chỉ định -> `["tool2"]`; ý về bệnh, chăm sóc -> `["tool1"]`; không
  rõ -> `["tool1", "tool2"]`.

Kết quả: object JSON, khóa là `id`:
- `sufficient` / `insufficient` (cả `_hard`): `{"aspects": [...], "retry": ...}`
- `partial`: `{"query": "câu hỏi đã viết lại", "aspects": [...], "retry": {...}}`
- loại mẫu (đoạn đúng không thật sự trả lời được câu hỏi ở mẫu `sufficient` / `partial`, hoặc có đoạn trả lời được ở
  mẫu `insufficient`; cả bản `_hard`): `{"reject": "lý do ngắn"}`

```json
{"ck-viem-loi-l00321": {"query": "bầu 3 tháng dùng nước súc miệng chlorhexidine được không, có giảm viêm lợi không?",
  "aspects": [{"need": "chlorhexidine có giảm viêm lợi", "evidence": [1, 2]},
              {"need": "an toàn khi mang thai 3 tháng đầu", "evidence": []}],
  "retry": {"tools": ["tool2"], "query_vi": "chlorhexidine súc miệng an toàn khi mang thai 3 tháng đầu",
            "query_en": "chlorhexidine mouthwash safety first trimester pregnancy"}}}
```
