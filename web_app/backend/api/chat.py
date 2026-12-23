import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..core import jobs
from ..core.auth import current_user
from ..core.pipeline_manager import pipeline_manager
from ..db import repository
from ..schemas.chat import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["Chat"])

PING_SECONDS = 15


@router.post("")
async def chat_endpoint(req: ChatRequest, request: Request, user: dict = Depends(current_user)):
    """Gửi câu hỏi, nhận SSE: `conversation`, `progress` (tên bước), `final` hoặc `error`, rồi `done`.
    Mỗi câu hỏi được trả lời độc lập; cuộc trò chuyện chỉ dùng để nhóm tin nhắn."""
    question = req.question.strip()
    if not question:
        raise HTTPException(422, "Câu hỏi không được để trống")
    if not pipeline_manager.is_ready or not pipeline_manager.pipeline:
        raise HTTPException(503, "Hệ thống đang khởi động, vui lòng thử lại sau ít phút")
    try:
        position = jobs.reserve()
    except jobs.QueueFull:
        raise HTTPException(503, "Hệ thống đang bận trả lời các câu hỏi khác, vui lòng thử lại sau giây lát")
    try:
        conversation_id = await asyncio.to_thread(repository.start_turn, user["id"], question, req.conversation_id)
    except Exception:
        jobs.release_reservation()
        raise
    if conversation_id is None:
        jobs.release_reservation()
        raise HTTPException(404, "Không tìm thấy cuộc trò chuyện")

    history = []
    if req.conversation_id:
        try:
            history = await asyncio.to_thread(repository.recent_messages, conversation_id, 6, True)
        except Exception:
            history = []

    events = jobs.submit(pipeline_manager.pipeline, question, conversation_id, pipeline_manager.mock_mode, history=history)

    async def stream():
        yield jobs.sse("conversation", {"conversation_id": conversation_id})
        if position > 1:
            yield jobs.sse("progress", {"stage": "queued"})
        while True:
            if await request.is_disconnected():
                return  # pipeline vẫn chạy và tự lưu câu trả lời
            try:
                item = await asyncio.wait_for(events.get(), timeout=PING_SECONDS)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            if item is None:
                break
            yield jobs.sse(*item)
        yield jobs.sse("done", {})

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
