from fastapi import APIRouter

from ..core.pipeline_manager import pipeline_manager
from ..core.settings import settings
from ..db import database
from ..schemas.chat import HealthResponse

router = APIRouter(prefix="/api/health", tags=["System"])


def _db_ok() -> bool:
    try:
        with database.connect() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:  # noqa: BLE001
        return False


@router.get("", response_model=HealthResponse)
def health_check():
    """Trạng thái hệ thống: pipeline, Ollama, DB, GPU. torch chỉ import khi có (chế độ mock không cần)."""
    gpu_available, gpu_name, vram_used, vram_total = False, None, None, None
    try:
        import torch
        gpu_available = torch.cuda.is_available()
        if gpu_available:
            gpu_name = torch.cuda.get_device_name(0)
            vram_used = round(torch.cuda.memory_allocated(0) / 2 ** 20, 1)
            vram_total = round(torch.cuda.get_device_properties(0).total_memory / 2 ** 20, 1)
    except Exception:  # noqa: BLE001
        pass
    return HealthResponse(
        status="ready" if pipeline_manager.is_ready else "initializing",
        mock_mode=pipeline_manager.mock_mode,
        ollama_connected=pipeline_manager.ollama_connected,
        ollama_model=settings.OLLAMA_MODEL,
        gpu_available=gpu_available,
        gpu_name=gpu_name,
        vram_used_mb=vram_used,
        vram_total_mb=vram_total,
        db_connected=_db_ok(),
    )
