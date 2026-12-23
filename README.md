# dental-agentic-rag: Agentic RAG tư vấn nha khoa

Hệ thống hỏi-đáp nha khoa tiếng Việt chạy cục bộ (LLM điều phối `Qwen3.5-4B` Q4_K_M qua Ollama + 5 mô hình nhúng
`bge-m3` tinh chỉnh theo nhóm bệnh). Trước khi phân loại, bộ rút gọn ngữ cảnh tùy chọn (`context.py`) viết lại câu
hỏi nối tiếp có quy chiếu thành câu độc lập (bỏ qua hoàn toàn với ca cấp cứu). Sau đó LLM điều phối tự chọn nguồn
tra cứu:
- **Tool 1: tri thức nội bộ.** PostgreSQL + pgvector, tìm kiếm lai BM25 + vector tách ngôn ngữ (Việt/Anh), dung hợp
  RRF cân bằng ngôn ngữ, phân tầng uy tín nguồn Tier 1–4 & lọc mẹo dân gian DIY ở nguồn Tier 1 (`kb_quality.py`,
  `use_v2_scoring`).
- **Tool 2: API y khoa mở theo chuỗi dự phòng.** RxNorm (kèm từ điển ánh xạ biệt dược Việt Nam ↔ hoạt chất quốc tế),
  openFDA, DailyMed, MedlinePlus / MedlinePlus Connect, StatPearls, PubMed và Europe PMC; chọn cửa sổ đoạn văn theo
  từ khóa câu hỏi.

Sau khi tra cứu, LLM kiểm tra bằng chứng (`CHECK`, truy vấn lại tối đa 1 lần) rồi tổng hợp câu trả lời tiếng Việt đã
lọc sạch `[n]`, ký tự ngoại lai (CJK) và câu kê liều cá nhân, đi kèm danh mục nguồn tham khảo rút gọn. Hệ thống có 5
lớp an toàn độc lập (khẩn cấp, xin kê đơn, đòi chẩn đoán, ngoài phạm vi, CSDL hỏi đáp an toàn) cùng quy trình nạp
đoạn Tool 2 vào hàng chờ `quarantined` để quản trị viên duyệt vào kho.

![Sơ đồ hệ thống](docs/agentic_rag_architecture.png)

**Cài đặt và chạy:** xem [GETTING_STARTED.md](GETTING_STARTED.md).

**Phạm vi:** 5 nhóm bệnh, mỗi nhóm khai báo trong một file ở
[data_pipeline/config/topics/](data_pipeline/config/topics/). Mỗi nhóm có một mô hình embedding riêng, fine-tune trên dữ liệu
của nhóm đó.
- Sâu răng
- Viêm lợi
- Viêm quanh răng (viêm nha chu)
- Ê buốt răng
- Hôi miệng

## Các phần

| Thư mục | Nội dung |
|---|---|
| [data_pipeline/](data_pipeline/README.md) | Thu thập dữ liệu từ 12 nguồn uy tín (QĐ 3108, MSD, các BV RHM, Vinmec, Tâm Anh, Sức khỏe & Đời sống, Tạp chí Y học TP.HCM, NIDCR, MedlinePlus, Europe PMC) cho 5 nhóm bệnh, làm sạch, gắn nhãn nhóm, chia đoạn |
| [system/](system/README.md) | Code của hệ thống hỏi đáp: rút gọn ngữ cảnh nhiều lượt, ROUTE → QAStore → Tool 1 / Tool 2 → CHECK → ANSWER, tìm kiếm lai, API y khoa mở, nạp đoạn Tool 2 (`quarantined`) và CSDL hỏi đáp trên PostgreSQL |
| [finetune/](finetune/README.md) | Huấn luyện và đánh giá: đưa dữ liệu fine-tune lên Hugging Face, lưu kết quả từng lần chạy, benchmark mô hình nhúng, LLM điều phối và toàn hệ thống |
| [web_app/](web_app/README.md) | Web app hỏi đáp (FastAPI + React 19 + Tailwind): tài khoản, lịch sử trò chuyện & phản hồi trong PostgreSQL, hội thoại nhiều lượt an toàn, streaming SSE đã lọc, nguồn tham khảo rút gọn, trang quản trị trace / duyệt tri thức (`/admin/kb`) / hiệu chỉnh QA Cache (`/admin/cache`) |

