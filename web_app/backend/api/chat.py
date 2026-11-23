from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse

from ..core.adapter import sse_event_stream
from ..core.pipeline_manager import pipeline_manager
from ..schemas.chat import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["Chat"])


@router.post("")
async def chat_endpoint(req: ChatRequest, request: Request):
    """Endpoint gửi câu hỏi và nhận về Server-Sent Events (SSE) theo các bước của Agent."""
    if not pipeline_manager.is_ready or not pipeline_manager.pipeline:
        raise HTTPException(
            status_code=503,
            detail="Hệ thống Agentic RAG đang khởi động hoặc chưa sẵn sàng. Vui lòng thử lại sau 30 giây."
        )

    try:
        q_text = req.effective_question
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    event_generator = sse_event_stream(
        pipeline=pipeline_manager.pipeline,
        question=q_text,
        request=request,
        group_override=req.effective_group
    )

    return StreamingResponse(
        event_generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )
