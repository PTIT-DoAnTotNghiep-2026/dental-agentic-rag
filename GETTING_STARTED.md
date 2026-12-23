# Hướng dẫn triển khai

Tài liệu này gồm hai phần độc lập:

- **Bước 1–8: thu thập và xử lý dữ liệu nha khoa theo 5 nhóm bệnh** (`data_pipeline/`). Làm lần lượt trên một máy mới
  là có dữ liệu đã chia đoạn của một nhóm bệnh hoặc cả 5 nhóm.
- **Bước 9–14: chạy toàn hệ thống hỏi đáp** qua web app (mục [Chạy toàn hệ thống](#chạy-toàn-hệ-thống)). Phần này
  không cần chạy bước 1–8: mô hình, kho đoạn văn và vector được tải từ Hugging Face.

Mỗi bước có lệnh cho **Windows (PowerShell)** và **Linux / macOS (bash)**. Phần tổng quan dự án xem ở [README.md](README.md),
mô tả chi tiết phần dữ liệu xem ở [data_pipeline/README.md](data_pipeline/README.md).

## 1. Yêu cầu

| Thành phần | Yêu cầu |
|---|---|
| Python | 3.13 (dự án được kiểm thử với Python 3.13.3) |
| Git | bản bất kỳ |
| Mạng | truy cập được msdmanuals.com, medlineplus.gov, nidcr.nih.gov, ebi.ac.uk (Europe PMC), vnras.com, vinmec.com, tapchiyhoctphcm.vn |
| Ổ đĩa | vài trăm MB cho dữ liệu crawl của cả 5 nhóm (phần lớn là toàn văn Europe PMC) |

Không cần GPU, không cần tài khoản hay khóa API.

Kiểm tra phiên bản Python:

```powershell
# Windows
py -3.13 --version
```
```bash
# Linux / macOS
python3.13 --version
```

Chưa có Python 3.13: tải ở https://www.python.org/downloads/ (Windows: tích chọn "Add python.exe to PATH" khi cài).

## 2. Lấy mã nguồn

```bash
git clone <địa chỉ repo> dental-agentic-rag
cd dental-agentic-rag/data_pipeline
```

**Mọi lệnh từ đây trở đi chạy trong thư mục `data_pipeline/`.**

## 3. Tạo môi trường ảo và cài thư viện

Môi trường ảo (`.venv`) giữ thư viện của dự án tách khỏi Python của máy.

```powershell
# Windows (PowerShell)
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
```bash
# Linux / macOS
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

- Bật xong, dấu nhắc lệnh có tiền tố `(.venv)`. Mỗi lần mở terminal mới phải chạy lại lệnh bật (`Activate.ps1` hoặc
  `source .venv/bin/activate`).
- Windows báo `running scripts is disabled on this system` khi bật: chạy một lần
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, rồi bật lại.

## 4. Cấu hình `.env`

```powershell
# Windows
copy .env.example .env
```
```bash
# Linux / macOS
cp .env.example .env
```

Mở `.env` và điền:

| Biến | Bắt buộc | Ý nghĩa |
|---|---|---|
| `CONTACT_EMAIL` | có | Email gửi kèm mỗi request của crawler, để quản trị trang nguồn liên hệ khi có sự cố |

`.env` chứa thông tin riêng nên đã nằm trong `.gitignore`, không được commit.

## 5. Kiểm tra cài đặt

```bash
python -m pytest
```

Kết quả đúng: dòng cuối có dạng `154 passed in 1.0s` (số test tăng khi thêm nguồn hoặc câu mẫu `[examples]`), không có
`failed` hay `error`. Bộ test chạy offline, không gọi mạng.

## 6. Chạy thử

Xem 5 nhóm bệnh và các nguồn được bật cho từng nhóm:

```bash
python -m dental_data list
```
```
sau-rang         Sâu răng                        qd3108, msd, nidcr, medlineplus, europepmc, tapchiyhoctphcm, vinmec
viem-loi         Viêm lợi                        qd3108, msd, nidcr, medlineplus, europepmc, tapchiyhoctphcm, vinmec
viem-quanh-rang  Viêm quanh răng (viêm nha chu)  qd3108, msd, nidcr, medlineplus, europepmc, tapchiyhoctphcm, vinmec
e-buot           Ê buốt răng                     qd3108, msd, europepmc, tapchiyhoctphcm, vinmec
hoi-mieng        Hôi miệng                       msd, nidcr, medlineplus, europepmc, tapchiyhoctphcm, vinmec
```

Crawl thử một nguồn nhỏ (2 bài MSD của nhóm Hôi miệng, vài giây):

```bash
python -m dental_data crawl msd --topic hoi-mieng
```
```
===== hoi-mieng / msd =====
[plan] hoi-mieng: 2 bài MSD
[1/2] Hơi thở hôi
[2/2] Khô miệng
[done] hoi-mieng: 2 tài liệu -> ...\data_pipeline\data\hoi-mieng\msd.jsonl (+ .csv)
```

Ra đúng như trên là máy đã sẵn sàng crawl.

## 7. Crawl dữ liệu

Một nhóm bệnh, mọi nguồn được bật, có toàn văn bài báo Open Access:

```bash
python -m dental_data crawl all --topic hoi-mieng --fulltext
```

Cả 5 nhóm (thường mất khoảng 30–60 phút, phần lớn là Europe PMC):

```bash
python -m dental_data crawl all --topic all --fulltext
```

Id các nhóm: `sau-rang`, `viem-loi`, `viem-quanh-rang`, `e-buot`, `hoi-mieng`.

Một nguồn cho mọi nhóm, và chuyển dữ liệu của nguồn đó sang máy khác:

```bash
python -m dental_data crawl msd --topic all       # Europe PMC thêm --fulltext
python -m dental_data pack msd                    # -> data/packs/msd.zip
python -m dental_data unpack msd.zip              # trên máy nhận: giải nén vào data/, không ghi đè nguồn khác
```

- **Bị ngắt** (Ctrl+C, mất mạng): chạy lại đúng lệnh cũ. Bài Europe PMC đã có được bỏ qua, trang web đã tải được đọc lại từ
  bộ nhớ đệm `data/raw/`.
- **Một nguồn lỗi** không dừng các nguồn khác. Cuối lần chạy in `[done] lỗi ở: <nhóm>/<nguồn>`; chạy lại riêng nguồn đó, vd.
  `python -m dental_data crawl europepmc --topic hoi-mieng --fulltext`.
- **Lấy thêm bài Europe PMC**: mỗi lần chạy lấy tối đa 300 bài mới cho mỗi truy vấn; chạy lại để lấy tiếp, hoặc thêm
  `--max 0` để lấy hết trong một lần.

### Kết quả

```
data_pipeline/data/
  <nhóm>/<nguồn>.jsonl    tài liệu của một nhóm, mỗi dòng một tài liệu (JSON)
  <nhóm>/<nguồn>.csv      cùng nội dung, mỗi dòng một mục, mở được bằng Excel
  raw/<nguồn>/            HTML / XML / PDF gốc đã tải (bộ nhớ đệm)
```

Định dạng từng trường xem ở [data_pipeline/README.md, mục Định dạng dữ liệu](data_pipeline/README.md#định-dạng-dữ-liệu).

## 8. Xử lý dữ liệu

Làm sạch, lọc bài lạc đề, khử trùng lặp và chia đoạn cho một nhóm, hoặc cả 5 nhóm:

```bash
python -m dental_data process --topic hoi-mieng
python -m dental_data process --topic all
```

Mỗi nhóm được xử lý độc lập: lệnh đọc `data/<nhóm>/<nguồn>.jsonl` và dựng lại toàn bộ `data/<nhóm>/processed/`; nhóm
khác không bị đụng. Crawl thêm xong thì chạy lại lệnh này.

```
data_pipeline/data/<nhóm>/processed/
  chunks.jsonl (+ .csv)   các đoạn văn: dataset fine-tune mô hình embedding của nhóm
  documents.jsonl         tài liệu sau làm sạch, lọc
  rejected.jsonl          tài liệu bị loại kèm lý do
  process_report.json     tham số và số liệu từng bước của lần chạy
```

Muốn đổi tham số xử lý (độ dài đoạn, độ chặt của bộ lọc Europe PMC...) cho riêng một nhóm bệnh: bỏ dấu `#` ở mục `[process]`
cuối file `config/topics/<nhóm>.toml`. Chi tiết: [data_pipeline/README.md, mục Xử lý dữ liệu](data_pipeline/README.md#xử-lý-dữ-liệu-python--m-dental_data-process).

Thống kê và vẽ hình cho báo cáo, sau khi đã `process` các nhóm:

```bash
python -m dental_data stats
```

## Chạy toàn hệ thống

Các bước 9–14 dựng toàn bộ hệ thống trên một máy: PostgreSQL + pgvector, mô hình điều phối chạy trên Ollama, mô hình
nhúng của Tool 1, Tool 2 gọi API y khoa mở, và web app hỏi đáp. **Mọi lệnh từ bước 10 chạy ở thư mục gốc của repo**
(thư mục chứa `docker-compose.yml`), không phải trong `data_pipeline/`.

### 9. Yêu cầu

| Thành phần | Yêu cầu |
|---|---|
| Python | 3.13 (bản 3.10 trở lên đều dùng được) |
| Docker | Docker Desktop (Windows, macOS) hoặc Docker Engine + Compose (Linux), để chạy PostgreSQL + pgvector |
| Ollama | **0.40.16 trở lên**. Bản cũ hơn không nạp được file GGUF của mô hình điều phối |
| GPU | NVIDIA có CUDA, khuyến nghị. Không có GPU vẫn chạy được bằng CPU nhưng mỗi câu hỏi mất khoảng 3–5 phút |
| Ổ đĩa | khoảng 20 GB: 6 mô hình nhúng bge-m3 (~13 GB), file GGUF (~2,6 GB, Ollama giữ thêm một bản), dữ liệu (~0,5 GB) |
| Mạng | truy cập được huggingface.co (tải mô hình lần đầu) và các API của Tool 2: ncbi.nlm.nih.gov, nlm.nih.gov, ebi.ac.uk, api.fda.gov |

Không cần tài khoản hay khóa API: các repo mô hình và dữ liệu trên Hugging Face là công khai, các API của Tool 2 không
bắt buộc khóa.

Kiểm tra phiên bản:

```bash
docker --version
ollama --version        # phải từ 0.40.16 trở lên
```

Chưa có Ollama hoặc bản cũ: tải bản mới ở https://ollama.com/download. Sau khi cài, Ollama chạy nền và nghe ở
`http://127.0.0.1:11434`. Trên Linux, nếu chưa chạy thì bật bằng `ollama serve`.

### 10. Tạo môi trường ảo và cài thư viện

Môi trường ảo này đặt ở thư mục gốc, tách với `.venv` của `data_pipeline/`.

Cài PyTorch trước để có đúng bản cho máy. Máy có GPU NVIDIA: lấy lệnh cài bản CUDA ở https://pytorch.org/get-started/locally/.
Máy không có GPU: `pip install torch` (bản CPU).

```powershell
# Windows (PowerShell)
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install torch --index-url https://download.pytorch.org/whl/cu128   # bản CUDA; đổi theo trang pytorch.org
pip install -r web_app/requirements.txt
pip install -e "system[model,db]"
```
```bash
# Linux / macOS
python3.13 -m venv .venv
source .venv/bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cu128   # bản CUDA; đổi theo trang pytorch.org
pip install -r web_app/requirements.txt
pip install -e "system[model,db]"
```

`system[model,db]` cài package `dental_rag` (code của hệ thống hỏi đáp) kèm `transformers` và `psycopg`.

Kiểm tra PyTorch thấy GPU (in `True` là được; `False` thì chạy bằng CPU, xem bước 11):

```bash
python -c "import torch; print(torch.cuda.is_available())"
```

### 11. Cấu hình `.env`

```powershell
# Windows
copy .env.example .env
```
```bash
# Linux / macOS
cp .env.example .env
```

Giá trị mẫu trong `.env.example` chạy được ngay trên máy cá nhân. Các biến thường cần đổi:

| Biến | Ý nghĩa |
|---|---|
| `E2E_EMBED_DEVICE` | `cuda` (mặc định) hoặc `cpu` khi máy không có GPU NVIDIA |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | tài khoản quản trị, tạo khi web app khởi động lần đầu; dùng để đăng nhập trang `/admin` |
| `POSTGRES_PORT` | cổng PostgreSQL trên máy (mặc định 5433); đổi khi cổng đã bị chiếm |
| `HF_TOKEN`, `EMBED_HF_TOKEN`, `ORCH_HF_TOKEN` | **để trống**. Token sai hoặc hết hạn làm hỏng cả việc tải repo công khai (lỗi 401) |

### 12. Bật PostgreSQL

```bash
docker compose up -d postgres
docker compose ps        # cột STATUS của dental_postgres có "healthy" là sẵn sàng
```

Lần đầu, Docker tải image `pgvector/pgvector:pg16` và chạy `init.sql` để tạo lược đồ CSDL (kho tri thức, CSDL hỏi
đáp, bảng của web app). `init.sql` chỉ chạy khi volume dữ liệu còn trống. Volume tạo bằng bản cũ của repo có thể thiếu
bảng mới; xem mục [Sự cố](#sự-cố-khi-chạy-toàn-hệ-thống).

Tùy chọn: `docker compose up -d pgadmin` bật pgAdmin ở `http://127.0.0.1:5050` để xem dữ liệu (tài khoản
`PGADMIN_EMAIL`, `PGADMIN_PASSWORD` trong `.env`).

### 13. Chạy web app

Kiểm tra trước Ollama đang chạy (`ollama --version` không báo lỗi kết nối) và PostgreSQL ở trạng thái `healthy`, rồi:

```bash
python web_app/run_app.py
```

Lần khởi động đầu tiên app tự làm các việc sau (khoảng 10–30 phút, phần lớn là thời gian tải):

1. Tải từ Hugging Face vào `benchmark_laptop_work/`: 5 mô hình nhúng `bge-m3-ft-<nhóm>`, mô hình `BAAI/bge-m3`,
   dataset `dental-embedding-finetune` (đoạn văn, vector), tokenizer của mô hình điều phối và dataset
   `dental-orchestrator-sft` (lấy system prompt).
2. Nạp khoảng 22.500 đoạn văn của 5 nhóm bệnh và vector của từng nhóm vào PostgreSQL.
3. Tải file GGUF của mô hình điều phối và tạo mô hình `dental-orchestrator` trong Ollama (`ollama create`).

Các lần sau bỏ qua phần đã có, app sẵn sàng sau khoảng một phút. App in `Khởi tạo Dental Agentic RAG Pipeline thành
công` khi xong. Bước nào lỗi (Ollama chưa chạy, không tải được repo, không kết nối được DB) thì app dừng và in lý do;
app không tự chuyển sang câu trả lời giả.

Chỉ xem giao diện, không cần GPU, Ollama hay tải mô hình (vẫn cần PostgreSQL): `python web_app/run_app.py --mock`.
Câu trả lời ở chế độ này là câu trả lời giả.

### 14. Dùng thử

- Mở `http://127.0.0.1:8000`, đăng ký tài khoản mới hoặc đăng nhập bằng tài khoản quản trị trong `.env`.
- Đặt câu hỏi tiếng Việt, ví dụ: `Vì sao răng bị ê buốt khi uống nước lạnh?`, hoặc đặt tiếp câu hỏi nối tiếp trong
  cùng cuộc trò chuyện. Thân câu trả lời đã được lọc sạch chỉ số `[n]` và ký tự ngoại lai, đi kèm mục **Nguồn tham
  khảo** rút gọn, nút đánh giá **Hữu ích / Chưa chính xác** và phần `Lưu ý:` nhắc đi khám.
- Trang quản trị (tài khoản `admin` trong `.env`):
  - `http://127.0.0.1:8000/admin`: xem trace đầy đủ của từng câu trả lời (rút gọn ngữ cảnh, ROUTE, QA Store, Tool 1/2,
    CHECK, 7 luật ANSWER, phản hồi người dùng, thời gian từng bước).
  - `http://127.0.0.1:8000/admin/kb`: duyệt đoạn tri thức Tool 2 chờ duyệt (`quarantined`) vào kho hoặc ngừng dùng.
  - `http://127.0.0.1:8000/admin/cache`: giám sát `qa_lookup_log`, gán nhãn hiệu chỉnh ngưỡng và dọn mục hết hạn TTL.
- `http://127.0.0.1:8000/api/health` trả trạng thái pipeline, Ollama, DB, GPU; `http://127.0.0.1:8000/docs` là tài liệu API.
- Lưu ý nâng cấp từ bản cũ: chạy `python -m web_app.backend.db.database` một lần để tạo thêm bảng
  `chat_message_feedback` (an toàn với dữ liệu sẵn có nhờ `IF NOT EXISTS`).

Dừng: `Ctrl + C` ở terminal chạy app; `docker compose stop` dừng PostgreSQL (dữ liệu giữ nguyên trong volume).

Chi tiết về web app: [web_app/README.md](web_app/README.md). Luồng xử lý câu hỏi và hai bản Tool 1:
[system/README.md](system/README.md).

### Sự cố khi chạy toàn hệ thống

| Hiện tượng | Cách xử lý |
|---|---|
| `không kết nối được Ollama tại http://127.0.0.1:11434` | Mở ứng dụng Ollama (Windows, macOS) hoặc chạy `ollama serve` (Linux); kiểm tra `OLLAMA_URL` trong `.env` |
| Ollama báo lỗi khi nạp mô hình `dental-orchestrator` (thiếu tensor `blk.32`...) | Ollama cũ hơn 0.40.16: nâng cấp, rồi `ollama rm dental-orchestrator` và chạy lại app để tạo lại |
| `không đọc được model ...` hoặc lỗi 401 khi tải từ Hugging Face | Để trống `HF_TOKEN`, `EMBED_HF_TOKEN`, `ORCH_HF_TOKEN` trong `.env`; xóa biến môi trường `HF_TOKEN` của hệ thống nếu có |
| `Torch not compiled with CUDA enabled` hoặc lỗi CUDA khi nạp mô hình nhúng | Cài lại PyTorch bản CUDA (bước 10), hoặc đặt `E2E_EMBED_DEVICE=cpu` |
| Không kết nối được PostgreSQL | `docker compose ps` phải thấy `dental_postgres` ở trạng thái `healthy`; `POSTGRES_PORT` trong `.env` khớp cổng đã mở |
| App báo thiếu bảng của web app | Volume PostgreSQL tạo từ bản cũ của `init.sql`: chạy `python -m web_app.backend.db.database` một lần để tạo bảng còn thiếu |
| `port is already allocated` khi `docker compose up` | Cổng 5433 đã bị chiếm: đổi `POSTGRES_PORT` trong `.env` |
| Câu trả lời rất chậm (vài phút) | Mô hình nhúng đang chạy bằng CPU, hoặc Ollama chạy mô hình điều phối bằng CPU vì GPU không đủ bộ nhớ |

## Sự cố khi thu thập dữ liệu

| Hiện tượng | Cách xử lý |
|---|---|
| `py` hoặc `python3.13` không tìm thấy | Cài Python 3.13 (bước 1); Windows: cài lại và tích "Add python.exe to PATH" |
| `running scripts is disabled on this system` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` rồi bật lại môi trường ảo |
| `No module named dental_data` | Chưa đứng trong thư mục `data_pipeline/`, hoặc chưa bật môi trường ảo |
| `[lỗi] nhóm không tồn tại: ...` | Sai id nhóm; xem `python -m dental_data list` |
| `không đọc được .../robots.txt - dừng để an toàn` | Kiểm tra mạng (tường lửa, proxy); trang nguồn bị chặn từ mạng hiện tại |
| `[warn] toàn văn PMC...: too many 500 error` | Lỗi tạm thời của máy chủ Europe PMC; bài vẫn được lưu, chỉ thiếu toàn văn |
| Tiếng Việt in ra bị lỗi font (Windows) | Dùng Windows Terminal hoặc PowerShell 7 |

Các thông báo khác: xem [data_pipeline/README.md, mục Xử lý sự cố](data_pipeline/README.md#xử-lý-sự-cố).
