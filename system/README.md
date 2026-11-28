# system

Code của hệ thống hỏi đáp [dental-agentic-rag](../README.md), package Python `dental_rag`. Một câu hỏi đi qua:

1. **ROUTE.** LLM điều phối phân loại an toàn, phạm vi, nhóm bệnh, công cụ và viết lại truy vấn (tiếng Việt + tiếng Anh).
   Luật từ khóa cấp cứu chỉ nâng mức an toàn, không bao giờ hạ.
2. **CSDL hỏi đáp** (tùy chọn). Câu lành tính được tra trong PostgreSQL, chỉ so với các câu đã lưu cùng nhóm bệnh và
   cùng phạm vi.
3. **Tool 1 / Tool 2.** Tool 1 tìm kiếm lai (vector + BM25, gộp RRF) trên kho của từng nhóm bệnh, tách theo ngôn ngữ.
   Tool 2 gọi API y khoa mở theo chuỗi nguồn.
4. **CHECK.** LLM điều phối chấm mức đủ bằng chứng và chọn đoạn làm bằng chứng; chưa đủ thì truy vấn lại một lần.
5. **ANSWER.** LLM điều phối viết câu trả lời từ các đoạn bằng chứng, rồi câu trả lời được kiểm tra an toàn theo luật.

Sơ đồ: [../docs/agentic_rag_architecture.png](../docs/agentic_rag_architecture.png).

## Cấu trúc

```
system/
  dental_rag/
    config.py      tài khoản Hugging Face, nhóm bệnh, tham số tìm kiếm, JSON schema của ROUTE / CHECK, luật an toàn
    common.py      hàm dùng chung: log, JSONL, chuẩn hóa vector, cắt đoạn văn, GPU, thông tin máy
    assets.py      tải dữ liệu và mô hình từ Hugging Face vào thư mục làm việc
    embedding.py   mô hình nhúng bge-m3, vector chunk lưu trên đĩa
    search.py      BM25, tìm vector chính xác, Reciprocal Rank Fusion
    retriever.py   Tool 1: tìm kiếm lai theo nhóm bệnh và ngôn ngữ
    tool2.py       Tool 2: openFDA, DailyMed, MedlinePlus, PubMed, Europe PMC, StatPearls
    llm.py         LLM điều phối chạy bằng Ollama (GGUF) hoặc transformers; đọc JSON đầu ra
    rules.py       luật kiểm tra đầu ra của LLM điều phối
    pipeline.py    lớp Pipeline: ghép các bước trên thành luồng xử lý một câu hỏi
    qa_store.py    CSDL hỏi đáp trên PostgreSQL + pgvector (lược đồ: ../init.sql)
  pyproject.toml   khai báo package để cài bằng pip
  requirements.txt
```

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
