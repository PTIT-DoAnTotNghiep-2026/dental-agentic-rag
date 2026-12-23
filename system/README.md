# system

Code của hệ thống hỏi đáp [dental-agentic-rag](../README.md), package Python `dental_rag`. Một câu hỏi đi qua:

0. **Rút gọn ngữ cảnh** (`context.py`, tùy chọn khi gọi từ web app nhiều lượt). Chỉ chạy khi có lịch sử, câu hỏi mang
   tính quy chiếu và **không** thuộc trường hợp cấp cứu (`emergency_rule`); chuyển câu nối tiếp thành câu độc lập để
   giữ đúng phân phối đơn lượt cho ROUTE và `QAStore`.
1. **ROUTE.** LLM điều phối phân loại an toàn, phạm vi, nhóm bệnh, công cụ và viết lại truy vấn (tiếng Việt + tiếng Anh).
   Luật từ khóa cấp cứu (có dấu, không dấu và dấu hiệu nguy hiểm toàn thân) chỉ nâng mức an toàn, không bao giờ hạ.
2. **CSDL hỏi đáp** (`qa_store.py`, tùy chọn). Câu lành tính được tra trong PostgreSQL, chỉ so với các câu đã lưu cùng
   nhóm bệnh, phạm vi, công cụ, `pipeline_version` và khớp chính xác tập `guard_tokens` (kèm tên biệt dược VN, `attrs-v2`)
   cùng `intent`.
3. **Tool 1 / Tool 2.** Tool 1 tìm kiếm lai (vector + BM25, gộp RRF cân bằng ngôn ngữ & trọng số uy tín nguồn) trên
   kho của từng nhóm bệnh, tách theo ngôn ngữ. Tool 2 ánh xạ biệt dược VN ↔ hoạt chất quốc tế, gọi chuỗi API y khoa mở
   và cắt cửa sổ đoạn văn theo từ khóa câu hỏi.
4. **CHECK.** LLM điều phối chấm mức đủ bằng chứng và chọn đoạn làm bằng chứng; chưa đủ thì truy vấn lại tối đa 1 lần.
5. **ANSWER, Hậu kiểm & Nạp tri thức chờ duyệt.** LLM điều phối viết câu trả lời từ các đoạn bằng chứng; `post_check`
   xóa `[n]`, xóa ký tự ngoại lai (CJK & dấu câu toàn độ rộng), cắt câu kê liều cá nhân (an toàn với số thập phân và
   gạch đầu dòng), tự bổ sung `"Lưu ý:"` và lời nhắc đi khám; kiểm tra 7 luật trong `rules.answer_rules()`. Với câu đạt
   `sufficient` có dùng Tool 2, `kb_ingest.py` tự động nạp đoạn Tool 2 vào trạng thái `quarantined` chờ quản trị viên duyệt.

Sơ đồ: [../docs/agentic_rag_architecture.png](../docs/agentic_rag_architecture.png).

## Cấu trúc

```
system/
  dental_rag/
    config.py       tài khoản Hugging Face, nhóm bệnh, trọng số RRF/nguồn, từ điển biệt dược VN, JSON schema ROUTE/CHECK, luật an toàn & CJK
    common.py       hàm dùng chung: log, JSONL, chuẩn hóa vector, cắt đoạn văn, GPU, thông tin máy
    context.py      rút gọn ngữ cảnh hội thoại nhiều lượt trước ROUTE (bỏ qua ca cấp cứu và câu độc lập)
    assets.py       tải dữ liệu và mô hình từ Hugging Face vào thư mục làm việc
    embedding.py    mô hình nhúng bge-m3, vector chunk lưu trên đĩa
    search.py       BM25, tìm vector chính xác, Reciprocal Rank Fusion (hỗ trợ trọng số ngôn ngữ & uy tín nguồn)
    retriever.py    Tool 1: tìm kiếm lai theo nhóm bệnh và ngôn ngữ, kho trên bộ nhớ (`use_v2_scoring=True`, có thể tắt về v1)
    pg_retriever.py Tool 1 trên PostgreSQL + pgvector (chỉ lấy `status = 'active'`, hỗ trợ `invalidate_group()`); cùng kết quả với retriever.py
    kb_quality.py   Lớp 3: phân tầng nguồn (Tier 1–4 cho 12 nguồn) & lọc mẹo dân gian DIY chưa kiểm chứng ở Tier 1 (giữ nguyên Tier 2–4 và câu cảnh báo)
    kb_store.py     đồng bộ kho curated vào PostgreSQL (giữ nguyên `api_ingested`), `activate_chunk`, `retire_chunk`, `backfill_missing_embeddings`
    kb_ingest.py    nạp tự động đoạn Tool 2 đã qua CHECK (`sufficient`) vào `dental_clinic_knowledge` ở trạng thái `quarantined`
    tool2.py        Tool 2: ánh xạ biệt dược VN -> INN, openFDA, DailyMed, MedlinePlus, PubMed, Europe PMC, StatPearls, cắt cửa sổ đoạn theo câu hỏi
    llm.py          LLM điều phối chạy bằng Ollama (GGUF) hoặc transformers; đọc JSON đầu ra
    rules.py        7 luật kiểm tra đầu ra ANSWER (`no_citation`, `numbers_in_source`, `no_personal_dose`, `has_disclaimer`, `has_visit_reminder`, `min_length`, `no_foreign_script`)
    pipeline.py     lớp Pipeline: ghép các bước trên thành luồng xử lý một câu hỏi
    qa_store.py     CSDL hỏi đáp trên PostgreSQL + pgvector (`attrs-v2`, `backfill_attrs`, lược đồ: ../init.sql)
  pyproject.toml    khai báo package để cài bằng pip
  requirements.txt
```