Mỗi phần nằm trong một thư mục riêng, có README và `requirements.txt`. `data_pipeline` và `finetune` có môi trường ảo
riêng; `system` là package `dental_rag`, cài vào môi trường của nơi dùng nó bằng `pip install -e system` (web app,
test ở `tests/`). Script trong `finetune/scripts/` và notebook molab vẫn tự tìm package khi chưa cài.

`data_pipeline` trao đổi với các phần khác qua file dữ liệu, không import code của nhau. Các script đánh giá trong
`finetune/scripts/` import package `dental_rag` của `system/`, để mọi phép đo chạy đúng code của hệ thống. Đầu ra chính
của `data_pipeline` là:
- `data_pipeline/data/<nhóm>/<nguồn>.jsonl`: tài liệu đã crawl của từng nhóm bệnh; mỗi thư mục là dataset của một mô hình.
- `data_pipeline/data/<nhóm>/processed/chunks.jsonl`: các đoạn văn của từng nhóm sau làm sạch, lọc, chia đoạn; gắn nhãn
  nhóm, kèm nguồn và giấy phép.

Định dạng của các file này mô tả trong [data_pipeline/README.md](data_pipeline/README.md#định-dạng-dữ-liệu).

## Cấu trúc
```
dental-agentic-rag/
  README.md                 tổng quan (file này)
  GETTING_STARTED.md        cài đặt và chạy
  docs/                     tài liệu chung của hệ thống (sơ đồ)
  data_pipeline/     thu thập và xử lý dữ liệu
    config/          topics/<nhóm>.toml (mỗi nhóm một file), sources/<nguồn>.toml (mỗi nguồn một file)
    dental_data/     package Python: python -m dental_data list | crawl | pack | unpack | process | stats
    tests/
    data/            (không có trong git) dữ liệu crawl và kết quả xử lý, tạo ra khi chạy
  system/            code của hệ thống hỏi đáp
    dental_rag/      package Python: pipeline, context, retriever/pg_retriever (Tool 1), tool2, llm, kb_store, kb_ingest, qa_store, ...
    pyproject.toml   cài package: pip install -e system
  web_app/           ứng dụng web 1 tiến trình (FastAPI + React/Vite SPA đóng gói sẵn trong frontend/dist)
  tests/             kiểm thử đơn vị và kiểm thử tích hợp (an toàn, streaming, Tool 1/2, multi-turn, KB/Admin, Web API)
  finetune/          huấn luyện và đánh giá mô hình embedding, LLM điều phối
    scripts/         đưa dữ liệu lên Hugging Face, lưu kết quả lần chạy, benchmark mô hình và cả hệ thống
    notebooks/       notebook molab: emb/ (fine-tune mô hình nhúng), llm/ (fine-tune LLM điều phối), eval/ (đánh giá, hỏi đáp thử)
    reports/         (không có trong git) báo cáo các lần chạy
  docker-compose.yml, init.sql   PostgreSQL + pgvector và lược đồ CSDL
```

## Bắt đầu nhanh
Windows (PowerShell); lệnh cho Linux / macOS và giải thích từng bước ở [GETTING_STARTED.md](GETTING_STARTED.md).
```powershell
git clone <url> dental-agentic-rag
cd dental-agentic-rag\data_pipeline
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env                                       # điền CONTACT_EMAIL
python -m pytest                                             # kiểm tra cài đặt
python -m dental_data list                                   # nhóm bệnh và nguồn dữ liệu
python -m dental_data crawl <nguồn> --topic all              # vd. crawl msd; Europe PMC thêm --fulltext
```
Dữ liệu (`data_pipeline/data/`) và file `.env` không có trong git; chạy lệnh crawl để tạo lại dữ liệu. Cấu hình nguồn,
thêm nguồn hoặc nhóm bệnh mới: [data_pipeline/README.md](data_pipeline/README.md).
