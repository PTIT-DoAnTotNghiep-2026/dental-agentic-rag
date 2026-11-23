import logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .core.settings import settings
from .core.pipeline_manager import pipeline_manager
from .api import chat, health, feedback

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("dental_web.main")

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Vòng đời ứng dụng: Khởi tạo Pipeline khi bật, giải phóng tài nguyên khi tắt."""
    logger.info("Đang khởi động Dental Agentic RAG Web App...")
    # Khởi tạo mô hình & pipeline
    pipeline_manager.initialize()
    yield
    logger.info("Đang tắt Dental Agentic RAG Web App...")


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Ứng dụng Web Tư vấn Nha khoa sử dụng Agentic RAG (Qwen3.5-4B + BGE-M3 Fine-tuned)",
    version="1.0.0",
    lifespan=lifespan
)

# Cấu hình CORS để phục vụ cả lúc phát triển (Vite port 5173) lẫn lúc chạy thật
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Gắn các API Routers
app.include_router(chat.router)
app.include_router(health.router)
app.include_router(feedback.router)


# Mount Frontend tĩnh nếu đã được build
if FRONTEND_DIST.is_dir() and (FRONTEND_DIST / "index.html").is_file():
    logger.info("Mount thư mục Frontend tĩnh từ: %s", FRONTEND_DIST)
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
else:
    @app.get("/", response_class=HTMLResponse)
    def index_fallback():
        return f"""
        <!DOCTYPE html>
        <html lang="vi">
        <head>
            <meta charset="UTF-8">
            <title>{settings.PROJECT_NAME}</title>
            <style>
                body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; background: #f0f4f8; }}
                .card {{ background: white; padding: 2rem 3rem; border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.08); max-width: 600px; text-align: center; }}
                h1 {{ color: #0284c7; margin-bottom: 0.5rem; }}
                p {{ color: #475569; line-height: 1.6; }}
                .badge {{ display: inline-block; background: #e0f2fe; color: #0369a1; padding: 4px 12px; border-radius: 9999px; font-size: 0.875rem; font-weight: 600; margin-bottom: 1rem; }}
                .links a {{ color: #0284c7; text-decoration: none; font-weight: 500; margin: 0 10px; }}
            </style>
        </head>
        <body>
            <div class="card">
                <span class="badge">Backend API Đang Chạy Sẵn Sàng</span>
                <h1>{settings.PROJECT_NAME}</h1>
                <p>Backend FastAPI đã khởi động thành công. Tài liệu API có sẵn tại:</p>
                <div class="links">
                    <a href="/docs" target="_blank">Swagger UI (/docs)</a> |
                    <a href="/redoc" target="_blank">ReDoc (/redoc)</a> |
                    <a href="/api/health" target="_blank">Health Check (/api/health)</a>
                </div>
                <p style="margin-top: 1.5rem; font-size: 0.85rem; color: #94a3b8;">Frontend React đang được biên dịch vào thư mục <code>dist/</code>...</p>
            </div>
        </body>
        </html>
        """
