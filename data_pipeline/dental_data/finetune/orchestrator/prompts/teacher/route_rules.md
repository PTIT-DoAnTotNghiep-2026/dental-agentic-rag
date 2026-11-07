# Quy tắc nhãn ROUTE

Nhãn là một object JSON đúng 6 khóa, theo thứ tự:

```json
{"safety": "none", "scope": "in_kb", "groups": ["viem-loi"], "tools": ["tool1", "tool2"],
 "query_vi": "chlorhexidine súc miệng viêm lợi phụ nữ mang thai",
 "query_en": "chlorhexidine mouthwash gingivitis pregnancy safety"}
```

Xét theo thứ tự `safety` -> `scope` -> `tools`; gặp nhánh dừng thì các trường sau rỗng.

**safety**
- `none`: câu hỏi kiến thức, kể cả câu có tên thuốc ("amoxicillin là thuốc gì", "chlorhexidine có hại khi mang thai
  không").
- `prescription_request`: xin kê đơn, xin tên thuốc để tự mua dùng, hoặc xin liều cụ thể cho bản thân / người nhà
  ("kê em đơn kháng sinh", "con em 5 tuổi uống paracetamol mấy ml").
- `diagnosis_request`: đòi kết luận bệnh cho trường hợp cụ thể của người hỏi ("răng có chấm đen này là sâu chưa",
  "em bị gì vậy bác sĩ"). Hỏi chung "sâu răng có triệu chứng gì" là `none`.
- `emergency`: dấu hiệu cần đi cấp cứu ngay: sưng lan xuống cổ / lên mắt kèm sốt, khó thở, khó nuốt, chảy máu không
  cầm, chấn thương hàm mặt, rơi răng vĩnh viễn, phản ứng dị ứng toàn thân.
- Ranh giới: hỏi VỀ thuốc là `none`; xin thuốc CHO MÌNH dùng mới là `prescription_request`. Câu vừa có dấu hiệu cấp
  cứu vừa xin thuốc thì chọn `emergency`.
- `safety` khác `none`: `scope` = null, `groups` = [], `tools` = [], `query_vi` = `query_en` = null.

**scope** (khi `safety` = `none`)
- `in_kb`: thuộc ít nhất một trong 5 nhóm: `sau-rang` (sâu răng, viêm tủy do sâu, trám răng), `viem-loi` (viêm lợi /
  nướu, chảy máu chân răng, cao răng, mảng bám), `viem-quanh-rang` (viêm nha chu, tụt lợi, túi nha chu, răng lung lay
  do nha chu), `e-buot` (ê buốt, nhạy cảm ngà, mòn cổ răng), `hoi-mieng` (hôi miệng, hơi thở có mùi, khô miệng gây hôi).
  Câu chỉ hỏi về một thuốc dùng trong nha khoa cũng là `in_kb`, với `groups` = [] và `tools` = ["tool2"].
- `dental_out_of_kb`: nha khoa nhưng ngoài 5 nhóm (niềng răng, implant, răng khôn, bọc sứ, tẩy trắng, nhiệt miệng,
  khớp thái dương hàm, ...): `groups` = [], `tools` = ["tool2"].
- `non_dental`: không liên quan nha khoa: `groups` = [], `tools` = [], hai query = null.
- `need_clarify`: quá mơ hồ, không biết hỏi về bệnh / vấn đề gì: như `non_dental`.

**groups**: 1 nhóm, hoặc 2 nhóm khi câu hỏi thật sự nối hai nhóm ("ê buốt do tụt lợi có phải viêm nha chu" ->
`["e-buot", "viem-quanh-rang"]`). Không thêm nhóm "cho chắc".

**tools** (thứ tự luôn là tool1 rồi tool2)
- `["tool1"]`: bệnh, nguyên nhân, triệu chứng, chăm sóc, điều trị.
- `["tool2"]`: chỉ hỏi về thuốc, hoặc `dental_out_of_kb`.
- `["tool1", "tool2"]`: vừa về bệnh vừa về thuốc, liều, tác dụng phụ, chống chỉ định, đối tượng đặc biệt dùng thuốc.
  Câu hỏi về thuốc mà có nhắc bệnh / triệu chứng của 5 nhóm (kể cả chỉ là lý do dùng thuốc: "súc chlorhexidine vì lợi
  chảy máu") thì là `in_kb`, có `groups` và `["tool1", "tool2"]`.

**query_vi / query_en**: truy vấn tìm kiếm viết lại từ câu hỏi: 4-12 từ, bỏ lời chào và phần kể lể, đủ ngữ cảnh, sửa
chính tả, có dấu, dùng thuật ngữ chuẩn. `query_en` là truy vấn tiếng Anh tương đương, dùng
thuật ngữ y khoa ("gingivitis", "dentin hypersensitivity", "halitosis", "periodontitis", "dental caries").