## Hai bản Tool 1

Hai bản tìm kiếm lai giống nhau về thuật toán (vector và BM25 tách theo ngôn ngữ, gộp RRF), khác nơi đặt kho:

| Bản | Kho đoạn văn và vector | Dùng ở |
|---|---|---|
| `Retriever` (`retriever.py`) | đọc từ thư mục làm việc vào bộ nhớ | script benchmark, notebook molab (không có PostgreSQL) |
| `PgRetriever` (`pg_retriever.py`) | bảng `dental_clinic_knowledge`, `chunk_embeddings`, `kb_group_chunks` trong PostgreSQL + pgvector (mục 1, 2, 2.1 của `../init.sql`) | web app |

`kb_store.sync_knowledge` nạp kho curated của từng nhóm từ thư mục làm việc vào CSDL: đúng tập đoạn trong
`<nhóm>/chunks.jsonl`, theo thứ tự dòng của file, kèm vector của mô hình nhúng của nhóm (nhóm không đổi thì bỏ qua
nhờ `kb_sync_state`), đồng thời bảo toàn các đoạn `origin = 'api_ingested'` đã được quản trị viên duyệt. Khi khởi
động chế độ thật, `kb_store.backfill_missing_embeddings` tự động nhúng bổ sung mọi đoạn còn thiếu trong view
`v_chunks_missing_embedding`.

`PgRetriever` cho đúng cùng danh sách đoạn với `Retriever` (cả bản v2 `use_v2_scoring=True` và bản v1
`use_v2_scoring=False`): chỉ truy xuất đoạn có `status = 'active'`, tìm vector bằng pgvector quét toàn bộ (không qua
index HNSW, vốn tìm gần đúng), rồi tính lại điểm các ứng viên bằng cùng hàm `dense_search`. Sau khi quản trị viên
duyệt hoặc ngừng dùng đoạn tri thức, `PgRetriever.invalidate_group()` làm mới chỉ mục BM25 của nhóm liên quan ngay
mà không cần khởi động lại máy chủ. Kiểm tra trên kho thật của 5 nhóm (cần PostgreSQL và thư mục làm việc đã tải dữ
liệu): `python -m pytest tests/integration/test_pg_retriever_real_data.py`.

## Cách dùng

Cài package ở chế độ editable (sửa code trong `system/dental_rag/` có hiệu lực ngay, không cần cài lại), chạy ở thư
mục gốc của repo:

```bash
pip install -e system              # tối thiểu: đủ để import (vd web app ở chế độ mock)
pip install -e "system[model,db]"  # chạy mô hình thật (torch, transformers) và CSDL hỏi đáp (psycopg)
```

Nhóm tùy chọn: `model` (torch, transformers), `lora` (peft), `db` (psycopg), `sysinfo` (psutil). Nên cài torch
trước theo hướng dẫn của PyTorch để có bản CUDA. Các script trong [../finetune/scripts/](../finetune/README.md) vẫn
tự tìm package khi chưa cài (trên molab, package được tải lên cạnh script).

```python
from dental_rag.assets import Assets
from dental_rag.llm import Ollama, OllamaOrchestrator, system_prompts
from dental_rag.pipeline import Pipeline
from dental_rag.retriever import Retriever
from dental_rag.tool2 import Tool2

assets = Assets(work_dir, embed_token, orch_token, "<tài khoản>/qwen3.5-4b-orchestrator-merged",
                "<tài khoản>/dental-orchestrator-sft", groups=["hoi-mieng"], need_orchestrator=True,
                need_base=False, tokenizer_only=True)
assets.download()
retriever = Retriever(assets, "cuda")
retriever.prepare("cuda")
llm = OllamaOrchestrator(Ollama(), "dental-orchestrator", assets.orchestrator_path)
pipeline = Pipeline(llm, retriever, Tool2(work_dir / "tool2_cache"), system_prompts(assets))
reply, used, trace = pipeline.run("Vì sao buổi sáng ngủ dậy hay bị hôi miệng?")
```

`work_dir` là một `pathlib.Path`. Hỏi thử trên terminal: `python finetune/scripts/benchmark_system.py --group hoi-mieng --chat`.
Hỏi thử trên molab với khung chat: [../finetune/notebooks/eval/chat_demo_molab.ipynb](../finetune/notebooks/eval/chat_demo_molab.ipynb).

Tài khoản Hugging Face chứa mô hình khai báo trong `dental_rag/config.py`; token đọc từ biến môi trường (xem đầu file
`finetune/scripts/benchmark_system.py`).

## Ghi chú đồng bộ

- `tool2.py` cùng logic với `data_pipeline/dental_data/finetune/orchestrator/tool2.py` (bản dùng khi tạo dữ liệu fine-tune).
  Sửa chuỗi nguồn ở một bên thì cập nhật bên kia, để dữ liệu huấn luyện và hệ thống gọi API giống nhau.
- JSON schema và luật ANSWER trong `config.py` cùng nội dung với `data_pipeline/dental_data/finetune/orchestrator/`
  (`schema.py`, `sft.py`) và `finetune/scripts/benchmark_orchestrator_models.py`.
- Sau khi sửa code trong thư mục này, chạy `python scripts/upload_benchmark_code.py` (trong `finetune/`) để các notebook
  molab dùng bản mới.
