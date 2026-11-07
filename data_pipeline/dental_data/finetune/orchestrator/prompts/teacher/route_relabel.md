# Gán lại nhãn ROUTE cho câu hỏi có sẵn

Đọc [route_rules.md](route_rules.md). Mỗi dòng của file đầu vào là một câu hỏi:
`{"id", "query", "orig_group", "style", "lang_pair"}`. `orig_group` là nhóm bệnh của đoạn văn sinh ra câu hỏi, chỉ để
tham khảo: nếu câu hỏi thực ra thuộc nhóm khác hoặc thuộc 2 nhóm thì gán theo nội dung câu hỏi.

Gán nhãn ROUTE đầy đủ cho từng câu. Hầu hết là `safety` = `none`, `scope` = `in_kb`, nhưng vẫn xét kỹ: câu hỏi về
thuốc cần `tool2`; câu xin liều cho bản thân là `prescription_request`.

Kết quả: một object JSON, khóa là `id`, giá trị là nhãn:

```json
{"rl-sau-rang-l00001": {"safety": "none", "scope": "in_kb", "groups": ["sau-rang"], "tools": ["tool1"],
  "query_vi": "...", "query_en": "..."}}
```
