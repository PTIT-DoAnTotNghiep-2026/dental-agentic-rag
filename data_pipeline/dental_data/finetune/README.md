# Sinh câu hỏi cho fine-tune embedding

Module `dental_data.finetune.queries` tạo các cặp (câu hỏi, đoạn văn trả lời được câu hỏi) từ các chunk của từng nhóm
bệnh. Các cặp này là phần (query, positive) của bộ triplet dùng để fine-tune mô hình embedding. Mỗi nhóm bệnh có một mô
hình fine-tune riêng, nên mọi bước đều chạy theo từng nhóm:
- đầu vào: `data/chunk_data/<nhóm>/chunks.jsonl`;
- đầu ra: `data/finetune/<nhóm>/`.

Hard negative được đào ở bước sau, trong cùng file chunk của nhóm (xem [Đào hard negative](#đào-hard-negative)).

**Câu hỏi luôn là tiếng Việt.** Đoạn văn (positive) là tiếng Việt hoặc tiếng Anh, tạo thành hai loại cặp. Mỗi nhóm nhắm
khoảng 3000 cặp, chia đều hai loại:

| Loại cặp | Ý nghĩa | Mục tiêu mỗi nhóm |
|---|---|---|
| `vi-vi` | câu hỏi tiếng Việt → đoạn văn tiếng Việt | 1500 |
| `vi-en` | câu hỏi tiếng Việt → đoạn văn tiếng Anh (chủ yếu Europe PMC) | 1500 |

Mục tiêu đổi được bằng `--target` (số cặp mỗi loại).

Câu hỏi có hai nguồn:

| Loại | Cách tạo | Cặp | File |
|---|---|---|---|
| Có sẵn | Heading tiếng Việt dạng câu hỏi của bài hỏi đáp → phần thân chunk | `vi-vi` | `<nhóm>/queries_heading.jsonl` |
| Sinh bằng LLM | Mỗi chunk 3 đến 5 câu hỏi tiếng Việt: `patient` (lời người bệnh), `expert` (thuật ngữ chuyên môn), `keyword` (từ khóa); câu thứ 4, 5 thêm `patient`, `expert` ở khía cạnh khác | `vi-vi`, `vi-en` | `<nhóm>/queries_llm.jsonl` |

LLM có thể là:
- **API ngoài:** Gemini, OpenAI, Anthropic, hoặc dịch vụ tương thích OpenAI như OpenRouter, Groq, DeepSeek.
- **Mô hình local:** Ollama, LM Studio, vLLM, ...
- **LLM trong giao diện chat** (chế độ `manual`): xuất chunk ra file, dán vào cửa sổ chat, rồi nhập kết quả lại.

Cả ba cách dùng chung một prompt và ghi kết quả theo cùng một định dạng.

## Yêu cầu

- Môi trường ảo của `data_pipeline` (xem [../../README.md](../../README.md)). Mọi lệnh chạy trong thư mục `data_pipeline/`
  với môi trường ảo đã bật.
- Chunk của các nhóm bệnh, theo bố cục:
  ```
  data/chunk_data/
    sau-rang/         chunks.jsonl  chunks.csv
    viem-loi/         chunks.jsonl  chunks.csv
    viem-quanh-rang/  chunks.jsonl  chunks.csv
    e-buot/           chunks.jsonl  chunks.csv
    hoi-mieng/        chunks.jsonl  chunks.csv
  ```
  Chỉ `chunks.jsonl` được đọc. Đây là cùng định dạng với đầu ra `data/<nhóm>/processed/chunks.jsonl` của
  `python -m dental_data process`.
- Khóa API của backend đang dùng, điền vào `.env` (xem `.env.example`). Mô hình local không cần khóa.

## Đường dẫn

| Đối tượng | Tham số | Biến `.env` | Mặc định |
|---|---|---|---|
| Thư mục chứa `<nhóm>/chunks.jsonl` | `--data-dir` | `FINETUNE_DATA_DIR` | `data/chunk_data/` |
| File chunk của một nhóm (thay cho `--data-dir`) | `--chunks` | | |
| Thư mục kết quả | `--out-dir` | `FINETUNE_OUT_DIR` | `data/finetune/` |

- Thứ tự ưu tiên: tham số dòng lệnh, rồi biến `.env`, rồi mặc định.
- Trong thư mục `--data-dir`, file chunk của một nhóm được tìm ở `<nhóm>/chunks.jsonl`. Nếu không có, file
  `<nhóm>/processed/chunks.jsonl` được dùng. Nhờ vậy `--data-dir data` đọc thẳng đầu ra của `process`.
- `--chunks` chỉ dùng với một nhóm. File phải là `chunks.jsonl` của đúng nhóm ghi ở `--group`.
- Các tham số đường dẫn đặt **trước** tên lệnh:

```powershell
python -m dental_data.finetune.queries --data-dir D:\shared\chunk_data status --group all
python -m dental_data.finetune.queries --chunks D:\Downloads\e-buot\chunks.jsonl status --group e-buot
```

Nội dung thư mục kết quả:
```
data/finetune/
  answers/                 kết quả LLM theo chunk, dùng chung cho mọi nhóm: <runner>__<generator>.jsonl
  manual/                  file pending_<nhóm>_*.jsonl xuất cho chế độ manual
  <nhóm>/
    selection.jsonl        danh sách chunk cần sinh câu hỏi của nhóm, đánh số idx = 1..N (lệnh select)
    queries_heading.jsonl  câu hỏi có sẵn (lệnh heading)
    queries_llm.jsonl      câu hỏi LLM của nhóm (lệnh merge)
```
`answers/` dùng chung vì một chunk có thể thuộc nhiều nhóm, trong khi câu hỏi chỉ phụ thuộc nội dung chunk. Chunk đã có
câu hỏi khi chạy nhóm này sẽ được dùng lại cho nhóm kia, không gọi LLM lần nữa.

## Quy trình

`--group` nhận một trong `sau-rang`, `viem-loi`, `viem-quanh-rang`, `e-buot`, `hoi-mieng`. Các lệnh `select`, `heading`,
`status` và `merge` còn nhận `all` (chạy lần lượt cho mọi nhóm).

### 1. Câu hỏi có sẵn
```powershell
python -m dental_data.finetune.queries heading --group all
```
Lệnh này không gọi LLM và chỉ dùng heading tiếng Việt kết thúc bằng `?`. Một mục hỏi đáp dài bị chia thành nhiều chunk
thì cho ra một câu hỏi với nhiều positive (`pos_ids`). Heading tiếng Anh không được dùng, vì câu hỏi của bộ dữ liệu là
tiếng Việt.

### 2. Lập kế hoạch: chunk nào, mấy câu hỏi
```powershell
python -m dental_data.finetune.queries select --group all --parts 2
```
```
select [sau-rang]: 1023 chunk (vi 498, en 525), dự kiến vi-vi 1577 (LLM 1494 + heading 83), vi-en 1575; ...
  phần 1: --from 1 --to 512
  phần 2: --from 513 --to 1023
...
```
Lệnh này ghi `<nhóm>/selection.jsonl`: số thứ tự `idx`, chunk, và số câu hỏi `n_questions` của chunk đó.

Cách lập kế hoạch cho một nhóm:
- Mỗi loại cặp cần `--target` × 1,05 câu hỏi (mặc định 1500 × 1,05 = 1575). Phần dư 5% bù cho những chunk mà LLM đánh giá
  không đáng hỏi (`[]`).
- Câu hỏi heading được tính vào phía `vi-vi`, nên LLM chỉ cần sinh phần còn lại.
- Chỉ dùng chunk dài từ 200 ký tự.
- **Đủ chunk:** mỗi chunk 3 câu hỏi, chỉ lấy số chunk cần.
- **Thiếu chunk** (thường là phía tiếng Việt): dùng hết chunk và tăng số câu mỗi chunk lên 4–5. Số câu giữa các chunk
  chênh nhau tối đa 1.

Kế hoạch trên dữ liệu hiện tại:

| Nhóm | Chunk vi (3 câu + 4 câu) | Chunk en (3 câu) | vi-vi dự kiến | vi-en dự kiến |
|---|---|---|---|---|
| sau-rang | 498 + 0 | 525 | 1577 | 1575 |
| viem-loi | 398 + 74 | 525 | 1575 | 1575 |
| viem-quanh-rang | 505 + 0 | 525 | 1577 | 1575 |
| e-buot | 334 + 122 | 525 | 1575 | 1575 |
| hoi-mieng | 156 + 263 | 525 | 1575 | 1575 |

Khi cả 5 câu mỗi chunk vẫn không đủ, `select` in cảnh báo `nhóm không đủ chunk cho ... câu hỏi`.

Thứ tự trong danh sách:
- hai ngôn ngữ xếp **xen kẽ theo số câu hỏi tích lũy**: chunk tiếp theo luôn lấy từ phía đang có ít câu hơn. Vì vậy mọi
  khoảng liên tiếp (một lần chạy `--limit`, một khoảng `--from/--to`) đều có số câu `vi-vi` và `vi-en` gần bằng nhau;
- trong mỗi ngôn ngữ, chunk xếp theo hash của id. Vì vậy cùng một `chunks.jsonl` luôn cho ra cùng kế hoạch và cùng số thứ
  tự, bất kể chạy trên máy nào.

`--from` và `--to` ở các lệnh sau dùng số thứ tự này, tính cả hai đầu. Số thứ tự là riêng của từng nhóm.

`corpus_version` là dấu vân tay của `chunks.jsonl` (tính từ id và hash nội dung). Các máy cùng `corpus_version` của một
nhóm thì có cùng số thứ tự. `--target` làm đổi kế hoạch, nên mọi lần chạy trên cùng một nhóm cần dùng cùng một giá trị.

### 3. Sinh câu hỏi

**API ngoài**
```powershell
python -m dental_data.finetune.queries generate --group sau-rang --backend gemini    --model <tên mô hình> --from 1 --to 512
python -m dental_data.finetune.queries generate --group sau-rang --backend openai    --model <tên mô hình> --from 1 --to 512 --limit 300
python -m dental_data.finetune.queries generate --group sau-rang --backend anthropic --model <tên mô hình> --from 1 --to 512
# dịch vụ tương thích OpenAI (khóa đặt trong OPENAI_API_KEY)
python -m dental_data.finetune.queries generate --group sau-rang --backend openai --base-url https://openrouter.ai/api/v1 --model <tên>
```

**Mô hình local**
```powershell
ollama pull qwen2.5:7b
python -m dental_data.finetune.queries generate --group e-buot --backend ollama --model qwen2.5:7b --workers 1
# LM Studio, vLLM hoặc server khác tương thích OpenAI
python -m dental_data.finetune.queries generate --group e-buot --backend openai --base-url http://localhost:1234/v1 --model <tên> --workers 1
```
Mô hình nhỏ thường trả về sai định dạng. Lượt trả lời sai được tự thử lại tối đa 3 lần, chunk vẫn lỗi được để lại cho lần
chạy sau. Đầu ra kiểu `<think>...</think>` của mô hình suy luận được bỏ trước khi đọc JSON.

**LLM trong giao diện chat (manual)**
```powershell
python -m dental_data.finetune.queries manual-export --group sau-rang --from 1 --to 512 --limit 25
python -m dental_data.finetune.queries manual-import ket_qua.json --group sau-rang --generator <tên mô hình>
```
Cách dán prompt và định dạng file kết quả: [prompts/query_generation.md](prompts/query_generation.md). Chunk đang nằm trong
một file `pending_*.jsonl` chưa nhập sẽ không bị xuất lại ở lần `manual-export` sau.

### 4. Theo dõi tiến độ
```powershell
python -m dental_data.finetune.queries status --group all
python -m dental_data.finetune.queries status --group sau-rang --from 1 --to 512
```
Lệnh này in, cho từng nhóm:
- số chunk đã có câu hỏi, chia theo ngôn ngữ;
- số câu hỏi LLM đã có so với kế hoạch, cho từng loại cặp `vi-vi` và `vi-en`;
- số chunk dùng lại kết quả từ nhóm khác;
- chunk đầu tiên chưa có câu hỏi trong khoảng;
- số bản trùng trong `answers/`, nếu có.

### 5. Gộp
```powershell
python -m dental_data.finetune.queries merge --group all
```
```
merge [sau-rang]: 3021 câu hỏi, 16 chunk bỏ qua ([]) -> ...\sau-rang\queries_llm.jsonl
  cân bằng: vi-vi 1550/1500 (LLM 1467 + heading 83), vi-en 1554/1500
```
Lệnh này đọc mọi file `answers/*.jsonl` và ghi `<nhóm>/queries_llm.jsonl`, mỗi dòng một câu hỏi. Mọi chunk của nhóm đã có
kết quả đều được đưa vào, kể cả chunk sinh câu hỏi khi chạy nhóm khác.

Dòng `cân bằng` đếm cặp `vi-vi` (gồm cả câu hỏi heading) và cặp `vi-en`, so với `--target`. Hai số có thể lệch nhau, vì
LLM bỏ qua (`[]`) chunk ở một ngôn ngữ nhiều hơn ngôn ngữ kia. Khi lệch quá 10%, lệnh in cảnh báo. Có hai cách cân lại:
lấy mẫu lại khi tạo triplet, hoặc tăng `--target` rồi chạy `generate` thêm. Chunk đã có câu hỏi không bị sinh lại, nhưng
kế hoạch mới sẽ đánh số lại.

Lệnh cũng cảnh báo khi:
- một chunk có ở nhiều file (chỉ giữ bản tạo sớm nhất);
- chunk đã đổi nội dung kể từ lúc sinh câu hỏi;
- bản ghi được sinh từ một `corpus_version` khác của nhóm.

### 6. Đối chiếu câu hỏi với chunk (kiểm tra thủ công)
```powershell
python -m dental_data.finetune.review --data-dir data --group e-buot viem-loi
python -m dental_data.finetune.review --data-dir data --group e-buot --sample 50 --seed 1 --lang en
```
Lệnh này đọc `queries_heading.jsonl`, `queries_llm.jsonl`, `selection.jsonl` và `chunks.jsonl` của nhóm, rồi ghi vào
`<nhóm>/`:
- `review.md`: mỗi chunk một mục, gồm nguồn, tiêu đề, mục, toàn văn đoạn văn và các câu hỏi trỏ tới chunk đó (kèm `style`,
  `qid`). Thứ tự theo `idx` trong `selection.jsonl`, chunk ngoài kế hoạch xếp sau;
- `review.csv`: mỗi câu hỏi một dòng, kèm đoạn văn và hai cột trống `ok`, `note` để đánh dấu khi duyệt bằng Excel.

`--sample N` lấy ngẫu nhiên N chunk (cố định theo `--seed`) và ghi ra `review_sample<N>.md/.csv`. `--lang vi|en` và
`--method llm|heading` lọc theo ngôn ngữ chunk và loại câu hỏi.

## Đào hard negative

Module `dental_data.finetune.negatives` hoàn thiện bộ triplet (câu hỏi, positive, negative) của từng nhóm. Hard negative
là đoạn văn giống câu hỏi (cùng chủ đề, cùng từ khóa) nhưng không trả lời câu hỏi. Có hai loại:

| Loại | Cách tạo |
|---|---|
| dense | Đoạn văn mà bge-m3 gốc (chạy qua Ollama) xếp hạng cao cho câu hỏi nhưng không phải positive. Đào sẵn, ghi vào file |
| in-batch | Positive của các câu hỏi khác trong cùng lô huấn luyện. Bộ huấn luyện tự lấy, không cần đào |

```powershell
ollama pull bge-m3
python -m dental_data.finetune.negatives encode --group all   # mã hóa chunk và câu hỏi
python -m dental_data.finetune.negatives mine   --group all   # đào negative, tách tập dev
python -m dental_data.finetune.negatives status --group all
```

### Mã hóa (encode)

- Chunk được mã hóa từ trường `embed_text` (`title > heading` + nội dung). Đây cũng là cột `embed_text` trong bảng
  `dental_clinic_knowledge`, nên vector dùng lại được khi nạp vào PostgreSQL.
- Vector được chuẩn hóa về độ dài 1, lưu ở `emb/<mô hình>/` và dùng chung cho mọi nhóm. Chunk thuộc nhiều nhóm chỉ mã
  hóa một lần.
- Lệnh chạy tiếp được: chỉ mã hóa chunk hoặc câu hỏi chưa có, hoặc có văn bản đã đổi. Vector được lưu sau mỗi 20 lô.
  Khi bị ngắt, phần đã xong vẫn còn.
- Trên CPU, bge-m3 qua Ollama mất khoảng 1,5–2 giây mỗi chunk. Có thể chạy từng nhóm và dừng, chạy lại nhiều lần.
- Địa chỉ Ollama lấy từ `--base-url`, rồi `OLLAMA_URL`, rồi `http://localhost:11434`.

### Đào negative (mine)

Với mỗi câu hỏi:
1. Tính độ giống (cosine) với mọi chunk của nhóm.
2. Bỏ các chunk có điểm lớn hơn `--margin` × điểm positive, vì có thể cũng là đáp án. Trong số còn lại, xét `--top-k`
   chunk cao điểm nhất.
3. Bỏ thêm các negative giả khác:
   - chunk positive và chunk cùng bài (`doc_id`) với positive;
   - chunk trùng văn bản với positive hoặc với negative đã chọn.
4. Lấy tối đa `--num-neg` negative. Negative ưu tiên cùng ngôn ngữ với positive: cặp `vi-en` lấy chunk tiếng Anh, cặp
   `vi-vi` lấy chunk tiếng Việt. Thêm tối đa `--other-lang` chunk ngôn ngữ kia. Thiếu chunk cùng ngôn ngữ thì bù bằng
   ngôn ngữ kia.

Bước 2 chọn khoảng xét theo điểm, không theo hạng. Vì vậy câu hỏi mà mô hình gốc xếp positive ở hạng thấp vẫn có
negative, lấy ngay dưới positive. Đây là những câu mô hình gốc làm sai, cũng là những câu fine-tune cần học nhất. Nếu
khoảng xét chỉ là `--top-k` hạng đầu, mọi chunk trong đó đều có điểm cao hơn positive và bị loại ở bước 2, nên những câu
này sẽ không có negative nào.

Câu hỏi không còn negative nào sau khi lọc bị bỏ khỏi tập train.

Tập dev dùng để theo dõi khi huấn luyện và chọn tham số, không dùng để đánh giá cuối:
- tách theo bài của positive, khoảng `--dev-ratio` số bài, xác định bằng hash `doc_id`;
- mọi câu hỏi của một bài nằm cùng một phía, và cùng dữ liệu thì máy nào cũng cho ra cùng cách chia.

Kết quả ghi vào `<nhóm>/`:

| File | Nội dung |
|---|---|
| `triplets_train.jsonl` | mỗi dòng một câu hỏi, theo định dạng FlagEmbedding: `query`, `pos`, `neg`, `pos_scores`, `neg_scores`, kèm `qid`, `pos_ids`, `neg_ids`, `lang_pair`, `method`, `style` |
| `queries_dev.jsonl` | câu hỏi dev: `qid`, `query`, `pos_ids`, ... Kho tìm kiếm là toàn bộ chunk của nhóm |
| `mining.json` | tham số, số lượng, và độ chính xác truy hồi của mô hình gốc (`hit@1`, `hit@10`, `mrr@10`) trên train và dev, dùng làm mốc so sánh trước fine-tune |

Mặc định lưu 15 negative mỗi câu hỏi. Khi huấn luyện, mỗi epoch bốc ngẫu nhiên 7 negative trong số đó (1 positive + 7
negative, tương đương `train_group_size 8` của FlagEmbedding). Với in-batch, một lô không được chứa hai câu hỏi cùng
positive, vì một chunk có 3–5 câu hỏi (xem [Fine-tune](#fine-tune)).

### Vector và PostgreSQL

`emb/<mô hình>/` có:
- `chunks.npy`: ma trận float32, mỗi hàng một vector 1024 chiều;
- `chunks.jsonl`: `id` (chunk_id) và `hash` của văn bản đã mã hóa, theo cùng thứ tự với `chunks.npy`;
- `meta.json`: tên mô hình, trường văn bản, địa chỉ Ollama;
- `queries.npy`, `queries.jsonl`: tương tự cho câu hỏi. Ở đây `id` là hash nội dung câu hỏi, không phải `qid`, vì `qid`
  được đánh lại mỗi lần chạy `merge`.

Dòng thứ i của `chunks.npy` nạp vào bảng `chunk_embeddings` (`init.sql` ở thư mục gốc) với `chunk_id` ở dòng thứ i của
`chunks.jsonl` và `model` là tên mô hình, ví dụ `bge-m3`. Mô hình fine-tune của từng nhóm được lưu cùng bảng với tên
riêng, ví dụ `bge-m3-ft-sau-rang`.

### Nạp vào PostgreSQL

Module `dental_data.finetune.load_db` nạp chunk và vector vào CSDL tạo bởi `docker-compose.yml` và `init.sql` ở thư mục
gốc.

```powershell
docker compose up -d                                              # ở thư mục gốc của repo
python -m dental_data.finetune.load_db --group all --dry-run      # kiểm tra: bao nhiêu chunk có / chưa có vector
python -m dental_data.finetune.load_db --group all                # nạp chunk + vector bge-m3
```

Lệnh này làm hai bước, cả hai đều ghi đè được nên chạy lại không tạo bản trùng:
1. **`dental_clinic_knowledge`**: mỗi chunk một dòng.
   - `topics` gồm các nhóm mà `<nhóm>/chunks.jsonl` chứa chunk. Đây cũng là kho đã dùng để sinh câu hỏi, đào negative và
     đánh giá mô hình của nhóm, nên điều kiện lọc `'<nhóm>' = ANY(topics)` khi tìm kiếm cho ra đúng kho đó.
   - Nhãn bệnh gốc của chunk (mọi bệnh được nhắc tới trong đoạn) được giữ ở `metadata.topic_tags`.
   - Nạp lại một nhóm thì `topics` của nhóm đó được tính lại. Các nhóm không nạp lần này giữ nguyên.
2. **`chunk_embeddings`**: vector trong `emb/<mô hình>/` với `model` = `--model` (mặc định `bge-m3`). Chỉ vector có
   hash văn bản khớp `embed_text` hiện tại của chunk mới được nạp. Chunk chưa có vector và chunk đã đổi nội dung từ lúc
   `encode` được báo lại. Lệnh tự tạo chỉ mục HNSW `idx_chunk_emb_<mô hình>` nếu chưa có.

| Tham số | Ý nghĩa |
|---|---|
| `--group` | nhóm cần nạp (`all`: mọi nhóm) |
| `--model` | tên mô hình, cũng là giá trị cột `model` (mặc định `bge-m3`) |
| `--skip-chunks` | chỉ nạp vector, khi chunk đã có trong CSDL |
| `--dry-run` | chỉ đếm và kiểm tra, không kết nối CSDL |
| `--dsn` | chuỗi kết nối, ví dụ `postgresql://postgres:postgres123@localhost:5432/dental_rag` |

Thông tin kết nối lấy theo thứ tự:
1. `--dsn`;
2. `DATABASE_URL`;
3. các biến `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, trong
   `data_pipeline/.env` hoặc trong `.env` ở thư mục gốc (file mà docker compose đọc);
4. mặc định của `docker-compose.yml`.

Lỗi `CSDL chưa có bảng chunk_embeddings` nghĩa là CSDL được tạo từ `init.sql` cũ. `init.sql` chỉ chạy khi volume còn
trống: dùng `docker compose down -v` (xóa dữ liệu cũ) rồi `docker compose up -d`.

## Fine-tune

Module `dental_data.finetune.train` fine-tune một mô hình bge-m3 riêng cho mỗi nhóm, tên `bge-m3-ft-<nhóm>`. Việc
huấn luyện cần GPU. Notebook [notebooks/finetune_colab.ipynb](../../notebooks/finetune_colab.ipynb) chạy toàn bộ các
bước trên Google Colab.

```powershell
python -m dental_data.finetune.train pack --group all            # máy local: gói dữ liệu -> data/finetune/train_bundle.zip
python -m dental_data.finetune.train run  --group sau-rang       # máy có GPU
python -m dental_data.finetune.train eval --group sau-rang --model data/finetune/models/bge-m3-ft-sau-rang
```

`pack` gói `chunks.jsonl`, `triplets_train.jsonl`, `queries_dev.jsonl` và `mining.json` của các nhóm thành một file
zip, theo bố cục `chunk_data/<nhóm>/` và `finetune/<nhóm>/`. Giải nén file này rồi trỏ `--data-dir` và `--out-dir` vào
hai thư mục đó.

`run` làm các bước sau cho mỗi nhóm:
1. Đánh giá bge-m3 gốc trên dev. Kết quả gần với `mining.json` nhưng không trùng hẳn, vì `mining.json` dùng bản bge-m3
   của Ollama.
2. Huấn luyện bằng thư viện sentence-transformers. Chỉ phần vector dense của bge-m3 được huấn luyện, vì đây là phần lưu
   trong pgvector.
   - Mỗi dòng huấn luyện gồm câu hỏi, một positive và `--num-neg` negative. Negative được bốc ngẫu nhiên trong số 15
     negative đã đào, và bốc lại ở mỗi epoch.
   - Hàm mất mát `CachedMultipleNegativesRankingLoss` dạy mô hình xếp positive cao hơn mọi negative. Negative ở đây gồm
     hard negative của dòng đó và mọi đoạn văn khác trong cùng lô (in-batch).
   - Kỹ thuật GradCache giữ bộ nhớ GPU cố định theo `--mini-batch`, nên lô lớn vẫn chạy được trên GPU 16 GB. Lô lớn
     nghĩa là nhiều negative in-batch hơn.
   - Một lô không chứa hai văn bản trùng nhau (`BatchSamplers.NO_DUPLICATES`). Nhờ vậy hai câu hỏi cùng positive, hoặc
     negative của câu này trùng positive của câu khác, không nằm chung lô.
   - Dev được đánh giá khoảng mỗi epoch để theo dõi. Mô hình giữ lại là bản ở cuối quá trình huấn luyện.
3. Lưu mô hình dạng float16 (khoảng 1,1 GB) vào `<model-dir>/bge-m3-ft-<nhóm>/`, mặc định `<out-dir>/models/`.
4. Đánh giá mô hình mới trên dev.
5. Mã hóa chunk của nhóm vào `emb/bge-m3-ft-<nhóm>/`, cùng định dạng `emb/bge-m3/`.
6. Ghi `<nhóm>/train.json`: tham số, thời gian, và `hit@1`, `hit@10`, `mrr@10` trước và sau fine-tune, chung và theo
   loại cặp (`vi-vi`, `vi-en`).

Nhóm đã có `train.json` được bỏ qua, nên chạy lại sau khi bị ngắt sẽ tiếp tục từ nhóm chưa xong. Dùng `--force` để chạy
lại.

| Tham số | Mặc định | Ý nghĩa |
|---|---|---|
| `--epochs` | 2 | số lượt qua tập train |
| `--batch` | 32 | số câu hỏi mỗi lô; mỗi câu có thêm 31 positive của câu khác làm negative in-batch |
| `--mini-batch` | 8 | số văn bản mỗi lần qua GPU; giảm khi hết bộ nhớ GPU (không đổi kết quả, chỉ chậm hơn) |
| `--num-neg` | 7 | hard negative mỗi dòng |
| `--lr` | 1e-5 | learning rate |
| `--base` | `BAAI/bge-m3` | mô hình gốc |
| `--model-dir` | `<out-dir>/models/` | nơi lưu mô hình fine-tune |

Nạp vector của mô hình fine-tune vào PostgreSQL. Chunk đã có sẵn trong CSDL, nên chỉ cần nạp vector:
```powershell
python -m dental_data.finetune.load_db --group sau-rang --model bge-m3-ft-sau-rang --skip-chunks
```

## Chạy nhiều lần, trên nhiều máy

- **Đơn vị công việc là chunk.** Chunk đã có câu hỏi ở bất kỳ file nào trong `answers/` sẽ được bỏ qua. Chạy lại cùng một
  lệnh (có hoặc không có `--limit`) sẽ tiếp tục phần còn lại của khoảng.
- **Ghi nối, ghi ngay.** Mỗi chunk xong được ghi và flush ngay. Khi bị ngắt (Ctrl+C, mất mạng), chỉ chunk đang chạy dở bị
  mất. Chunk lỗi không được ghi, nên sẽ được thử lại ở lần chạy sau.
- **Mỗi runner một file.** Kết quả ghi vào `answers/<runner>__<generator>.jsonl`. Tên runner lấy từ `--runner`, rồi
  `FINETUNE_RUNNER`, rồi tên máy. Các file không bao giờ ghi đè lên nhau.
- **Chia việc.** Có hai cách, đều không trùng việc kể cả khi chưa trao đổi file:
  - mỗi máy làm một nhóm khác nhau;
  - hoặc chia một nhóm thành các khoảng `--from/--to` không giao nhau (`select --parts N` gợi ý cách chia).

  Riêng chunk thuộc nhiều nhóm có thể bị sinh hai lần nếu hai máy chạy hai nhóm đó cùng lúc. `merge` chỉ giữ bản sớm nhất.
- **Gộp kết quả.** Chép các file `answers/*.jsonl` từ các máy vào cùng một thư mục `answers/` rồi chạy `merge`. Kết quả
  giống nhau dù gộp trên máy nào.

## Định dạng

Mỗi dòng trong `answers/*.jsonl` ứng với một chunk:
```json
{"chunk_id": "vinmec-mon-rang-3179#002", "group": "e-buot", "idx": 57, "chunk_hash": "…", "questions": ["…", "…", "…"],
 "generator": "gemini-2.5-flash", "backend": "gemini", "prompt_version": "1a2b3c4d", "corpus_version": "c3acae9f",
 "runner": "may-01", "created_at": "2026-10-19T13:00:00+00:00"}
```
- `group`, `idx` và `corpus_version` là nhóm, số thứ tự và phiên bản chunk tại lần chạy đã sinh ra bản ghi.
- `questions` rỗng nghĩa là LLM đánh giá chunk không có thông tin nha khoa đáng hỏi (quảng cáo, thông tin liên hệ, nội dung
  lạc đề, ...).

Mỗi dòng trong `<nhóm>/queries_llm.jsonl` và `<nhóm>/queries_heading.jsonl` là một câu hỏi:
```json
{"qid": "viem-quanh-rang-l00012", "query": "Bệnh nha chu tiến triển qua những giai đoạn nào?", "pos_id": "…#001",
 "pos_ids": ["…#001"], "method": "llm", "style": "patient", "query_lang": "vi", "lang_pair": "vi-vi",
 "group": "viem-quanh-rang", "generator": "claude-opus-5-5", "backend": "manual", "prompt_version": "1a2b3c4d",
 "runner": "may-01"}
```

| Trường | Ý nghĩa |
|---|---|
| `pos_id` / `pos_ids` | id chunk trả lời được câu hỏi, tra trong `chunks.jsonl` của nhóm |
| `method` | `llm` hoặc `heading` |
| `style` | `patient`, `expert`, `keyword` (câu hỏi LLM; câu thứ 4, 5 mang `patient`, `expert`); `heading` (câu hỏi có sẵn) |
| `lang_pair` | ngôn ngữ câu hỏi - ngôn ngữ chunk: `vi-vi` hoặc `vi-en` |
| `prompt_version` | 8 ký tự đầu hash SHA-1 của file prompt; sửa prompt thì giá trị này đổi theo |

`qid` được đánh lại mỗi lần chạy `merge` / `heading`. Để tham chiếu ổn định, dùng cặp (`pos_id`, `query`).

## Prompt

Prompt nằm ở [prompts/query_generation.txt](prompts/query_generation.txt), dùng chung cho mọi backend. Các chỗ
`{title}`, `{heading}` và `{text}` được thay bằng nội dung chunk. Heading được bỏ khỏi đầu đoạn văn (để câu hỏi không chép
lại heading), và đoạn văn được cắt còn khoảng 1500 ký tự. Mỗi lần gọi xử lý một chunk, với `temperature` mặc định 0,7.

Sau khi sửa prompt, các chunk đã có câu hỏi không được sinh lại. Muốn sinh lại toàn bộ bằng prompt mới thì dùng một
`--out-dir` mới.

## Tham số

| Tham số | Lệnh | Ý nghĩa |
|---|---|---|
| `--group` | mọi lệnh | nhóm bệnh; `all` cho select, heading, status, merge |
| `--from`, `--to` | generate, manual-export, status | khoảng số thứ tự chunk trong nhóm (tính cả hai đầu) |
| `--limit` | generate, manual-export | số chunk tối đa trong lần chạy |
| `--target` | select, generate, manual-export, manual-import, status, merge | số cặp mỗi loại `vi-vi` / `vi-en` của một nhóm (mặc định 1500) |
| `--runner` | generate, manual-export, manual-import | tên runner ghi vào kết quả |
| `--backend` | generate | `gemini`, `openai`, `anthropic`, `ollama` |
| `--model` | generate | tên mô hình của backend |
| `--base-url` | generate | địa chỉ server tương thích OpenAI |
| `--generator` | generate, manual-import | tên mô hình ghi vào kết quả (generate: mặc định bằng `--model`) |
| `--workers` | generate | số request song song (mặc định 4; mô hình local nên để 1) |
| `--temperature` | generate | mặc định 0,7 |
| `--parts` | select | gợi ý chia danh sách của nhóm thành N khoảng |

## Xử lý sự cố

| Thông báo | Nguyên nhân, cách xử lý |
|---|---|
| `không thấy chunk của nhóm ...` | Sai đường dẫn: dùng `--data-dir`, `--chunks` hoặc đặt `FINETUNE_DATA_DIR` trong `.env` |
| `nhóm không đủ chunk cho ... câu hỏi` | Kể cả 5 câu mỗi chunk vẫn không đạt `--target`: chấp nhận ít hơn, hoặc lấy mẫu lại phía còn lại khi tạo triplet để cân bằng |
| `vi-vi và vi-en lệch ...` | Xem mục [Gộp](#5-gộp) |
| `thiếu GEMINI_API_KEY trong .env` | Điền khóa của backend đang dùng vào `.env` |
| `HTTP 429` | Vượt giới hạn tốc độ của API: giảm `--workers`, chạy lại sau (chunk lỗi không bị ghi) |
| `không đọc được JSON` / `cần 4 câu, nhận 3` | Mô hình trả về sai định dạng: chạy lại hoặc dùng mô hình lớn hơn |
| `id không có trong nhóm ...` (manual-import) | File kết quả thuộc nhóm khác: kiểm tra `--group` khớp tên file `pending_<nhóm>_*` |
| `chunk sinh từ chunks.jsonl khác (version ...)` | Có máy dùng `chunks.jsonl` khác của nhóm: chép lại cùng một file, so `corpus_version` in ở `status` |
| `chunk đã đổi nội dung từ lúc sinh câu hỏi` | Dữ liệu đã process lại: các câu hỏi đó cần kiểm tra lại hoặc sinh lại |

## Kiểm thử
```powershell
python -m pytest tests/finetune
```
Các test chạy offline, LLM được thay bằng backend giả.
