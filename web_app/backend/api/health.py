import torch
from fastapi import APIRouter
from ..core.pipeline_manager import pipeline_manager
from ..core.settings import settings
from ..schemas.chat import HealthResponse

router = APIRouter(prefix="/api/health", tags=["System"])


@router.get("", response_model=HealthResponse)
async def health_check():
    """Kiểm tra trạng thái sẵn sàng của hệ thống, GPU VRAM, Ollama và CSDL."""
    gpu_available = torch.cuda.is_available()
    gpu_name = "NVIDIA GPU" if gpu_available else None
    vram_used = None
    vram_total = None

    if gpu_available:
        try:
            vram_used = round(torch.cuda.memory_allocated(0) / (1024 ** 2), 1)
            vram_total = round(torch.cuda.get_device_properties(0).total_memory / (1024 ** 2), 1)
        except Exception:
            pass

    return HealthResponse(
        status="ready" if pipeline_manager.is_ready else "initializing",
        ollama_connected=pipeline_manager.ollama_connected or pipeline_manager.mock_mode,
        ollama_model=settings.OLLAMA_MODEL + (" (Mock Mode)" if pipeline_manager.mock_mode else ""),
        gpu_available=gpu_available,
        gpu_name=gpu_name,
        vram_used_mb=vram_used,
        vram_total_mb=vram_total,
        db_connected=pipeline_manager.db_connected
    )
