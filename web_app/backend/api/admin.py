"""Trang quản trị: xem mọi cuộc trò chuyện kèm trace của pipeline để kiểm tra hệ thống."""

from fastapi import APIRouter, Depends, HTTPException, Query

from ..core.auth import require_admin
from ..core.jobs import is_pending
from ..db import repository

router = APIRouter(prefix="/api/admin", tags=["Admin"], dependencies=[Depends(require_admin)])


@router.get("/conversations")
def conversations(username: str | None = None, outcome: str | None = None,
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    rows, total = repository.admin_conversations(username, outcome, limit, offset)
    return {"total": total, "items": [{**r, "id": str(r["id"])} for r in rows],
            "outcomes": repository.admin_outcomes()}


@router.get("/conversations/{conversation_id}")
def conversation(conversation_id: str):
    conv = repository.admin_conversation(conversation_id)
    if conv is None:
        raise HTTPException(404, "Không tìm thấy cuộc trò chuyện")
    return {**conv, "id": str(conv["id"]), "pending": is_pending(conversation_id),
            "messages": repository.messages(conversation_id, with_trace=True)}


@router.get("/users")
def users():
    return repository.list_users()
