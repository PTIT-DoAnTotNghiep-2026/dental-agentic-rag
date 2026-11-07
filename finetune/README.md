# finetune

Phần huấn luyện và đánh giá mô hình của hệ thống [dental-agentic-rag](../README.md):
- **Embedding (Tool 1):** mỗi nhóm bệnh một mô hình bge-m3 fine-tune riêng.
- **LLM điều phối:** một mô hình Qwen3.5 fine-tune bằng LoRA cho 3 chế độ ROUTE, CHECK, ANSWER.

Huấn luyện chạy trên GPU đám mây (molab). Code trong thư mục này đưa dữ liệu lên Hugging Face, lưu kết quả từng lần chạy
và đo mô hình.

Dữ liệu huấn luyện do `data_pipeline` tạo, gồm sinh câu hỏi, đào hard negative, dựng và tách dữ liệu SFT (module
`dental_data.finetune`, xem [../data_pipeline/dental_data/finetune/README.md](../data_pipeline/dental_data/finetune/README.md)).
Phần này chỉ đọc file đầu ra trong `../data_pipeline/data/data_final/`, không import code của `data_pipeline`.

## Cài đặt

Windows (PowerShell), trong thư mục `finetune/`:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
hf auth login
```

## Cấu trúc

```
finetune/
  scripts/
    upload_finetune_data.py           đưa dữ liệu embedding của một nhóm lên dataset riêng tư trên Hugging Face
    save_finetune_run.py              gắn tag một lần fine-tune embedding, chép báo cáo về reports/embedding/
    upload_orchestrator_data.py       đưa dữ liệu SFT của LLM điều phối lên dataset riêng tư trên Hugging Face
    benchmark_orchestrator_models.py  đo các mô hình Ollama trên 3 chế độ (một file, chạy được ở máy khác)
  reports/embedding/                  báo cáo các lần fine-tune embedding
```

## Quy trình

| Bước | Thư mục | Lệnh |
|---|---|---|
| Dựng dữ liệu embedding | `data_pipeline/` | `python -m dental_data.finetune.queries ...`, `python -m dental_data.finetune.negatives ...` |
| Dựng và tách dữ liệu SFT điều phối | `data_pipeline/` | `python -m dental_data.finetune.orchestrator ...`, `python scripts/split_orchestrator_sft.py` |
| Đưa dữ liệu lên Hugging Face | `finetune/` | `python scripts/upload_finetune_data.py --group <nhóm>`, `python scripts/upload_orchestrator_data.py` |
| Huấn luyện | molab | notebook theo hướng dẫn molab |
| Lưu kết quả lần chạy embedding | `finetune/` | `python scripts/save_finetune_run.py --run <tên> --group <nhóm>` |
| Nạp vector đã fine-tune vào PostgreSQL | `data_pipeline/` | `python -m dental_data.finetune.load_db ...` |
| Đo mô hình điều phối | máy có GPU và Ollama | `python scripts/benchmark_orchestrator_models.py` |
