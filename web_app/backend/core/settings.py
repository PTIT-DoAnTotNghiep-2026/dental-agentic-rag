import os
from dataclasses import dataclass
from pathlib import Path
# Tìm file .env ở thư mục gốc dental-agentic-rag
ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT_DIR / ".env")
except ImportError:
    pass

# Đảm bảo cache Hugging Face & PyTorch luôn nằm trên ổ D
DEFAULT_CACHE_DIR = ROOT_DIR / ".hf_cache"
DEFAULT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("HF_HOME", str(DEFAULT_CACHE_DIR))
os.environ.setdefault("TRANSFORMERS_CACHE", str(DEFAULT_CACHE_DIR / "transformers"))
os.environ.setdefault("HF_HUB_CACHE", str(DEFAULT_CACHE_DIR / "hub"))
os.environ.setdefault("TORCH_HOME", str(ROOT_DIR / ".torch_cache"))


@dataclass
class Settings:
    PROJECT_NAME: str = "Dental Agentic RAG Web App"
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Cấu hình Ollama LLM
    OLLAMA_URL: str = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "dental-orchestrator")
    NUM_CTX: int = int(os.getenv("NUM_CTX", "8192"))

    # Cấu hình Hugging Face và kho lưu trữ mô hình
    HF_TOKEN: str | None = os.getenv("HF_TOKEN") or os.getenv("ORCH_HF_TOKEN")
    ORCH_HF_USER: str = os.getenv("ORCH_HF_USER", "liamnguci11")
    ORCH_MODEL_NAME: str = os.getenv("ORCH_MODEL_NAME", "qwen3.5-4b-orchestrator-merged")
    GGUF_REPO: str = os.getenv("GGUF_REPO", "liamnguci11/qwen3.5-4b-orchestrator-gguf")
    GGUF_FILE: str = os.getenv("GGUF_FILE", "orchestrator-q4_k_m.gguf")

    # Cấu hình Mô hình Nhúng BGE-M3 và Tool 1 (Retriever)
    EMBED_KEEP: int = 1
    E2E_EMBED_DEVICE: str = os.getenv("E2E_EMBED_DEVICE", "cuda")  # cuda hoặc cpu
    FINAL_K: int = 5
    PIPELINE_VERSION: str = "qwen3.5-4b-orchestrator+bge-m3-ft-v2"
    MAINTENANCE_INTERVAL_SECONDS: int = int(os.getenv("MAINTENANCE_INTERVAL_SECONDS", "21600"))

    # Cấu hình CSDL PostgreSQL và Semantic Cache pgvector
    POSTGRES_DB: str = os.getenv("POSTGRES_DB", "dental_rag")
    POSTGRES_USER: str = os.getenv("POSTGRES_USER", "postgres")
    POSTGRES_PASSWORD: str = os.getenv("POSTGRES_PASSWORD", "postgres123")
    POSTGRES_PORT: int = int(os.getenv("POSTGRES_PORT", "5433"))
    POSTGRES_HOST: str = os.getenv("POSTGRES_HOST", "127.0.0.1")

    # Giới hạn hàng đợi và thư mục làm việc
    MAX_QUEUE_SIZE: int = 3
    WORK_DIR: Path = ROOT_DIR / "benchmark_laptop_work"

    # Tài khoản: admin được tạo khi khởi động nếu chưa có; cookie phiên chỉ gửi qua HTTPS khi bật SECURE
    ADMIN_USERNAME: str = os.getenv("ADMIN_USERNAME", "")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "")
    SESSION_COOKIE_SECURE: bool = os.getenv("SESSION_COOKIE_SECURE", "false").lower() in ("1", "true")
    # Chuỗi kết nối riêng cho bảng của web app (vd. DB kiểm thử); bỏ trống thì dùng POSTGRES_*
    APP_DATABASE_URL: str = os.getenv("APP_DATABASE_URL", "")

    @property
    def database_url(self) -> str:
        return f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

    @property
    def app_database_url(self) -> str:
        return self.APP_DATABASE_URL or self.database_url


settings = Settings()

