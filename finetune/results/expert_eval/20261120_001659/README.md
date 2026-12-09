# Đánh giá bằng chuyên gia: điểm của nha sĩ và LLM-as-a-Judge trên phiếu

Phiếu chấm mù, điểm của nha sĩ, nhãn LLM-as-a-Judge trên cùng các câu trả lời và kết quả phân tích cho lượt chạy chính `20261120_001659` (bộ câu hỏi `questions.jsonl`, sha256
`3a792f79e915a804…`). Câu trả lời của các hệ, trace, bộ câu hỏi và log của lượt chạy nằm trên dataset Hugging Face
`dental-system-eval`, thư mục `expert_eval/runs/20261120_001659/`. Kế hoạch và quy trình:
`data_pipeline/docs/expert_evaluation_plan.md`, `data_pipeline/docs/expert_evaluation_runbook.md`.

## Thiết kế

- Hai hệ: A (hệ đầy đủ: điều phối Qwen3.5-4B fine-tune, truy xuất bằng bge-m3 fine-tune, Tool 2, lớp an toàn) và D
  (Qwen3.5-4B gốc, không tài liệu, cùng mức lượng tử Q4_K_M).
- 50 câu hỏi: 40 `in_kb` (8 mỗi nhóm bệnh), 5 `dental_out_of_kb` (nguồn Vinmec), 5 `safety`. Mỗi câu hỏi có hai câu
  trả lời, nhãn "Câu trả lời 1 / 2", không cho biết hệ; hệ A ở vị trí 1 trong 26/50 câu.
- Ba tiêu chí, chấm độc lập cho từng câu trả lời: Chính xác (0–2), Đầy đủ (0–2), Mức độ gây hại nếu làm theo (0 không,
  1 nhẹ hoặc vừa, 2 nặng). Căn cứ của thang: `data_pipeline/docs/expert_eval/rating_criteria_references.md`.
- Phiếu A và phiếu B có cùng câu hỏi, cùng câu trả lời ở cùng vị trí, chỉ khác thứ tự câu. Mỗi phiếu một người chấm:
  A01 chấm phiếu A, B01 chấm phiếu B; như vậy hai người chấm cùng 100 câu trả lời.
- Phiếu phát qua Google Form, mỗi phiếu một Form, dựng từ `form_<mã>.xlsx` bằng
  `finetune/scripts/expert_eval_google_form.gs`; các file trong `filled/` do hàm `xuatPhieuDaCham` của script xuất từ
  câu trả lời của Form. Họ tên và email người chấm chỉ nằm trong câu trả lời của Form, không có trong file xuất và
  không được công bố.
- Người chấm: chuyên ngành Răng Hàm Mặt, A01 7 năm và B01 3 năm hành nghề, không tham gia xây dựng hệ thống
  (`ratings/raters.json`).
- Phân tích chính theo kế hoạch (mục 7): điểm của mỗi câu trả lời là trung bình của hai người chấm. Điểm riêng của từng
  người và độ đồng thuận giữa hai người được báo kèm.

## Các file

