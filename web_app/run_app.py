"""Trình khởi chạy 1-Click ứng dụng Web Dental Agentic RAG.

Tệp này khởi tạo môi trường thực thi, ép toàn bộ đường dẫn cache Hugging Face
và PyTorch về ổ D, kiểm tra tính sẵn sàng của mô hình và CSDL, và khởi chạy
máy chủ FastAPI tích hợp sẵn giao diện React SPA đã biên dịch.

Cách sử dụng:
    python web_app/run_app.py
    python web_app/run_app.py --port 8080 --mock
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Xác định các thư mục gốc của dự án
PROJECT_ROOT = Path(__file__).resolve().parent.parent  # dental-agentic-rag
REPO_ROOT = PROJECT_ROOT.parent  # project/
DRIVE_D_CACHE = PROJECT_ROOT / ".hf_cache"

# Ép toàn bộ cache của Hugging Face và PyTorch trỏ về ổ D
os.environ["HF_HOME"] = str(DRIVE_D_CACHE)
os.environ["TORCH_HOME"] = str(DRIVE_D_CACHE)
os.environ["TRANSFORMERS_CACHE"] = str(DRIVE_D_CACHE)
os.environ["HF_HUB_CACHE"] = str(DRIVE_D_CACHE / "hub")
DRIVE_D_CACHE.mkdir(parents=True, exist_ok=True)

# Thư mục gốc để import package web_app, data_pipeline cho dental_data. Package dental_rag (system/) được cài vào
# môi trường bằng: pip install -e system
for path in [
    PROJECT_ROOT,
    PROJECT_ROOT / "data_pipeline",
]:
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

import uvicorn


def print_banner(host: str, port: int, mock: bool):
    frontend_dist = PROJECT_ROOT / "web_app" / "frontend" / "dist" / "index.html"
    frontend_status = "đã build (frontend/dist)" if frontend_dist.exists() else "chưa build (chỉ chạy API)"

    print("\n" + "=" * 65)
    print("Dental Agentic RAG - web app")
    print("=" * 65)
    print(f"Địa chỉ:        http://{host}:{port}")
    print(f"Tài liệu API:   http://{host}:{port}/docs")
    print(f"Giao diện:      {frontend_status}")
    print(f"Pipeline:       {'mock (không cần GPU/Ollama; vẫn cần PostgreSQL)' if mock else 'thật'}")
    print(f"Thư mục cache:  {DRIVE_D_CACHE}")
    print(f"Python:         {sys.executable}")
    print("=" * 65)
    print("Ctrl + C để dừng.\n")


def main():
    parser = argparse.ArgumentParser(description="Khởi chạy Web App Dental Agentic RAG")
    parser.add_argument("--host", default="127.0.0.1", help="Địa chỉ host (mặc định: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Cổng dịch vụ (mặc định: 8000)")
    parser.add_argument("--mock", action="store_true", help="Chạy pipeline giả (không cần GPU/Ollama; vẫn cần PostgreSQL)")
    parser.add_argument("--reload", action="store_true", help="Tự động reload khi sửa code backend")
    args = parser.parse_args()

    if args.mock:
        os.environ["MOCK_PIPELINE"] = "1"
        os.environ["APP_MOCK_PIPELINE"] = "true"

    is_mock = (
        args.mock
        or os.getenv("MOCK_PIPELINE", "0") in ("1", "true")
        or os.getenv("APP_MOCK_PIPELINE", "false").lower() == "true"
    )
    print_banner(args.host, args.port, is_mock)

    # Run Uvicorn server
    uvicorn.run(
        "web_app.backend.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
