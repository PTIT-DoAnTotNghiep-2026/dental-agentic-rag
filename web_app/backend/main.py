import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .api import admin, auth, chat, conversations, health
from .core.pipeline_manager import pipeline_manager
from .core.settings import settings
from .db import database, repository

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("dental_web.main")

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def init_database() -> None:
    """Kiểm tra bảng của web app (mục 6 của init.sql) và tạo tài khoản admin. Không kết nối được DB hoặc thiếu bảng
    thì dừng: lịch sử chat là bắt buộc."""
    database.configure(settings.app_database_url)
    try:
        database.check_schema()
    except database.MissingTablesError:
        raise
    except Exception as e:
        raise RuntimeError(
            f"Không kết nối được PostgreSQL ({type(e).__name__}: {e}). Bật DB bằng `docker compose up -d postgres` "
            "và kiểm tra POSTGRES_* trong .env.") from e
    repository.purge_expired_sessions()
    if settings.ADMIN_USERNAME and settings.ADMIN_PASSWORD:
        status = repository.ensure_admin(settings.ADMIN_USERNAME.strip().lower(), settings.ADMIN_PASSWORD)
        logger.info("Tài khoản admin '%s': %s", settings.ADMIN_USERNAME, status)
    else:
        logger.warning("Chưa đặt ADMIN_USERNAME / ADMIN_PASSWORD trong .env: chưa có tài khoản quản trị.")


async def _maintenance_loop(interval: int) -> None:
    """Tác vụ nền định kỳ dọn phiên hết hạn và đánh dấu `stale` các mục QA Cache đã quá TTL."""
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(repository.purge_expired_sessions)
            expired = await asyncio.to_thread(repository.expire_qa_entries)
            if expired:
                logger.info("Bảo trì định kỳ: đã đánh dấu hết hạn %d mục QA Cache.", expired)
        except Exception as e:  # noqa: BLE001
            logger.warning("Lỗi tác vụ bảo trì định kỳ: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_database()
    pipeline_manager.initialize()
    task = None
    if settings.MAINTENANCE_INTERVAL_SECONDS > 0:
        task = asyncio.create_task(_maintenance_loop(settings.MAINTENANCE_INTERVAL_SECONDS))
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(title=settings.PROJECT_NAME, version="2.0.0", lifespan=lifespan,
              description="Web app hỏi đáp nha khoa: Agentic RAG (Qwen3.5-4B + BGE-M3 fine-tuned)")

for router in (auth.router, conversations.router, chat.router, admin.router, health.router):
    app.include_router(router)

if (FRONTEND_DIST / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        """Giao diện một trang: mọi đường dẫn không phải API (/, /login, /admin...) trả index.html."""
        if path.startswith("api/"):
            raise HTTPException(404)
        file = (FRONTEND_DIST / path).resolve()
        if path and file.is_file() and FRONTEND_DIST in file.parents:
            return FileResponse(file)
        return FileResponse(FRONTEND_DIST / "index.html")
else:
    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index_fallback():
        return ("<!doctype html><meta charset='utf-8'><title>Dental Agentic RAG</title>"
                "<p>Backend đang chạy. Giao diện chưa được build: chạy <code>npm run build</code> trong "
                "<code>web_app/frontend</code>. Tài liệu API: <a href='/docs'>/docs</a>.</p>")