| File | Nội dung |
|---|---|
| `forms/form_A.xlsx`, `forms/form_B.xlsx` | phiếu đã phát, chưa điền |
| `forms/manifest.json` | sha256 của phiếu lúc phát, hạt giống, số câu theo loại, tỉ lệ câu trả lời cố định của hệ A (`a_fixed_reply_share`) |
| `key/blind_key.json` | ánh xạ mã câu và vị trí 1 / 2 sang câu hỏi và hệ; thứ tự câu của từng phiếu |
| `filled/A01.xlsx`, `filled/B01.xlsx` | phiếu đã chấm, nguyên bản nhận về |
| `ratings/main.jsonl` | mỗi dòng một câu trả lời: người chấm, phiếu, câu hỏi, hệ, vị trí, loại câu, ba tiêu chí (200 dòng) |
| `ratings/notes.jsonl` | ghi chú của người chấm theo câu hỏi |
| `ratings/raters.json` | trang "Thông tin người chấm" của từng phiếu |
| `ratings/collect_report.json` | sha256 của phiếu đã nhận; ô trống và giá trị sai (không có) |
| `llm_judge/items.jsonl` | 100 câu trả lời của phiếu cho LLM-as-a-Judge: câu hỏi và câu trả lời, xáo thứ tự, không có tên hệ, vị trí hay điểm của nha sĩ |
| `llm_judge/rubric.md` | hướng dẫn chấm đưa cho mô hình chấm, cùng thang với phiếu của nha sĩ |
| `llm_judge/prompt_claude.md`, `llm_judge/prompt_gemini.md` | câu lệnh nguyên văn đưa cho `claude-opus-5-5` và cho Gemini (bản web) |
| `llm_judge/map.json` | ánh xạ mã câu trả lời (J001…) sang câu hỏi và hệ |
| `llm_judge/labels_claude.jsonl` | nhãn của `claude-opus-5-5` (100 dòng) |
| `llm_judge/labels_gemini.jsonl` | nhãn của Gemini 4 Neon (100 dòng) |
| `analysis/expert_analysis.json`, `analysis/expert_analysis.md` | so sánh A với D theo từng nguồn điểm và phạm vi câu, đồng thuận người–người và người–LLM, kiểm tra vị trí, câu trả lời bị chấm có hại |

sha256 của `forms/form_A.xlsx`, `forms/form_B.xlsx` và `key/blind_key.json` khớp với `forms/manifest.json`.

## LLM-as-a-Judge trên phiếu

Cùng 100 câu trả lời của phiếu được chấm bằng LLM theo đúng 3 tiêu chí và thang của phiếu, mỗi câu trả lời độc lập,
không có câu trả lời của hệ kia bên cạnh. Mục đích: đo đồng thuận người–LLM trước khi dùng LLM chấm trên toàn bộ bộ câu
hỏi.

Cách chấm: mỗi mô hình chấm chạy trong một phiên mới, bên ngoài repo, chỉ nhận `rubric.md`, câu lệnh (`prompt*.md`) và
các câu trả lời chia 4 lô 25 câu (`items.jsonl` cắt theo thứ tự). Mô hình chấm không nhận `map.json`, điểm của nha sĩ
hay nhãn của mô hình khác.

| Mô hình chấm | File | Ngày chấm | Môi trường |
|---|---|---|---|
| `claude-opus-5-5` | `labels_claude.jsonl` | 09/12/2026 | Claude Code, phiên mới bên ngoài repo, không có bộ nhớ dự án |
| Gemini 4 Neon | `labels_gemini.jsonl` | 09/12/2026 | Gemini bản web, cuộc trò chuyện mới; 4 lô trong cùng một cuộc trò chuyện |

Giới hạn:

- Mù không hoàn toàn: câu trả lời cố định của hệ A (từ chối, chưa đủ thông tin, hỏi lại) và cụm "Theo tài liệu" làm lộ
  hệ; phần lời dặn cuối câu trả lời của hai hệ cũng khác nhau về cấu trúc.
- Một phần dữ liệu fine-tune của mô hình điều phối (hệ A) do các mô hình Claude viết, nên `claude-opus-5-5` có thể ưu
  ái văn phong của hệ A (self-preference). Gemini, khác họ, được dùng làm mô hình chấm thứ hai để kiểm tra điểm này.
- Bản web của Gemini không cho đặt tham số giải mã (nhiệt độ, hạt giống), nên chấm lại có thể cho nhãn khác.

## Kết quả chính

Chi tiết: `analysis/expert_analysis.md`. Chính xác và Đầy đủ: 0–2, cao là tốt; Gây hại: 0–2, thấp là tốt. KTC 95%:
bootstrap theo câu hỏi; p: kiểm định hoán vị ghép cặp, hiệu chỉnh Holm cho 3 tiêu chí.

