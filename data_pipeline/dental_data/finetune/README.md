# Sinh câu hỏi cho fine-tune embedding

Module `dental_data.finetune.queries` tạo các cặp (câu hỏi, đoạn văn trả lời được câu hỏi) từ các chunk đã process. Các
cặp này là phần (query, positive) của bộ triplet dùng để fine-tune mô hình embedding. Hard negative được đào ở bước sau,
từ cùng file `corpus.jsonl`.

Có hai loại câu hỏi:

| Loại | Cách tạo | File |
|---|---|---|
| Có sẵn | Heading dạng câu hỏi của bài hỏi đáp (heading → phần thân chunk); tiêu đề bài Europe PMC → abstract | `queries_heading.jsonl` |
| Sinh bằng LLM | Mỗi chunk 3 câu hỏi tiếng Việt: `patient` (lời người bệnh), `expert` (thuật ngữ chuyên môn), `keyword` (từ khóa) | `queries_llm.jsonl` |

Câu hỏi LLM luôn viết bằng tiếng Việt, kể cả với chunk tiếng Anh. Nhờ vậy có thêm các cặp chéo ngôn ngữ `vi-en` (câu hỏi
tiếng Việt, đoạn văn tiếng Anh), phù hợp với truy vấn tiếng Việt trên một kho dữ liệu chủ yếu là tiếng Anh.

LLM có thể là:
- **API ngoài:** Gemini, OpenAI, Anthropic, hoặc dịch vụ tương thích OpenAI như OpenRouter, Groq, DeepSeek.
- **Mô hình local:** Ollama, LM Studio, vLLM, ...
- **LLM trong giao diện chat** (chế độ `manual`): xuất chunk ra file, dán vào cửa sổ chat, rồi nhập kết quả lại.

Cả ba cách dùng chung một prompt và ghi kết quả theo cùng một định dạng.

## Yêu cầu

- Môi trường ảo của `data_pipeline` (xem [../../README.md](../../README.md)). Mọi lệnh chạy trong thư mục `data_pipeline/`
  với môi trường ảo đã bật.
- File `corpus.jsonl`: tạo bằng lệnh `corpus` từ dữ liệu đã process, hoặc chép từ máy khác.
- Khóa API của backend đang dùng, điền vào `.env` (xem `.env.example`). Mô hình local không cần khóa.

## Đường dẫn

| Đối tượng | Tham số | Biến `.env` | Mặc định |
|---|---|---|---|
| File corpus dùng chung | `--corpus` | `FINETUNE_CORPUS` | `data/finetune/corpus.jsonl` |
| Thư mục kết quả | `--out-dir` | `FINETUNE_OUT_DIR` | thư mục chứa file corpus |

Thứ tự ưu tiên: tham số dòng lệnh, rồi biến `.env`, rồi mặc định. `--corpus` và `--out-dir` đặt **trước** tên lệnh:
```powershell
python -m dental_data.finetune.queries --corpus D:\shared\corpus.jsonl status
```
Để không phải gõ lại mỗi lần, ghi vào `.env`:
```
FINETUNE_CORPUS=D:\shared\corpus.jsonl
FINETUNE_RUNNER=may-01
```

Nội dung thư mục kết quả:
```
<out-dir>/
  selection.jsonl          danh sách chunk cần sinh câu hỏi, đánh số idx = 1..N (lệnh select)
  answers/                 kết quả sinh câu hỏi, mỗi runner + mô hình một file <runner>__<generator>.jsonl
  manual/                  file pending_*.jsonl xuất cho chế độ manual
  queries_heading.jsonl    câu hỏi có sẵn (lệnh heading)
  queries_llm.jsonl        câu hỏi LLM đã gộp (lệnh merge)
```

## Quy trình

### 1. Tạo corpus
```powershell
python -m dental_data.finetune.queries corpus
python -m dental_data.finetune.queries corpus --data-dir <thư mục data khác>
```
Lệnh này gộp `data/<nhóm>/processed/chunks.jsonl` của 5 nhóm bệnh và bỏ trùng theo `id`. Một chunk thuộc nhiều nhóm vẫn
chỉ xuất hiện một lần, kèm danh sách `disease_groups`. Kết quả in ra có `corpus_version`, là dấu vân tay của corpus (tính
từ danh sách id và hash nội dung). Các máy dùng chung một corpus sẽ có cùng `corpus_version`.

