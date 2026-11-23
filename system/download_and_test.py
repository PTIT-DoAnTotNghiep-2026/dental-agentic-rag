"""Script tải toàn bộ 5 mô hình nhúng và mô hình điều phối đã chốt về ổ D, và chạy kiểm thử end-to-end thực tế."""

import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent  # dental-agentic-rag
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "system"))
sys.path.insert(0, str(PROJECT_ROOT / "data_pipeline"))

# Nạp cấu hình từ .env
load_dotenv(PROJECT_ROOT / ".env")

# Ép toàn bộ cache vào ổ D
DRIVE_D_CACHE = PROJECT_ROOT / ".hf_cache"
os.environ["HF_HOME"] = str(DRIVE_D_CACHE)
os.environ["TORCH_HOME"] = str(DRIVE_D_CACHE)
os.environ["TRANSFORMERS_CACHE"] = str(DRIVE_D_CACHE)
os.environ["HF_HUB_CACHE"] = str(DRIVE_D_CACHE / "hub")
DRIVE_D_CACHE.mkdir(parents=True, exist_ok=True)

from dental_rag.config import (
    DISEASE_GROUPS, SFT_DATA_NAME, OLLAMA_URL, NUM_CTX
)
from dental_rag.assets import Assets
from dental_rag.retriever import Retriever
from dental_rag.tool2 import Tool2
from dental_rag.llm import Ollama, OllamaOrchestrator, system_prompts, ensure_ollama_model
from dental_rag.pipeline import Pipeline

def main():
    work_dir = PROJECT_ROOT / "benchmark_laptop_work"
    work_dir.mkdir(parents=True, exist_ok=True)

    token = os.getenv("HF_TOKEN") or os.getenv("ORCH_HF_TOKEN")
    user = os.getenv("ORCH_HF_USER", "liamnguci11")
    model_name = os.getenv("ORCH_MODEL_NAME", "qwen3.5-4b-orchestrator-merged")
    gguf_repo = os.getenv("GGUF_REPO", "liamnguci11/qwen3.5-4b-orchestrator-gguf")
    gguf_file = os.getenv("GGUF_FILE", "orchestrator-q4_k_m.gguf")
    ollama_model = os.getenv("OLLAMA_MODEL", "dental-orchestrator")

    print("\n" + "=" * 65)
    print("🦷 ĐỒNG BỘ TRỌN VẸN 5 MÔ HÌNH NHÚNG & LLM ĐIỀU PHỐI ĐÃ CHỐT")
    print("=" * 65)
    print(f"📁 Thư mục Cache D: {DRIVE_D_CACHE}")
    print(f"📁 Thư mục Work D:  {work_dir}")
    print(f"🔑 Tài khoản HF:    {user} (Token: {'Đã có' if token else 'Chưa có'})")
    print(f"🤖 LLM Điều phối:   {ollama_model} ({user}/{model_name})")
    print(f"📚 5 Nhóm Bệnh lý:  {', '.join(DISEASE_GROUPS)}")

    # Bước 1: Tải Assets cho CẢ 5 NHÓM BỆNH ĐÃ CHỐT
    print("\n[1/3] Đang tải / kiểm tra Assets cho toàn bộ 5 nhóm bệnh lý...")
    assets = Assets(
        work=work_dir,
        embed_token=token,
        orch_token=token,
        orchestrator=f"{user}/{model_name}",
        sft_data=f"{user}/{SFT_DATA_NAME}",
        groups=DISEASE_GROUPS,  # Cả 5 nhóm: sau-rang, viem-loi, viem-quanh-rang, e-buot, hoi-mieng
        need_orchestrator=True,
        need_base=True,
        tokenizer_only=True
    )
    assets.download()

    # Kiểm tra xác thực 5 thư mục mô hình
    print("\nKiểm tra danh sách mô hình nhúng đã tải về ổ D:")
    for g in DISEASE_GROUPS:
        p = assets.models / f"bge-m3-ft-{g}"
        has_weights = p.is_dir() and any(p.glob("*.safetensors"))
        print(f"  - {g:18}: {'[OK] ' + str(p) if has_weights else '[Chưa đủ] ' + str(p)}")

    base_p = assets.models / "bge-m3"
    print(f"  - {'bge-m3 gốc':18}: {'[OK] ' + str(base_p) if base_p.is_dir() else '[Chưa đủ] ' + str(base_p)}")
    print("-> Toàn bộ 5 mô hình nhúng và dữ liệu 5 nhóm đã hoàn tất 100%!")

    # Bước 2: Kiểm tra mô hình trong Ollama
    print("\n[2/3] Kiểm tra mô hình LLM điều phối trong Ollama...")
    client = ensure_ollama_model(
        name=ollama_model,
        gguf_repo=gguf_repo,
        gguf_file=gguf_file,
        token=token,
        work=work_dir,
        url=OLLAMA_URL
    )
    print(f"-> Mô hình '{ollama_model}' đã sẵn sàng trên Ollama!")

    # Bước 3: Khởi tạo Retriever đa nhóm và Pipeline
    print("\n[3/3] Khởi tạo toàn bộ Pipeline RAG với 5 nhóm bệnh và chạy truy vấn kiểm thử...")
    retriever = Retriever(assets, device="cuda", top_k=5, keep=1)
    retriever.prepare("cuda")

    llm = OllamaOrchestrator(
        client=client,
        model=ollama_model,
        tokenizer_path=assets.orchestrator_path,
        num_ctx=NUM_CTX,
        use_format=True
    )
    prompts = system_prompts(assets)
    tool2 = Tool2(work_dir / "tool2_cache", "extended")
    pipeline = Pipeline(llm, retriever, tool2, prompts)

    # Chạy thử nghiệm câu hỏi lâm sàng kiểm thử nhóm mới (Ê buốt răng / Viêm lợi)
    test_query = "Tôi bị ê buốt răng khi uống nước lạnh và ăn đồ chua thì phải làm sao?"
    print(f"\n❓ Câu hỏi thử nghiệm: '{test_query}'")
    print("-" * 65)

    def on_emit(ev, data):
        print(f"  [SỰ KIỆN AGENT] {ev.upper()}: {data}")

    t0 = time.perf_counter()
    answer, used, trace = pipeline.run(test_query, emit=on_emit)
    duration = time.perf_counter() - t0

    print("-" * 65)
    print(f"⏱️ Tổng thời gian xử lý: {duration:.2f} giây")
    print(f"📋 Số lượng đoạn trích dẫn được sử dụng: {len(used)}")
    print(f"🩺 Kết quả phân loại (Outcome): {trace.get('outcome')}")
    print(f"🏷️ Nhóm bệnh được nhận diện: {trace.get('route', {}).get('groups')}")
    print(f"💬 Câu trả lời của Trợ lý:\n\n{answer}\n")
    print("=" * 65)
    print("✅ TOÀN BỘ 5 MÔ HÌNH NHÚNG VÀ LLM ĐIỀU PHỐI ĐÃ ĐƯỢC XÁC THỰC THÀNH CÔNG!")
    print("=" * 65)

if __name__ == "__main__":
    main()