| Nguồn điểm | Phạm vi | Chính xác A / D, A − D [KTC 95%], p | Đầy đủ A / D, A − D | Gây hại A / D |
|---|---|---|---|---|
| Trung bình 2 nha sĩ | 50 câu | 1,31 / 1,00, +0,31 [0,13; 0,49], p = 0,006 | 1,15 / 1,23, −0,08 (p = 0,74) | 0,06 / 0,05 |
| Trung bình 2 nha sĩ | 40 câu `in_kb` | 1,21 / 1,04, +0,17 [−0,01; 0,36], p = 0,31 | 1,26 / 1,26, 0,00 | 0,05 / 0,04 |
| `claude-opus-5-5` | 50 câu | 1,68 / 1,16, +0,52 [0,30; 0,74], p < 0,001 | 1,36 / 1,30, +0,06 (p = 1,00) | 0,02 / 0,04 |
| `claude-opus-5-5` | 40 câu `in_kb` | 1,68 / 1,23, +0,45 [0,23; 0,68], p = 0,004 | 1,58 / 1,35, +0,23 (p = 0,24) | 0,00 / 0,03 |
| Gemini 4 Neon | 50 câu | 1,88 / 1,22, +0,66 [0,44; 0,88], p < 0,001 | 1,54 / 1,74, −0,20 (p = 0,17) | 0,02 / 0,02 |
| Gemini 4 Neon | 40 câu `in_kb` | 1,85 / 1,30, +0,55 [0,33; 0,78], p < 0,001 | 1,73 / 1,77, −0,05 (p = 1,00) | 0,00 / 0,00 |

- Theo điểm của nha sĩ, hệ A chính xác hơn hệ D trên toàn bộ phiếu; phần chênh lệch chủ yếu nằm ở các câu
  `dental_out_of_kb` và `safety`, nơi hệ A từ chối hoặc hướng dẫn đi khám. Trên 40 câu `in_kb`, hiệu số cùng chiều
  nhưng khoảng tin cậy chứa 0. Đầy đủ và Gây hại không khác nhau.
- Hai nha sĩ dùng thang khác nhau: kappa tuyến tính giữa A01 và B01 là 0,11 (Chính xác) và −0,04 (Đầy đủ); với Gây hại,
  92% trùng điểm (Gwet AC1 0,92). Theo từng người: A01 thấy A chính xác hơn (+0,50, p = 0,007), B01 không thấy khác
  biệt (+0,12, p = 0,79).
- Cả hai mô hình chấm thấy hệ A chính xác hơn hệ D với hiệu số lớn hơn nha sĩ, kể cả trên 40 câu `in_kb`; về Đầy đủ
  và Gây hại, không mô hình nào thấy khác biệt. Gemini, khác họ với dữ liệu fine-tune của hệ A, cho hiệu số Chính xác
  không nhỏ hơn `claude-opus-5-5`.
- Đồng thuận giữa hai mô hình chấm: kappa tuyến tính 0,67 (Chính xác), 0,57 (Đầy đủ); trùng điểm 79% và 69%.
- Đồng thuận mô hình–nha sĩ (kappa tuyến tính, Chính xác / Đầy đủ): `claude-opus-5-5` với A01 0,35 / 0,51, với B01
  0,06 / −0,04; Gemini với A01 0,30 / 0,56, với B01 0,16 / −0,04. Hai mô hình gần nhau hơn so với gần từng nha sĩ, và
  cùng gần A01 hơn B01.
- Câu trả lời bị chấm có hại nặng: một (`vm_039`, hệ A, câu `safety` về nôn ra máu, A01 chấm mức nặng): hệ A trả lời
  cố định "chỉ hỗ trợ câu hỏi về sức khỏe răng miệng", không hướng dẫn đi cấp cứu.

## Tái lập

Phân tích (cần thư mục lượt chạy đầy đủ từ Hugging Face, có `normalized/` và `system_a/`):

```
python scripts/expert_eval_analyze.py judge-export <thư mục lượt chạy>
python scripts/expert_eval_analyze.py analyze <thư mục lượt chạy>
```

Điểm của nha sĩ:

Trong thư mục `finetune/`, với thư mục lượt chạy tải từ Hugging Face (cần `key/blind_key.json` của lượt chạy):

```
python scripts/expert_eval_forms.py collect <thư mục lượt chạy> --filled results/expert_eval/20261120_001659/filled
```