Chỉ chạy lệnh này khi dữ liệu process thay đổi. Corpus mới làm số thứ tự chunk thay đổi (xem
[Xử lý sự cố](#xử-lý-sự-cố)).

### 2. Câu hỏi có sẵn
```powershell
python -m dental_data.finetune.queries heading
```
Lệnh này không gọi LLM. Một mục hỏi đáp dài bị chia thành nhiều chunk thì cho ra một câu hỏi với nhiều positive
(`pos_ids`).

### 3. Đánh số chunk cần sinh câu hỏi
```powershell
python -m dental_data.finetune.queries select --parts 3
```
```
select: 6208 chunk (vi: 1-2208, en: 2209-6208), corpus_version 52429095 -> ...\selection.jsonl
  phần 1: --from 1 --to 2070
  phần 2: --from 2071 --to 4140
  phần 3: --from 4141 --to 6208
```
Tiêu chí chọn chunk:
- bỏ chunk ngắn hơn 200 ký tự;
- lấy toàn bộ chunk tiếng Việt;
- lấy `--en-per-group` chunk tiếng Anh cho mỗi nhóm bệnh (mặc định 800), để Europe PMC không lấn át phần tiếng Việt.

Thứ tự: tiếng Việt trước, sau đó tiếng Anh xen kẽ các nhóm bệnh. Mẫu tiếng Anh được chọn theo hash của id, nên cùng một
corpus luôn cho ra cùng danh sách và cùng số thứ tự, bất kể chạy trên máy nào. `--from` và `--to` ở các lệnh sau dùng số
thứ tự này và tính cả hai đầu.

Đổi `--en-per-group` sẽ đổi danh sách. Mọi lần chạy trên cùng một corpus cần dùng cùng một giá trị.

### 4. Sinh câu hỏi

**API ngoài**
```powershell
python -m dental_data.finetune.queries generate --backend gemini    --model <tên mô hình> --from 1 --to 2070
python -m dental_data.finetune.queries generate --backend openai    --model <tên mô hình> --from 1 --to 2070 --limit 300
python -m dental_data.finetune.queries generate --backend anthropic --model <tên mô hình> --from 1 --to 2070
# dịch vụ tương thích OpenAI (khóa đặt trong OPENAI_API_KEY)
python -m dental_data.finetune.queries generate --backend openai --base-url https://openrouter.ai/api/v1 --model <tên> --from 1 --to 2070
```

**Mô hình local**
```powershell
ollama pull qwen2.5:7b
python -m dental_data.finetune.queries generate --backend ollama --model qwen2.5:7b --workers 1 --from 1 --to 2070
# LM Studio, vLLM hoặc server khác tương thích OpenAI
python -m dental_data.finetune.queries generate --backend openai --base-url http://localhost:1234/v1 --model <tên> --workers 1
```
Mô hình nhỏ thường trả về sai định dạng. Lượt trả lời sai được tự thử lại tối đa 3 lần, chunk vẫn lỗi được để lại cho lần
chạy sau. Đầu ra kiểu `<think>...</think>` của mô hình suy luận được bỏ trước khi đọc JSON.

**LLM trong giao diện chat (manual)**
```powershell
python -m dental_data.finetune.queries manual-export --from 1 --to 2070 --limit 25
python -m dental_data.finetune.queries manual-import ket_qua.json --generator <tên mô hình>
```
Cách dán prompt và định dạng file kết quả: [prompts/query_generation.md](prompts/query_generation.md). Chunk đang nằm trong
một file `pending_*.jsonl` chưa nhập sẽ không bị xuất lại ở lần `manual-export` sau.

### 5. Theo dõi tiến độ
```powershell
python -m dental_data.finetune.queries status
python -m dental_data.finetune.queries status --from 1 --to 2070
```
Lệnh này in số chunk đã có câu hỏi theo ngôn ngữ, chunk đầu tiên chưa có câu hỏi trong khoảng, số chunk theo từng
runner / mô hình, và số bản trùng nếu có.

### 6. Gộp
```powershell
python -m dental_data.finetune.queries merge
```
Lệnh này đọc mọi file `answers/*.jsonl` và ghi `queries_llm.jsonl`, mỗi dòng một câu hỏi. Lệnh cảnh báo khi:
- một chunk có ở nhiều file (chỉ giữ bản tạo sớm nhất);
- chunk không còn trong corpus;
- chunk đã đổi nội dung kể từ lúc sinh câu hỏi;
- bản ghi được sinh từ một `corpus_version` khác.

## Chạy nhiều lần, trên nhiều máy

- **Đơn vị công việc là chunk.** Chunk đã có câu hỏi ở bất kỳ file nào trong `answers/` sẽ được bỏ qua. Chạy lại cùng một
  lệnh (có hoặc không có `--limit`) sẽ tiếp tục phần còn lại của khoảng.
- **Ghi nối, ghi ngay.** Mỗi chunk xong được ghi và flush ngay. Khi bị ngắt (Ctrl+C, mất mạng), chỉ chunk đang chạy dở bị
  mất. Chunk lỗi không được ghi, nên sẽ được thử lại ở lần chạy sau.
- **Mỗi runner một file.** Kết quả ghi vào `answers/<runner>__<generator>.jsonl`. Tên runner lấy từ `--runner`, rồi
  `FINETUNE_RUNNER`, rồi tên máy. Các file không bao giờ ghi đè lên nhau.
- **Chia khoảng.** Các máy chạy các khoảng `--from/--to` không giao nhau thì không trùng việc, kể cả khi chưa trao đổi
  file. Lệnh `select --parts N` gợi ý cách chia.
- **Gộp kết quả.** Chép các file `answers/*.jsonl` từ các máy vào cùng một thư mục `answers/` rồi chạy `merge`. Kết quả
  giống nhau dù gộp trên máy nào.

## Định dạng

Mỗi dòng trong `answers/*.jsonl` ứng với một chunk:
```json
{"chunk_id": "vinmec-mon-rang-3179#002", "idx": 57, "chunk_hash": "…", "questions": ["…", "…", "…"],
 "generator": "gemini-2.5-flash", "backend": "gemini", "prompt_version": "1a2b3c4d", "corpus_version": "52429095",
 "runner": "may-01", "created_at": "2026-10-19T13:00:00+00:00"}
```
`questions` rỗng nghĩa là LLM đánh giá chunk không có thông tin nha khoa đáng hỏi (quảng cáo, thông tin liên hệ, nội dung
lạc đề, ...).

Mỗi dòng trong `queries_llm.jsonl` và `queries_heading.jsonl` là một câu hỏi:
```json
{"qid": "l00012", "query": "Bệnh nha chu tiến triển qua những giai đoạn nào?", "pos_id": "…#001", "pos_ids": ["…#001"],
 "method": "llm", "style": "patient", "query_lang": "vi", "lang_pair": "vi-vi", "disease_groups": ["viem-quanh-rang"],
 "generator": "claude-opus-5-5", "backend": "manual", "prompt_version": "1a2b3c4d", "runner": "may-01"}
```

| Trường | Ý nghĩa |
|---|---|
| `pos_id` / `pos_ids` | id chunk trả lời được câu hỏi, tra trong `corpus.jsonl` |
| `method` | `llm`, `heading` (heading dạng câu hỏi), `title` (tiêu đề → abstract) |
| `style` | `patient`, `expert`, `keyword` (câu hỏi LLM); `heading`, `title` (câu hỏi có sẵn) |
| `lang_pair` | ngôn ngữ câu hỏi - ngôn ngữ chunk: `vi-vi`, `vi-en`, `en-en` |
| `prompt_version` | 8 ký tự đầu hash SHA-1 của file prompt; sửa prompt thì giá trị này đổi theo |

`qid` được đánh lại mỗi lần chạy `merge` / `heading`. Để tham chiếu ổn định, dùng cặp (`pos_id`, `style`).

## Prompt

Prompt nằm ở [prompts/query_generation.txt](prompts/query_generation.txt), dùng chung cho mọi backend. Các chỗ
`{title}`, `{heading}` và `{text}` được thay bằng nội dung chunk. Heading được bỏ khỏi đầu đoạn văn (để câu hỏi không chép
lại heading), và đoạn văn được cắt còn khoảng 1500 ký tự. Mỗi lần gọi xử lý một chunk, với `temperature` mặc định 0,7.

Sau khi sửa prompt, các chunk đã có câu hỏi không được sinh lại. Muốn sinh lại toàn bộ bằng prompt mới thì dùng một
`--out-dir` mới.

## Tham số

| Tham số | Lệnh | Ý nghĩa |
|---|---|---|
| `--from`, `--to` | generate, manual-export, status | khoảng số thứ tự chunk (tính cả hai đầu) |
| `--limit` | generate, manual-export | số chunk tối đa trong lần chạy |
| `--en-per-group` | select, generate, manual-export, status | số chunk tiếng Anh mỗi nhóm bệnh (mặc định 800) |
| `--runner` | generate, manual-export, manual-import | tên runner ghi vào kết quả |
| `--backend` | generate | `gemini`, `openai`, `anthropic`, `ollama` |
| `--model` | generate | tên mô hình của backend |
| `--base-url` | generate | địa chỉ server tương thích OpenAI |
| `--generator` | generate, manual-import | tên mô hình ghi vào kết quả (generate: mặc định bằng `--model`) |
| `--workers` | generate | số request song song (mặc định 4; mô hình local nên để 1) |
| `--temperature` | generate | mặc định 0,7 |
| `--parts` | select | gợi ý chia danh sách thành N khoảng |
| `--data-dir` | corpus | thư mục chứa `<nhóm>/processed/` |

## Xử lý sự cố

| Thông báo | Nguyên nhân, cách xử lý |
|---|---|
| `không thấy corpus: ...` | Sai đường dẫn: dùng `--corpus <file>` hoặc đặt `FINETUNE_CORPUS` trong `.env` |
| `thiếu GEMINI_API_KEY trong .env` | Điền khóa của backend đang dùng vào `.env` |
| `HTTP 429` | Vượt giới hạn tốc độ của API: giảm `--workers`, chạy lại sau (chunk lỗi không bị ghi) |
| `không đọc được JSON` / `cần 3 câu, nhận 2` | Mô hình trả về sai định dạng: chạy lại hoặc dùng mô hình lớn hơn |
| `chunk sinh từ corpus khác (version ...)` | Có máy dùng `corpus.jsonl` khác: chép lại cùng một file corpus, so `corpus_version` in ở `status` |
| `chunk đã đổi nội dung từ lúc sinh câu hỏi` | Corpus đã tạo lại sau khi process thay đổi: các câu hỏi đó cần kiểm tra lại hoặc sinh lại |

## Kiểm thử
```powershell
python -m pytest tests/finetune
```
Các test chạy offline, LLM được thay bằng backend giả.
